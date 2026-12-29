# pc-scraper-workspace

Scraper de **CompuFinder**, comparador público de precios de cómputo en Perú. Recorre el catálogo de varias tiendas
y extrae nombre, precio, imagen y link de cada producto. Esos datos alimentan la base de PostgreSQL que expone la API
(`CompuFinder_BackEnd`, Django) y que consume el frontend (`CompuFinder_FrontEnd`, Next.js).

> **Estado (2026-12-21):** la corrida completa (`python -m pc_scraper.main`) scrapea, normaliza, carga en PostgreSQL y
> cierra el pipeline. Falta publicarla y programarla (SC-033). Pendientes en `TASK.md`.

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
│   │   ├── setting.py          # heredado; la corrida usa pc_scraper/config_corrida.py
│   │   └── de_urls.json        # URLs de categorías por tienda (versionado)
│   └── pc_scraper/
│       ├── main.py             # punto de entrada de la corrida diaria (todas las tiendas)
│       ├── scrapers/           # un scraper por tienda (ver §4)
│       │   ├── cgscomputer.py  # 001 · Playwright
│       │   ├── cscomputer.py   # 002 · requests + BeautifulSoup
│       │   ├── memorykings.py  # 003 · requests + BeautifulSoup
│       │   ├── impacto.py      # 004 · requests (buscador Typesense del sitio)
│       │   ├── compuvision.py  # 005 · requests (API de listados)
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
uv run playwright install chromium        # navegador para CGS (una vez)
uv run python src/pc_scraper/main.py      # corrida completa: TRÁFICO REAL y escritura en la base
```

La configuración llega por variables de entorno (lista en `.env.example`). No se corre sin que el dueño lo pida.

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
- Opcional por ítem (spec `carga-scraper` R5b): `descartar` y `conservar`, cada uno con `palabras` y/o `regex`. Un
  título que cumple `descartar` y no `conservar` no se carga. Sin distinguir mayúsculas ni tildes.
- CompuVision: `?ctg=<código>[&sub=<n>]`; se llama una vez a su API por `ctg` y `sub` filtra la respuesta.
- `canonical` (obligatorio, spec `carga-scraper` R5): categoría canónica de `src/pc_scraper/categorias.py` (11, D5). `name` es solo el nombre de la tienda y nunca se escribe en la base.
- El archivo se versiona (excepción en `.gitignore`); las URLs no son secretas.

### 3.2 Imagen y despliegue en AWS (spec `despliegue-beta`)

`.github/workflows/ci.yml` corre `uv run pytest` en cada PR. Al mergear a `main` publica `compufinder-scraper` en ECR
con el SHA del commit como etiqueta. Al publicar un release no la reconstruye: le agrega la etiqueta de versión a la
imagen de ese SHA (ADR 0015), y falla si no está en ECR. Usa OIDC (sin claves de AWS) y necesita
en Actions la variable `AWS_REGION` y el secreto `AWS_ROLE_ARN` (el repo es público y el ARN lleva el número de
cuenta). Mientras no exista `AWS_REGION`, la publicación se salta: crear el secreto antes que la variable.

El rol de `AWS_ROLE_ARN` debe poder asumirse desde este repo en `refs/heads/main` (merge) y en `refs/tags/*`
(release), y solo publicar en ECR (el release además necesita leer la imagen: `ecr:BatchGetImage` y
`ecr:GetDownloadUrlForLayer`).

**Definición de tarea de Fargate** (CPU y memoria son un punto de partida, sin medir en una corrida completa: revisar
las métricas de las primeras corridas):

| Ajuste | Valor |
| ------ | ----- |
| Plataforma | Linux `X86_64` |
| CPU / memoria | 1 vCPU / 2 GB (subir a 3 GB si la tarea muere por memoria) |
| Disco efímero | 20 GB (el valor por defecto) |
| Imagen | `compufinder-scraper:<etiqueta>`; cambiar de etiqueta es una revisión nueva de la definición |
| Comando | el de la imagen (`python -m pc_scraper.main`), un solo contenedor |
| Red | subred pública con IP pública (sale a las tiendas y al BCRP), sin puertos de entrada |
| Logs | `awslogs` hacia CloudWatch |
| Roles | ejecución: leer ECR y los parámetros de SSM, escribir logs. Tarea: S3 de imágenes (cuando exista SC-016) |

Variables opcionales de las copias (§3.3): `SNAPSHOTS_BUCKET` y `SNAPSHOTS_PREFIX`; el rol de la tarea necesita
`s3:PutObject` sobre ese prefijo.

Secretos, en `secrets` de la definición, desde SSM Parameter Store (`SecureString`):

- `DB_PASSWORD`
- `PIPELINE_SECRET`
- `REVALIDATE_SECRET`

Valores normales, en `environment`:

- `DB_NAME`
- `DB_USER`
- `HOST`
- `PORT`
- `PIPELINE_URL`
- `REVALIDATE_URL` (la URL final, sin redirecciones)
- `TZ` (`America/Lima`)
- `IMAGES_BUCKET` e `IMAGES_CDN_URL` (spec `imagenes-s3`; el código todavía no las lee, SC-016)
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `ALERTA_REMITENTE`, `ALERTA_DESTINO` (aviso por correo, §3.3) y el secreto
  `SMTP_PASSWORD` (desde SSM)

---

### 3.3 Salud de la corrida (spec `scraper/salud-y-reparacion`, fase 1)

- **Chequeos H1–H7** por tienda antes de cargar. Umbrales y dominios permitidos de los links en
  `src/config/salud.toml`. Una tienda en `error` no se carga; en `degraded` se carga con aviso. El detalle queda en
  `products_scraperun.stores` (`checks`, `products_prev`, `snapshot`).
- **Copias:** hasta 5 páginas ya descargadas de cada tienda en `error` o `degraded`, en
  `snapshots/<fecha Lima>/<tienda>/` (`SNAPSHOTS_DIR` cambia la carpeta; en la imagen es `/app/snapshots`). Las páginas
  con error HTTP o 0 productos van primero (`fallo-N`), con un `indice.json` que dice de qué URL salió cada una; si la
  tienda quedó `ok`, solo se guardan esas. Localmente se borran a los 30 días.
- **Copias en S3:** con `SNAPSHOTS_BUCKET` (y `SNAPSHOTS_PREFIX`, opcional) se suben además a
  `<prefijo>/snapshots/<fecha>/<tienda>/<HHMMSSZ>/<archivo>`, con las credenciales estándar de boto3 (rol de la tarea).
  Solo hace falta `s3:PutObject` sobre `<prefijo>/snapshots/*`; el borrado a los 30 días es una regla de ciclo de vida
  del bucket. Un fallo al subir queda en el log y no afecta la corrida.
- **Diagnóstico por página:** una página con error HTTP o sin productos (tiendas 001–003) deja una línea
  `Diagnóstico …` con URL pedida y final, código, tamaño, `<title>` y las cabeceras `server`, `cf-ray`, `cf-mitigated`,
  `content-type` y `retry-after`. Nunca cookies.
- **Solo diagnóstico:** `python -m pc_scraper.main --solo-diagnostico --tiendas 001,002,003` descarga, registra y sube
  hasta 40 páginas por tienda. No abre la base, no pide `DB_*` ni las variables del cierre, no consulta el TC, no
  revalida y no envía correo. Genera tráfico real. `--tiendas` solo se admite en este modo: una carga parcial está sin
  decidir (`carga-scraper` R9).
- **Aviso:** correo por SMTP con STARTTLS. Sin las variables `SMTP_*` y `ALERTA_*` se registra en el log y la corrida
  sigue.

---

### 3.4 Homologación, fase 1 (spec `homologacion-productos`)

Después de cargar y antes del cierre, `homologacion.py` junta en `products_productgroup` las ofertas vigentes del mismo
MPN, marca y categoría de dos o más tiendas (hasta 35 % de diferencia en US$), y nunca mueve una con `group_locked`.
Las métricas quedan en `stores["homologar"]`; si falla, los precios se mantienen y la corrida queda `partial`. El cierre
del backend no debe correr `agrupar_productos` (BE-072).

---

## 4. Tiendas

| Código | Tienda | Sitio | Técnica | Paginación | Moneda publicada (muestras reales) |
| ------ | ------ | ----- | ------- | ---------- | ---------------------------------- |
| 001 | CGS Computer | cgs-computer.pe | Playwright (`headless=False`) | botón "siguiente" (`li.next a`) | **Solo S/** (`S/. 50.00`) |
| 002 | Computer Shopper | computershopperu.com | requests + BS4 | `?page=N` hasta que no haya productos | **US$ y S/** (`$ 490,00 (S/ 1.680,70)`) |
| 003 | MemoryKings | memorykings.pe | requests + BS4 | lista de `/listados/` en `de_urls.json` (una página por listado, pausa 2 s); `/subcategorias/` son índices | **US$ y S/** (`$ 176.00 ó S/ 619.50`) |
| 004 | Impacto | impacto.com.pe | requests (buscador Typesense del sitio) | `page`/`per_page=250` hasta `found` | **US$** (`price_sale` menos `discount`) y S/ = US$ × `exchange_rate` del sitio |
| 005 | CompuVision | compuvisionperu.pe | requests (API JSON de listados) | sin paginación: categoría entera | **US$** (`66.0000`) y S/ = US$ × la tasa de su página |

El scraper anterior (`CompuFinder_scraping`, Airflow) cubría Impacto, Sercoplus y Cyccomputer. Este repo **no**
tiene Sercoplus ni Cyccomputer.

## 5. Diccionario de datos

### 5.1 Registro crudo (lo que devuelve cada scraper hoy)

En 001–003 los valores son **texto** tal como aparece en la página (004 y 005 se describen abajo). Un dato que falta llega como un texto centinela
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

**005 CompuVision** (`parsers/compuvision.py`, spec `tienda-compuvision`) arma el mismo registro desde el JSON de la API:

| Campo | Sale de |
| ----- | ------- |
| `id_producto` | `prod_id` (el de la URL del producto) |
| `nombre` | `nombre` sin espacios sobrantes |
| `marca` | `marca` |
| `precio` | `$ <US$> (S/ <soles>)`: US$ = `precio`, o `precio_ofer` si `is_ofert`; soles = `(US$ × tasa_cambio).toFixed(2)`. `None` si es 0 o vacío |
| `stock` | `int(float(stock))` |
| `mpn` | `cod_esp` |
| `link` | `/CYM/shop-product-detail.php?prod=<prod_id>` |
| `imagen` | `/public/img/productos/<imagen1>` |

**004 Impacto** (`parsers/impacto.py`, spec `scraper/stock` D1) usa el buscador que llena el listado. El host y la clave de
búsqueda se leen del JavaScript del sitio en cada corrida (no se versionan) y solo se piden los campos necesarios:

| Campo | Sale de |
| ----- | ------- |
| `id_producto` | `min_code` a 6 dígitos (el `CÓD:` de la tarjeta) |
| `nombre`, `marca` | `name`, `specs_marca` |
| `precio` | `$ <US$> (S/ <soles>)`: US$ = `price_sale`, menos `discount` si la oferta está vigente; soles = US$ × `exchange_rate` de `/api/backend/ecommerce/Configuration` |
| `stock`, `mpn` | `stock`, `specs_numero_de_parte` |
| `link` | `/producto/<slug>` |
| `imagen` | primera de `image` (URL del bucket) |

Formatos de `precio` vistos:

| Tienda | Ejemplo | Moneda | Decimal | Miles |
| ------ | ------- | ------ | ------- | ----- |
| 001 CGS | `S/. 50.00` | S/ | `.` | — |
| 002 C. Shopper | `$ 490,00   (S/ 1.680,70)` (con espacios de no separación U+00A0) | US$ y S/ | `,` | `.` |
| 003 MemoryKings | `$ 176.00 ó S/ 619.50` | US$ y S/ | `.` | — |
| 004 Impacto (web) | `S/ 808.50` y `o $ 231.00` | S/ y US$ | `.` | `,` (`S/ 1,403.15`) |

CGS también publica `S/. 1,050.00` en el detalle (miles con `,`).

### 5.1b Precio normalizado (`parsers/precios.py`, spec `moneda-usd`)

Precios falsos (spec `carga-scraper` R5c): al armar el registro, un producto con `price_usd` final (publicado o
calculado) menor que 1.00 o desde 50000.00 no se carga; deja un aviso con `code` y precio y cuenta como sin precio (H3).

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
docker run -d --rm --name pg-test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=compufinder_test -p 127.0.0.1:55432:5432 postgres:16
# 2) Esquema: migraciones del backend contra ESA base (no la de desarrollo). Django lee HOST y PORT (no DB_HOST ni
#    DB_PORT): pasarlos TODOS en el comando; lo que falte sale del .env del backend. En ../CompuFinder_BackEnd:
#    DB_NAME=compufinder_test DB_USER=postgres DB_PASSWORD=test HOST=127.0.0.1 PORT=55432 uv run python manage.py showmigrations
#    (comprobar que no hay ninguna aplicada: confirma que es la base nueva) y después el mismo comando con `migrate`
# 3) Correr los tests del scraper
TEST_DATABASE_URL=postgresql://postgres:test@localhost:55432/compufinder_test uv run pytest -m postgres
# 4) Bajar el contenedor
docker stop pg-test
```
