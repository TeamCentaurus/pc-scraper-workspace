"""Punto de entrada de la corrida diaria (`python -m pc_scraper.main`; la imagen de Fargate corre esto).

Toda la configuración sale de variables de entorno (ver `.env.example`) y de `de_urls.json` (`DE_URLS_PATH`).
Termina con código distinto de 0 si la corrida falla (spec despliegue-beta R6). Esto SÍ scrapea las tiendas reales y
escribe en la base: no se corre sin que el dueño lo pida.

`--solo-diagnostico [--tiendas 001,002]` (SC-045) descarga y guarda copias sin escribir en la base ni cerrar la
corrida. También genera tráfico real.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent
if str(SRC_DIR) not in sys.path:
    sys.path.append(str(SRC_DIR))

from pc_scraper.aviso import canal_desde_entorno  # noqa: E402
from pc_scraper.config_corrida import (DE_URLS_POR_DEFECTO, ConfigCorrida, ConfigInvalida,  # noqa: E402
                                       cargar_de_urls)
from pc_scraper.copias import (CARPETA, MAX_PAGINAS_DIAGNOSTICO, Capturas,  # noqa: E402
                               subidor_desde_entorno)
from pc_scraper.corrida import EXIT_FALLO, Scraper, ejecutar_corrida, ejecutar_diagnostico  # noqa: E402

logger = logging.getLogger("pc_scraper.main")


def scrapers_reales(capturas: Capturas) -> dict[str, Scraper]:
    """Un adaptador por tienda: ítem de `de_urls` -> lista de registros crudos. Importa Playwright solo aquí."""
    from pc_scraper.scrapers.cgscomputer import CGSComputerScraper
    from pc_scraper.scrapers.compuvision import CompuVisionScraper
    from pc_scraper.scrapers.cscomputer import ComputerShopperScraper
    from pc_scraper.scrapers.impacto import ImpactoScraper
    from pc_scraper.scrapers.memorykings import MemoryKingsScraper

    cgs, cs, mk, imp = CGSComputerScraper(), ComputerShopperScraper(), MemoryKingsScraper(), ImpactoScraper()
    cv = CompuVisionScraper()  # una instancia por corrida: guarda la tasa y las categorías ya pedidas
    for codigo, scraper in {"001": cgs, "002": cs, "003": mk, "004": imp, "005": cv}.items():
        scraper.al_descargar = capturas.receptor(codigo)
        scraper.al_fallar = capturas.receptor_fallo(codigo)
    return {
        "001": lambda item: asyncio.run(cgs.scrape_category(item)),
        "002": lambda item: list(cs.scrape_category(item)),
        "003": lambda item: list(mk.scrape_listing(item["url"])),  # de_urls lista subcategorías (hojas)
        "004": lambda item: imp.scrape_category(item["url"]),
        "005": cv.scrape_category,
    }


def _argumentos(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m pc_scraper.main", allow_abbrev=False)
    p.add_argument("--solo-diagnostico", action="store_true",
                   help="descarga y guarda copias; no escribe en la base ni cierra la corrida")
    p.add_argument("--tiendas", type=lambda v: [c.strip() for c in v.split(",") if c.strip()],
                   help="códigos separados por coma (001,002); solo con --solo-diagnostico")
    args = p.parse_args(argv)
    if args.tiendas is not None and not args.solo_diagnostico:
        # carga-scraper R9 define `ok` como "cargaron todas las configuradas": una carga parcial está sin decidir.
        p.error("--tiendas solo se admite con --solo-diagnostico")
    return args


def _diagnostico(tiendas: list[str] | None) -> int:
    """No pide variables de la base ni del cierre."""
    try:
        items = cargar_de_urls(Path(os.environ.get("DE_URLS_PATH") or DE_URLS_POR_DEFECTO))
    except ConfigInvalida as e:
        logger.error("Configuración inválida: %s", e)
        return EXIT_FALLO
    if tiendas is not None:
        desconocidas = [c for c in tiendas if c not in items]
        if desconocidas or not tiendas:
            logger.error("Tiendas no configuradas: %s (hay: %s)", ", ".join(desconocidas) or "(ninguna)",
                         ", ".join(items))
            return EXIT_FALLO
        items = {c: items[c] for c in items if c in tiendas}
    subidor = subidor_desde_entorno()
    if subidor is None:
        logger.warning("Sin SNAPSHOTS_BUCKET: las copias quedan solo en el disco local")
    capturas = Capturas(MAX_PAGINAS_DIAGNOSTICO)
    return ejecutar_diagnostico(
        items, scrapers_reales(capturas), capturas, Path(os.environ.get("SNAPSHOTS_DIR") or CARPETA), subidor=subidor)


def main(argv: list[str] | None = None) -> int:
    args = _argumentos(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stdout)
    try:
        from dotenv import load_dotenv

        load_dotenv()  # solo desarrollo local; en Fargate las variables vienen de la definición de tarea
        if args.solo_diagnostico:
            return _diagnostico(args.tiendas)
        cfg = ConfigCorrida.desde_entorno()
        items = cargar_de_urls(cfg.de_urls)
    except ConfigInvalida as e:
        logger.error("Configuración inválida: %s", e)
        return EXIT_FALLO

    import psycopg

    from pc_scraper.tipo_cambio import FuenteBCRP

    # autocommit: `Carga` abre sus propias transacciones (`conn.transaction()`), una por tienda.
    with psycopg.connect(**cfg.db.parametros(), autocommit=True) as conn:
        capturas = Capturas()
        return ejecutar_corrida(
            conn, items, scrapers_reales(capturas), FuenteBCRP(), cfg.cierre, capturas=capturas,
            dir_copias=Path(os.environ.get("SNAPSHOTS_DIR") or CARPETA), canal=canal_desde_entorno(),
            subidor=subidor_desde_entorno(),
        )


if __name__ == "__main__":
    sys.exit(main())
