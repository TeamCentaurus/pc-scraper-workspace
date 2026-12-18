# pc-scraper-workspace

Scraper de **CompuFinder**, comparador público de precios de cómputo en Perú. Recorre el catálogo de varias tiendas
y extrae nombre, precio, imagen y link de cada producto. Esos datos alimentan la base de PostgreSQL que expone la API
(`CompuFinder_BackEnd`, Django) y que consume el frontend (`CompuFinder_FrontEnd`, Next.js).

> **Estado (2026-12-12): prototipo.** Cada scraper extrae y el resultado se guarda en un JSON local. Todavía **no**
> normaliza precios, **no** escribe en la base y **no** está orquestado (Airflow u otro). Ver `TASK.md`.

---

## 1. Cómo encaja en CompuFinder

```text
 Tiendas (HTML)                 Este repo                           CompuFinder_BackEnd              Front
┌──────────────┐   requests /  ┌────────────────────────────┐      ┌────────────────────┐      ┌──────────┐
│ CGS Computer │   Playwright  │ scraper por tienda         │      │ PostgreSQL         │      │ Next.js  │
│ Comp.Shopper │ ────────────▶ │  → registro crudo (dict)   │ ───▶ │ products_product   │ ───▶ │ (BFF)    │
│ MemoryKings  │               │  → normalizar   (pendiente)│ SQL  │ products_price     │ API  │          │
│ Impacto      │               │  → cargar a BD  (pendiente)│      │ products_stock …   │      │          │
└──────────────┘               └────────────────────────────┘      └────────────────────┘      └──────────┘
```

- El backend **no** scrapea: lee las tablas `products_*` que este repo debe llenar.
- Qué columnas y formatos necesita el backend: `../compufinder-workspace/docs/contrato-scraper.md` y
  §5.3 de este README.

## 2. Estructura del proyecto

```text
pc-scraper-workspace/
├── src/
│   ├── config/
│   │   ├── setting.py          # carga .env y la ruta del JSON de URLs
│   │   └── de_urls.json        # URLs de categorías por tienda (NO versionado: .gitignore ignora *.json)
│   └── pc_scraper/
│       ├── main.py             # script de prueba: corre una tienda y guarda resultado_productos.json
│       ├── scrapers/           # un scraper por tienda (ver §4)
│       │   ├── cgscomputer.py  # 001 · Playwright
│       │   ├── cscomputer.py   # 002 · requests + BeautifulSoup
│       │   ├── memorykings.py  # 003 · requests + BeautifulSoup
│       │   ├── impacto.py      # 004 · Playwright
│       │   └── base.py         # BaseScraper (heredado del scraper viejo; hoy no lo usa ninguno)
│       ├── core/               # utilidades heredadas del scraper viejo (hoy sin uso, ver TASK.md)
│       │   ├── decorators.py   # reintentos y deduplicación por 'code'
│       │   ├── executor.py     # paginación concurrente con hilos
│       │   └── utils.py        # all_brands / fetch_brand (menciona Impacto, Sercoplus, Cyccomputer)
│       └── parsers/            # normalización: precios.py (US$/S/, TC, Decimal); luego marcas, MPN
├── specs/README.md             # las specs viven en ../compufinder-workspace/specs/scraper/
├── pruebas.ipynb               # notebook de exploración con salidas reales de cada tienda
├── TASK.md                     # backlog SC-0xx
├── CLAUDE.md                   # instrucciones para agentes (Claude Code)
├── pyproject.toml / uv.lock    # dependencias (uv)
└── .python-version             # 3.11
```

## 3. Cómo correrlo

```bash
uv sync                                   # crea .venv con las versiones de uv.lock
uv run playwright install chromium        # navegador para CGS e Impacto (una vez)
# crear src/config/de_urls.json (formato en §3.1; no está en el repo)
uv run python src/pc_scraper/main.py      # hoy corre solo Impacto (las demás tiendas están comentadas)
```

Salida: `resultado_productos.json` en la carpeta desde donde se corre.

### 3.1 Formato de `src/config/de_urls.json`

```json
{
  "001": { "categories": [ { "name": "Procesadores", "canonical": "Procesadores", "url": "https://cgs-computer.pe/categorias/..." } ] },
  "002": { "categories": [ { "name": "Placas", "canonical": "Placas madre", "url": "https://computershopperu.com/..." } ] },
  "003": { "categories": [ { "name": "Memorias", "canonical": "Memorias RAM", "url": ["https://www.memorykings.pe/...", "..."] } ] },
  "004": { "categories": [ { "name": "Placas madre", "canonical": "Placas madre", "url": "https://www.impacto.com.pe/..." } ] }
}
```

- La clave es el **código de tienda** (§4). `url` puede ser un texto o una lista (MemoryKings).
- `canonical` (obligatorio, spec `carga-scraper` R5): categoría canónica de `src/pc_scraper/categorias.py` (11, D5). `name` es solo el nombre de la tienda y nunca se escribe en la base.
- ⚠️ El archivo está ignorado por git (`*.json`): quien clona el repo no lo tiene. Ver SC-001 en `TASK.md`.

## 4. Tiendas

| Código | Tienda | Sitio | Técnica | Paginación | Moneda publicada (muestras reales) |
| ------ | ------ | ----- | ------- | ---------- | ---------------------------------- |
| 001 | CGS Computer | cgs-computer.pe | Playwright (`headless=False`) | botón "siguiente" (`li.next a`) | **Solo S/** (`S/. 50.00`) |
| 002 | Computer Shopper | computershopperu.com | requests + BS4 | `?page=N` hasta que no haya productos | **US$ y S/** (`$ 490,00 (S/ 1.680,70)`) |
| 003 | MemoryKings | memorykings.pe | requests + BS4 | categoría → subcategorías (una página por subcategoría) | **US$ y S/** (`$ 176.00 ó S/ 619.50`) |
| 004 | Impacto | impacto.com.pe | Playwright (headless) | `?page=N` hasta que no haya tarjetas | **S/ y US$** (`S/ 808.50` + `o $ 231.00`; fija en S/) |

El scraper anterior (`CompuFinder_scraping`, Airflow) cubría Impacto, Sercoplus y Cyccomputer. Este repo **no**
tiene Sercoplus ni Cyccomputer.

## 5. Diccionario de datos

### 5.1 Registro crudo (lo que devuelve cada scraper hoy)

Todos los valores son **texto** tal como aparece en la página. Un dato que falta llega como un texto centinela
(`"Sin dato"`, `"Sin precio"`, `"Sin link"`…), no como `None`.

| Campo | Tipo | Descripción | 001 CGS | 002 C. Shopper | 003 MemoryKings | 004 Impacto |
| ----- | ---- | ----------- | :-----: | :------------: | :-------------: | :---------: |
| `id_producto` | texto | Identificador del producto **en la tienda** (único por tienda, no global) | ✅ `data-id-product` | ✅ `data-id-product` | ✅ dígitos de `div.code` | ✅ texto tras `CÓD:` |
| `nombre` | texto | Título de la publicación. Suele traer el código de fabricante entre paréntesis | ✅ | ✅ `(PN:…)` | ✅ | ✅ `(9080-B650M-A II)` |
| `precio` | texto | Precio visible, **sin parsear** (moneda, separadores y espacios de la tienda) | ✅ | ✅ | ✅ | ✅ (solo S/) |
| `precio_usd` | texto | US$ publicado aparte, sin parsear (`o $ 231.00`). Solo Impacto; el resto lo trae dentro de `precio` | ❌ | ❌ | ❌ | ✅ |
| `marca` | texto | Marca según la tienda | ❌ | ✅ (`Sin marca` si falta) | ❌ | ✅ |
| `link` | texto (URL) | URL absoluta de la publicación | ✅ | ✅ | ✅ | ✅ |
| `imagen` | texto (URL) | URL de la imagen principal | ✅ | ✅ | ✅ | ✅ (proxy `_next/image`) |
| `pagina` | entero | Número de página del listado donde se encontró | ✅ | ✅ | ❌ | ❌ |
| categoría | — | **No va en el registro**: el `main.py` la agrega por fuera (`"categoria"` del lote) | — | — | — | — |

Formatos de `precio` vistos:

| Tienda | Ejemplo | Moneda | Decimal | Miles |
| ------ | ------- | ------ | ------- | ----- |
| 001 CGS | `S/. 50.00` | S/ | `.` | — |
| 002 C. Shopper | `$ 490,00   (S/ 1.680,70)` (con espacios de no separación U+00A0) | US$ y S/ | `,` | `.` |
| 003 MemoryKings | `$ 176.00 ó S/ 619.50` | US$ y S/ | `.` | — |
| 004 Impacto | `precio` `S/ 808.50` + `precio_usd` `o $ 231.00` | S/ y US$ | `.` | `,` (`S/ 1,403.15`) |

CGS también publica `S/. 1,050.00` en el detalle (miles con `,`).

### 5.1b Precio normalizado (`parsers/precios.py`, spec `moneda-usd`)

`normalizar_precio(texto, texto_usd=None, tc=None, hoy=None)` -> `PrecioNormalizado`:

| Campo | Tipo | Descripción |
| ----- | ---- | ----------- |
| `price_pen` | `Decimal` (2 dec.) | Soles publicados; nunca calculados. Obligatorio (si falta, `PrecioInvalido`: la fila se descarta, B2) |
| `price_usd` | `Decimal` (2 dec.) | US$ publicado (`store`) o `round_half_up(price_pen / fx_rate, 2)` (`fx`, R3) |
| `price_usd_source` | `'store'` \| `'fx'` | `fx` solo si la fila no publica US$ (hoy CGS, R2) |
| `fx_rate` | `Decimal` (4 dec.) \| `None` | TC venta SUNAT usado; `None` si `store` |
| `fx_date` | `date` \| `None` | Día al que corresponde el TC; hasta 7 días antes de la corrida (D3), si no `TipoCambioVencido` (B5) |

El TC llega como parámetro (`TipoCambio(venta, fecha)`); su obtención es SC-007.

### 5.1c Registro normalizado (`registro.py`, spec `carga-scraper` §3.1)

`normalizar_registro(crudo, store_code, category, scraped_at, tc, hoy)` -> `RegistroNormalizado`: `store_code`,
`store_product_id`, `code` (`<tienda>-<id>`, ≤ 50), `store_name` (nombre canónico de `products_company`), `name` (≤ 200),
`brand` (publicada y canonizada, inferida del título o `Genérico`), `category` (canónica), `link` (≤ 300), `image`
(`None` si falta o > 300), los 5 campos de §5.1b, `discount_status`/`discount`/`stock` (`None` hasta SC-011/SC-010) y
`scraped_at` (UTC, una sola hora por corrida). `normalizar_tienda` aplica R5–R7 (categoría de config, duplicados:
gana la primera; tienda sin productos = error).

Salida de `main.py` (`resultado_productos.json`):

```json
[ { "categoria": "Placas madre", "cantidad_productos": 120, "productos": [ { "nombre": "…", "precio": "…" } ] } ]
```

### 5.2 Datos que el backend usa y que **no** se extraen todavía

| Dato | Para qué lo usa el backend | Estado |
| ---- | -------------------------- | ------ |
| Precio numérico en US$ y S/ | Estadísticas, orden, filtros (moneda principal del análisis: **US$**) | Falta parsear (`parsers/`) |
| Stock / disponibilidad | `in_stock`, "Dónde comprarlo" | ❌ no se extrae |
| Precio sin oferta (tachado) y descuento | `discount_pct`, "antes S/ X" (BE-029 del backend) | ❌ |
| Destacado / oferta de la tienda | Home "¿La oferta es real?" (BE-040) | ❌ |
| Fecha y hora del scrape | Vigencia de productos, historial diario | ❌ (`BaseScraper.scrape_date` existe pero no se usa) |
| Categoría y marca normalizadas | Filtros por slug | Parcial: categoría desde la config, marca solo en 002 y 004 |

### 5.3 Destino en la base (tablas de Django que debe escribir la carga)

Resumen; el detalle y las reglas están en `../compufinder-workspace/docs/contrato-scraper.md`.

| Tabla | Columnas que escribe el scraper | Notas |
| ----- | ------------------------------- | ----- |
| `products_company` | `name` | El `slug` lo completa un trigger de la base |
| `products_brand` | `name` | Ídem |
| `products_category` | `name` | Ídem |
| `products_product` | `code` (PK), `company_id`, `brand_id`, `category_id`, `name`, `link`, `image`, `price_usd`, `price_pen`, `discount_status`, `discount`, `stock`, `datetime_scraper` | Upsert por `code`. **No** tocar `group_id` ni `group_locked` (los maneja Django) |
| `products_price` | `code`, `price_usd`, `price_pen`, `discount`, `datetime_scraper` | Una fila por producto y scrape (historial) |
| `products_stock` | `code`, `stock`, `datetime_scraper` | Ídem |

- `code` hoy es `id_producto` + sufijo de tienda (en el scraper viejo: `…001`, `…002`, `…003`). Ver ❓ en `TASK.md`.
- ⚠️ `price_usd` y `price_pen` son **NOT NULL** en la base y la API analiza en US$. Las tiendas que publican solo
  S/ (CGS, Impacto) necesitan una regla acordada con el backend antes de cargar (SC-003).

## 6. Desarrollo

- Metodología: **spec-driven development**, igual que el backend y el front. Specs en `../compufinder-workspace/specs/scraper/` (plantilla `_plantilla.md`); contexto global en `../compufinder-workspace`.
- Backlog: `TASK.md` (IDs `SC-0xx`).
- Ramas: trabajar en una rama y entrar a `main` por pull request.

### Tests de integración con Postgres (`pytest -m postgres`)

`uv run pytest` los **salta** si no existe `TEST_DATABASE_URL`. Cubren E1, E2, E3, B3 y B6 de `carga-scraper` contra el
esquema real del backend (el doble en memoria `tests/fake_pg.py` no valida SQL). Reglas: la base debe ser **efímera**
y su nombre debe contener `test` (el test falla antes de escribir si no); **nunca la base de desarrollo**, porque los
tests hacen `DELETE` de `products_*` al empezar y al terminar.

```bash
# 1) Postgres efímero (requiere Docker)
docker run -d --rm --name pg-test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=compufinder_test -p 55432:5432 postgres:16
# 2) Esquema: migraciones del backend contra ESA base (no la de desarrollo)
#    en ../CompuFinder_BackEnd, con DB_NAME=compufinder_test DB_HOST=localhost DB_PORT=55432 y credenciales de arriba:
#    uv run python manage.py migrate
# 3) Correr los tests del scraper
TEST_DATABASE_URL=postgresql://postgres:test@localhost:55432/compufinder_test uv run pytest -m postgres
# 4) Bajar el contenedor
docker stop pg-test
```
