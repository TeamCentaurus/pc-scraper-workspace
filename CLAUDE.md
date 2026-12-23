> **Contexto global de CompuFinder** (arquitectura, contratos, glosario, ADRs, specs, agent teams y flujo de git):
> `../compufinder-workspace/CLAUDE.md`. Aquí solo va lo específico de este repo.

# CompuFinder Scraper (pc-scraper-workspace)

Scrapea a diario las tiendas, normaliza los precios y **escribe** las tablas `products_*` que lee el backend
(ADR 0006). Hoy es un prototipo: extrae y guarda JSON local; la normalización y la carga están en `TASK.md`.

## Dónde está cada cosa

| Archivo | Para qué | Cuándo leerlo |
| ------- | -------- | ------------- |
| `README.md` | Estructura, tiendas y **diccionario de datos** (§5) | Al empezar |
| `TASK.md` | Backlog con IDs (`SC-0xx`), estado, spec y "Done when" | Antes de empezar una tarea |
| `../compufinder-workspace/specs/scraper/` | Specs de este repo (plantilla incluida) | Antes de implementar o testear |
| `../compufinder-workspace/docs/contrato-scraper.md` | **Qué columnas y formatos escribir**, moneda/TC, pipeline | Antes de tocar normalización o carga |
| `pruebas.ipynb` | Exploración con salidas reales de cada tienda | Para ver formatos reales |
| `.claude/rules/` | Reglas de código por tema (`scraping`, `carga-db`, `security`) | Se cargan solas |
| `.claude/agents/`, `.claude/skills/` | `scraper-reviewer` y `/task SC-0xx` | — |

## Stack

- **Python 3.11** (`.python-version`), dependencias con **uv** (`pyproject.toml` + `uv.lock`, ambos en git).
  `uv sync` crea `.venv/`; `uv run …` lo usa. Agregar una librería: `uv add <paquete>` (dev: `uv add --dev`).
  Nunca `pip install`.
- **requests + BeautifulSoup** (Computer Shopper, MemoryKings), **requests** contra sus APIs (Impacto, CompuVision) y
  **Playwright** (solo CGS Computer).
- Tests: `pytest` (viene con `pytest-playwright`, dependencia de desarrollo).

## Comandos

```bash
uv sync                                   # instalar dependencias
uv run playwright install chromium        # navegador para Playwright (una vez)
uv run pytest                             # tests (sin red)
uv run python src/pc_scraper/main.py      # corrida de prueba (necesita src/config/de_urls.json)
```

**Antes de dar una tarea por terminada:** `uv run pytest` sin errores y `TASK.md` actualizado.

## Reglas de este repo

- **La base la lee Django** y su esquema es del backend: no crear ni alterar tablas, no tocar `group_id` /
  `group_locked` / `slug`, montos como `Decimal` y fechas en UTC (`../compufinder-workspace/docs/contrato-scraper.md`).
- Tienda sin US$: US$ = soles / TC SUNAT/BCRP del día, guardando el TC; nunca calcular soles (ADR 0013).
- Tests sin red: HTML guardado en `tests/fixtures/<tienda>/`. Cada test cita el ID de su spec.
- **No correr scrapers contra las tiendas sin que el dueño lo pida** (genera tráfico real).

## Variables de entorno y configuración

- `.env` (lo carga `src/config/setting.py`): **nunca leer, imprimir ni commitear**. La lista va en un
  `.env.example` sin valores.
- `src/config/de_urls.json`: URLs de categorías por tienda; hoy no está versionado (SC-001).

## Git

Rama corta desde `main` y PR (ADR 0015). En agent teams el commit lo hace el lead con aprobación del dueño (ADR 0015, ajuste 2026-12-17); en una sesión solo de este repo, Claude commitea con aprobación explícita del dueño. Siempre con archivos
explícitos y los IDs en el mensaje (`SC-003: …`); el push y el PR los hace el lead desde el repo meta.
