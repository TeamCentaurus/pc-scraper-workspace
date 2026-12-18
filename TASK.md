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
- [ ] **SC-004** Registro normalizado común a todas las tiendas (dataclass o pydantic): `None` en vez de textos
  centinela (`"Sin dato"`), tienda, categoría y fecha de scrape en el registro.
- [ ] **SC-005** Marca: reutilizar `fetch_brand` para las tiendas sin marca (CGS, MemoryKings) o tomarla de la
  página de detalle.
- [ ] **SC-006** Limpieza de lo heredado: `core/` y `scrapers/base.py` vienen del scraper viejo y no se usan
  (`retry_and_consolidate` deduplica por `code`, que los scrapers nuevos no devuelven). Usar o borrar.

- [~] **SC-007** Tipo de cambio (fuente BCRP) · Spec: `../compufinder-workspace/specs/scraper/tipo-cambio-sunat.md` (aprobada)
  - Hecho (2026-12-17, rama `feat/tipo-cambio-sunat`, pendiente de commit): `src/pc_scraper/tipo_cambio.py`
    (`obtener_tc_vigente`, `RepositorioPostgres` con `source='bcrp'` y `DO NOTHING`, `FuenteBCRP` PD04639PD-PD04640PD,
    rango 15 días, `parsear_respuesta_bcrp`) + `tests/test_tipo_cambio.py` + `tests/test_fuente_bcrp.py` + `tests/conftest.py`
    (E1–E5, B1–B3, R1, R3, R4). 76 tests, sin red.
  - **Pendiente:** reemplazar `tests/fixtures/bcrp/tc-sbs-SINTETICO-PD04639PD-PD04640PD.json` por la respuesta real
    cuando el dueño autorice 1 consulta (confirmar nombres "Sistema bancario SBS" y anotar D1). El fixture
    `tc-interbancario-…` es respuesta real de las series equivocadas PD04637PD/PD04638PD y se usa en el test B1.
  - SUNAT descartada (WAF + reCAPTCHA).

## Bloque 2 — Datos que la API ya espera

- [ ] **SC-010** Stock / disponibilidad por producto (backend: `in_stock`, "Dónde comprarlo").
- [ ] **SC-011** Precio sin oferta (tachado) y descuento (backend: BE-029, `discount_pct`).
- [ ] **SC-012** Destacado / oferta de la tienda (backend: BE-040, home "¿La oferta es real?").
- [ ] **SC-013** MemoryKings: confirmar si las subcategorías tienen paginación (hoy se lee una sola página por
  subcategoría) y la muestra de formato de precio.

## Bloque 3 — Carga a la base · Spec: `specs/carga-postgres.md`

- [ ] **SC-020** Upsert en `products_company`, `products_brand`, `products_category` (solo `name`; el `slug` lo
  pone un trigger) y en `products_product` por `code`, sin tocar `group_id`, `group_locked` ni `slug`.
  - ❓ Formato de `code`: `id_producto` + sufijo de tienda (como el scraper viejo: `…001`) para que no choquen IDs
    de tiendas distintas. Confirmar con el backend (es la PK y aparece en las URLs del front).
- [ ] **SC-021** Historial: una fila en `products_price` y `products_stock` por producto y corrida, con
  `datetime_scraper` en UTC.
- [ ] **SC-022** Productos que dejan de aparecer: no borrarlos (el backend los marca "no vigentes" por fecha).

## Bloque 4 — Orquestación

- [ ] **SC-030** Corrida diaria (¿Airflow como el viejo, o un job en AWS?). Decidir con la infraestructura nueva
  (el proyecto pasa de GCP a AWS).
- [ ] **SC-031** Después de cargar: `manage.py refrescar_estadisticas` y `manage.py agrupar_productos` del backend
  (o el SQL equivalente).
- [ ] **SC-032** Aviso al front para invalidar la caché (`POST <next>/api/revalidate`, B-63 del contrato del front).

---

## Cómo se actualiza este archivo

1. Al empezar una tarea: `[ ]` → `[~]`.
2. Al terminar: `[x]`, con fecha y "pendiente de commit" (o el hash del commit).
3. Tarea nueva: siguiente ID libre del bloque.
