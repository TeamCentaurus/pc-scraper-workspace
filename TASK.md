# TASK.md — Backlog del scraper

> IDs `SC-0xx` (backend: `BE-0xx`, front: `T-0xx`). Cada tarea dice qué **spec** cubre. Estados: `[ ]` pendiente ·
> `[~]` en progreso · `[x]` hecha · `[—]` cancelada.

## 📍 Dónde estamos (2026-12-12)

Prototipo: 4 scrapers (CGS Computer, Computer Shopper, MemoryKings, Impacto) que devuelven registros crudos (texto)
y un `main.py` de prueba que guarda JSON. Falta normalizar, cargar a PostgreSQL y orquestar. Repo preparado para
trabajar con agentes y specs (SC-000).

**Decisión pendiente del equipo:** ¿este scraper reemplaza al viejo (`CompuFinder_scraping`, Airflow: Impacto,
Sercoplus, Cyccomputer)? ¿Sercoplus y Cyccomputer dejan de scrapearse?

## Plan

| Bloque | Para qué | Tareas |
| ------ | -------- | ------ |
| **0. Base** | Poder correr y testear sin la red | SC-000, SC-001, SC-002 |
| **1. Normalización** | Registros con tipos y precios numéricos | SC-003 → SC-006 |
| **2. Datos que faltan** | Lo que la API ya espera | SC-010 → SC-013 |
| **3. Carga a la base** | Escribir `products_*` sin romper Django | SC-020 → SC-022 |
| **4. Orquestación** | Corrida diaria + avisos al backend/front | SC-030 → SC-032 |

## Specs

| Spec | Bloque | Estado |
| ---- | ------ | ------ |
| `specs/registro-normalizado.md` | 1 | por redactar (depende de `../compufinder-workspace/docs/contrato-scraper.md`) |
| `specs/carga-postgres.md` | 3 | por redactar |

---

## Bloque 0 — Base

- [x] **SC-000** Repo preparado para agentes con specs: `CLAUDE.md`, `TASK.md`, `README.md` con arquitectura y
  diccionario de datos, `specs/_plantilla.md`, `.claude/` (permisos, reglas, `implementer`, `reviewer`, `/task`).
  2026-12-12, pendiente de commit.
- [ ] **SC-001** Config de URLs versionada
  - `src/config/de_urls.json` está ignorado (`.gitignore` tiene `*.json`): quien clona no puede correr nada.
  - Propuesta: versionar `src/config/de_urls.example.json` (o pasar a `stores.toml`) con la excepción en
    `.gitignore`; las URLs de categorías no son secretas.
  - Done when: un clon limpio puede correr una tienda sin pedir archivos a nadie.
- [x] **SC-002** Tests sin red con HTML guardado · Spec: `moneda-usd` (E1–E4, B3)
  - `tests/fixtures/<tienda>/*.html` (listado 2026-12-16 por tienda; CGS e Impacto además con detalle) +
    `tests/test_extraccion_fixtures.py`. CGS e Impacto: extracción movida a `extract_products_from_html(html)`
    (BS4 sobre `page.content()`), así se prueba sin navegador.
  - Done when: `uv run pytest` prueba los 4 scrapers sin conexión. 2026-12-17, pendiente de commit (rama
    `feat/moneda-usd-parser`).

## Bloque 1 — Normalización · Spec: `specs/registro-normalizado.md`

- [~] **SC-003** Parser de precios → `price_usd` / `price_pen` como `Decimal` y moneda publicada
  - **Parte de moneda hecha (2026-12-17, pendiente de commit)** · Spec: `../compufinder-workspace/specs/moneda-usd.md`
    (aprobada; R2, R3, R11, E1–E5, B2, B3, B5, B8, D3, D4): `src/pc_scraper/parsers/precios.py` +
    `tests/test_precios.py`. Falta de SC-003: lo que no es moneda (marca, MPN, registro común → SC-004/005).
    El TC se recibe como parámetro; el cliente SUNAT es SC-007. Impacto: el extractor ahora devuelve `precio_usd`.
  - Decisiones propias a confirmar: `fx_rate` se redondea half-up a 4 decimales y con ese valor se calcula el US$
    (B8); un monto con un único separador y 3 dígitos detrás (`1,050`) se lee como miles.
  - Formatos: `S/. 50.00` (CGS), `$ 490,00 (S/ 1.680,70)` (Computer Shopper, coma decimal, punto de miles, U+00A0),
    `S/ 435.20` (Impacto).
  - ~~❓ CGS e Impacto publican solo S/~~: resuelto (ADR 0013 + `moneda-usd`): Impacto publica también US$ (`store`);
    CGS usa TC SUNAT (`fx`).
- [~] **SC-004** Registro normalizado común · Spec: `../compufinder-workspace/specs/carga-scraper.md` (R1, R5–R7, B1, B2, B7). Queda `[~]` hasta que `de_urls.json` tenga `canonical` (depende del dueño).
  - `src/pc_scraper/registro.py` + `src/pc_scraper/categorias.py` + `tests/test_registro.py`. 2026-12-17, pendiente de
    commit (rama `feat/carga-scraper`). Pendiente de config: agregar `canonical` a cada ítem de `de_urls.json`
    (mapeo propuesto al lead para aprobación del dueño; el archivo no está en el repo, SC-001).
- [x] **SC-005** Marca (R4, D4, E7): `src/pc_scraper/parsers/marcas.py` (lista de marcas canónicas + alias, `Genérico`).
  2026-12-17, pendiente de commit. Desviación consciente: lista propia de marcas canónicas + alias en vez de reutilizar `core/utils.fetch_brand` (devuelve `OTROS`, sin límites de palabra); su limpieza es SC-006.
- [ ] **SC-006** Limpieza de lo heredado: `core/` y `scrapers/base.py` vienen del scraper viejo y no se usan
  (`retry_and_consolidate` deduplica por `code`, que los scrapers nuevos no devuelven). Usar o borrar.

- [x] **SC-007** Tipo de cambio (fuente BCRP) · Spec: `../compufinder-workspace/specs/scraper/tipo-cambio-sunat.md` (aprobada)
  - Hecho (2026-12-17, commit e1981f0 + fixture real pendiente de commit): `src/pc_scraper/tipo_cambio.py`
    (`obtener_tc_vigente`, `RepositorioPostgres` con `source='bcrp'` y `DO NOTHING`, `FuenteBCRP` PD04639PD-PD04640PD,
    rango 15 días) + `tests/test_tipo_cambio.py`, `tests/test_fuente_bcrp.py`, `tests/conftest.py`. 76 tests, sin red.
  - Fixture real `tests/fixtures/bcrp/tc-sbs-PD04639PD-PD04640PD-2026-12-02_2026-12-17.json`: series "TC Sistema bancario
    SBS (S/ por US$) - Compra/Venta", 3 decimales, "n.d." también en días hábiles. SUNAT descartada (WAF + reCAPTCHA).

## Bloque 2 — Datos que la API ya espera

- [~] **SC-010** Stock por producto · Spec: `../compufinder-workspace/specs/scraper/stock.md` (aprobada; R1–R5, R7, E1–E7, B1–B4)
  - Hecho (2026-12-20, pendiente de commit, rama `feat/corrida-y-stock`): `parsers/stock.py` (`parsear_stock`: `+N`/`>N` -> N,
    agotado -> 0, basura -> None), campo `stock` en los 4 extractores (CGS `div.product-card`, Computer Shopper
    `span.stock-mini` por prefijo `Stock:`, MemoryKings `div.stock`), `RegistroNormalizado.stock`, aviso por tienda
    (`sin_stock_marca`, WARNING si > 50 %), `parsers/typesense.py` (lista blanca `stock` + `specs_numero_de_parte`;
    `price_purchase` nunca se lee) y `tests/test_stock.py` + E7 en `tests/test_carga.py`.
  - **Falta SC-010b (Impacto), bloqueado:** no tengo el host ni la clave de búsqueda de Typesense (no están en los fixtures; salen del JS del sitio, que exigiría más requests que la única autorizada). el HTML del listado no trae stock. Hace falta el fixture real
    `tests/fixtures/impacto/typesense-fuentes.json` (respuesta del buscador guardada por el dueño) y reescribir el scraper de
    Impacto sin Playwright. Hoy `test_e4` usa un documento sintético. Hasta entonces Impacto carga `stock = NULL` (D3).
  - Pendiente en el meta: `contrato-scraper.md` fila `stock` ("límite inferior si la tienda publica más de N").
- [~] **SC-015** MPN por producto · Spec: `../compufinder-workspace/specs/mpn-producto.md` (aprobada; R2–R4, E2–E4, E7, B1–B3)
  - Hecho (2026-12-20, pendiente de commit): `parsers/mpn.py` (`extraer_mpn`: `(PN:...)` en Computer Shopper, último paréntesis en
    Impacto, `None` en CGS y MemoryKings), `RegistroNormalizado.mpn`, columna `mpn` en el upsert de `carga.py` (R1:
    sobrescribe; la base de la beta necesita BE-066 aplicada), `tests/test_mpn.py`.
  - Criterio propio a confirmar (R4 dice "< 5 alfanuméricos"): además se descarta texto con espacios (`2 unidades`, B1) y
    sin ningún dígito (`OEM`).
- [ ] **SC-011** Precio sin oferta (tachado) y descuento (backend: BE-029, `discount_pct`).
- [ ] **SC-012** Destacado / oferta de la tienda (backend: BE-040, home "¿La oferta es real?").
- [ ] **SC-013** MemoryKings: confirmar si las subcategorías tienen paginación (hoy se lee una sola página por
  subcategoría) y la muestra de formato de precio.

## Bloque 3 — Carga a la base · Spec: `specs/carga-postgres.md`

- [~] **SC-020, SC-021, SC-022** Carga por tienda · Spec: `../compufinder-workspace/specs/carga-scraper.md` (R1–R3, R6–R9)
  - Hecho (2026-12-17, pendiente de commit, rama `feat/carga-scraper`): `src/pc_scraper/carga.py` (`Carga`,
    `ejecutar_carga`; psycopg 3) + `tests/test_carga.py` con un doble en memoria `tests/fake_pg.py`
    (E1–E5, E9, B2, B3, B6). Catálogos por `name` (la tienda debe existir: `sembrar_tiendas`), upsert solo con las
    columnas del contrato (nunca `group_id` ni `group_locked`; el `slug` es de los catálogos y lo pone un trigger), price y stock una fila por producto y corrida,
    una transacción por tienda, `products_scraperun` (R9, B6). Sin DDL ni DELETE.
  - Tests reales escritos pero **no corridos**: `tests/test_carga_postgres.py` (`pytest -m postgres`, se salta sin
    `TEST_DATABASE_URL`; E1, E2, E3, B3, B6; README §6). Pendiente de correr con un Postgres efímero + migraciones del
    backend (Docker aún no funciona en WSL). El doble en memoria no valida SQL.
  - ❓ Formato exacto de `stores[...]` en error: guardo `{"status": "error", "error": "<NombreDeExcepción>"}` sin el mensaje.
## Bloque 4 — Orquestación

- [~] **SC-030** Corrida completa y Dockerfile · Spec: `../compufinder-workspace/specs/despliegue-beta.md` (R6) + `carga-scraper`
  - Hecho (2026-12-20, pendiente de commit): `main.py` (`python -m pc_scraper.main`, termina con código != 0 si falla),
    `corrida.py` (TC -> scrape -> normalizar -> carga -> cierre -> revalidate, todo inyectable), `config_corrida.py`
    (`DB_*`, `PIPELINE_*`, `REVALIDATE_*`, `DE_URLS_PATH`; loader de `de_urls.json`), `Dockerfile` + `.dockerignore`,
    `.env.example` con `DE_URLS_PATH`, `tests/test_corrida.py` (corrida contra fixtures con la base en memoria).
  - Cambios en scrapers para poder correr: CGS `headless=True`; Impacto `scrape_category` arreglado (llamaba a `await` sobre un
    método síncrono con un `ElementHandle`); MemoryKings `scrape_listing(url)` (de_urls lista subcategorías hoja).
  - **No verificado:** el `Dockerfile` no se construyó (Docker no funciona en WSL) ni se corrió Chromium. Falta
    `src/config/de_urls.json` versionado (SC-001): sin él la imagen no corre. Falta SC-033 (publicar en ECR) y las
    variables `IMAGES_*` (spec `imagenes-s3`).
  - **S1 (dueño, 2026-12-20):** categoría mixta por título (MemoryKings "Case | Fuentes"): `canonical` puede ser una lista
    con un `clasificador` en la config (`default`, `reglas` con `palabras`/`regex`/`excluir`); indecidible -> `default` +
    aviso. `categorias.py`, `tests/test_categoria_mixta.py`. El ítem del borrador de `de_urls` necesita ese `clasificador`.
- [~] **SC-031** Cierre del pipeline · Spec: `carga-scraper` (R10, D2, B5): `src/pc_scraper/cierre.py`
  (`POST <PIPELINE_URL>/scrape-runs/<id>/close/` con `x-pipeline-secret`; el backend ejecuta estadísticas, agrupado y
  `finished_at`). `tests/test_cierre.py` (HTTP simulado). 2026-12-17, pendiente de commit. Falta confirmar con
  `backend-dev` la URL y respuesta exactas (BE-064).
- [~] **SC-032** Revalidación del front (R11, B4): en `cierre.py`, `POST <REVALIDATE_URL>` con `x-revalidate-secret` y
  `{"tags": ["catalog"]}`, timeout 10 s, 3 reintentos; si falla, la corrida queda cerrada. Mismas notas.
- SC-030: el `main` ya une todo (ver arriba); falta el servicio en `deploy/` (lead) y SC-033.

---

## Cómo se actualiza este archivo

1. Al empezar una tarea: `[ ]` → `[~]`.
2. Al terminar: `[x]`, con fecha y "pendiente de commit" (o el hash del commit).
3. Tarea nueva: siguiente ID libre del bloque.
