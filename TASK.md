# TASK.md — Backlog del scraper

> IDs `SC-0xx` (backend: `BE-0xx`, front: `T-0xx`). Cada tarea dice qué **spec** cubre. Estados: `[ ]` pendiente ·
> `[~]` en progreso · `[x]` hecha · `[—]` cancelada.

## 📍 Dónde estamos (2026-12-21)

La corrida completa existe (`python -m pc_scraper.main`): 5 tiendas (CGS Computer, Computer Shopper, MemoryKings,
Impacto, CompuVision), normalización, carga a PostgreSQL y cierre del pipeline, probada sin red. Falta la primera
corrida real, las imágenes (SC-016), publicar en ECR (SC-033), la salud del scraper
(SC-040–042) y la homologación (SC-050–052).

**Decisión pendiente del equipo:** ¿este scraper reemplaza al viejo (`CompuFinder_scraping`, Airflow: Impacto,
Sercoplus, Cyccomputer)? ¿Cyccomputer deja de scrapearse? (Sercoplus: descartada el 2026-12-18.)

## Plan

| Bloque | Para qué | Tareas |
| ------ | -------- | ------ |
| **0. Base** | Poder correr y testear sin la red | SC-000, SC-001, SC-002 |
| **1. Normalización** | Registros con tipos y precios numéricos | SC-003 → SC-006 |
| **2. Datos que faltan** | Lo que la API ya espera | SC-010 → SC-013 |
| **3. Carga a la base** | Escribir `products_*` sin romper Django | SC-020 → SC-022 |
| **4. Orquestación** | Corrida diaria + avisos al backend/front | SC-030 → SC-033 |
| **5. Salud** | Detectar un scraper roto | SC-040 → SC-042 |
| **6. Homologación** | El mismo modelo en varias tiendas | SC-050 → SC-052 |

## Specs

Viven en `../compufinder-workspace/specs/`: `carga-scraper`, `moneda-usd`, `scraper/tipo-cambio-sunat`, `scraper/stock`,
`mpn-producto`, `tienda-compuvision`, `imagenes-s3`, `despliegue-beta`, `scraper/salud-y-reparacion` y
`homologacion-productos` (todas `aprobada`).

---

## Bloque 0 — Base

- [x] **SC-000** Repo preparado para agentes con specs: `CLAUDE.md`, `TASK.md`, `README.md` con arquitectura y
  diccionario de datos, `specs/_plantilla.md`, `.claude/` (permisos, reglas, `implementer`, `reviewer`, `/task`).
  2026-12-12.
- [x] **SC-001** Config de URLs versionada · Spec: `carga-scraper` (R5, R5b, D5)
  - 2026-12-21, pendiente de commit: `src/config/de_urls.json` (5 tiendas) con excepción en `.gitignore` solo para ese
    archivo + `tests/test_de_urls.py`. Done when: un clon limpio puede correr una tienda sin pedir archivos a nadie.
  - Por verificar en la primera corrida real: que las categorías padre 18/122/23 de Computer Shopper incluyan sus
    subcategorías y que `ctg=028` de CompuVision traiga productos (no aparece en el menú de la página revisada).
- [x] **SC-002** Tests sin red con HTML guardado · Spec: `moneda-usd` (E1–E4, B3)
  - `tests/fixtures/<tienda>/*.html` (listado 2026-12-16 por tienda; CGS e Impacto además con detalle) +
    `tests/test_extraccion_fixtures.py`. CGS e Impacto: extracción movida a `extract_products_from_html(html)`
    (BS4 sobre `page.content()`), así se prueba sin navegador.
  - Done when: `uv run pytest` prueba los 4 scrapers sin conexión. 2026-12-17.

## Bloque 1 — Normalización · Spec: `specs/registro-normalizado.md`

- [~] **SC-003** Parser de precios → `price_usd` / `price_pen` como `Decimal` y moneda publicada
  - **Parte de moneda hecha (2026-12-17)** · Spec: `../compufinder-workspace/specs/moneda-usd.md`
    (aprobada; R2, R3, R11, E1–E5, B2, B3, B5, B8, D3, D4): `src/pc_scraper/parsers/precios.py` +
    `tests/test_precios.py`. Falta de SC-003: lo que no es moneda (marca, MPN, registro común → SC-004/005).
    El TC se recibe como parámetro; el cliente SUNAT es SC-007. Impacto: el extractor ahora devuelve `precio_usd`.
  - Decisiones propias a confirmar: `fx_rate` se redondea half-up a 4 decimales y con ese valor se calcula el US$
    (B8); un monto con un único separador y 3 dígitos detrás (`1,050`) se lee como miles.
  - Formatos: `S/. 50.00` (CGS), `$ 490,00 (S/ 1.680,70)` (Computer Shopper, coma decimal, punto de miles, U+00A0),
    `S/ 435.20` (Impacto).
  - ~~❓ CGS e Impacto publican solo S/~~: resuelto (ADR 0013 + `moneda-usd`): Impacto publica también US$ (`store`);
    CGS usa TC SUNAT (`fx`).
- [x] **SC-004** Registro normalizado común · Spec: `../compufinder-workspace/specs/carga-scraper.md` (R1, R5–R7, R5b,
  E7, E8, E10, E11, B1, B2, B7, B8, D7)
  - `src/pc_scraper/registro.py` + `src/pc_scraper/categorias.py` + `tests/test_registro.py` (2026-12-17).
  - 2026-12-21, pendiente de commit: `canonical` en `de_urls.json` (SC-001) y descarte por título (R5b):
    `descartar`/`conservar` en Monitores de MemoryKings y cámaras web de MemoryKings e Impacto (ahora ítems propios).
    Las listas se escribieron sin títulos reales de esas categorías: revisar el aviso en la primera corrida.
- [x] **SC-005** Marca (R4, D4, E7): `src/pc_scraper/parsers/marcas.py` (lista de marcas canónicas + alias, `Genérico`).
  2026-12-17. Desviación consciente: lista propia de marcas canónicas + alias en vez de reutilizar `core/utils.fetch_brand` (devuelve `OTROS`, sin límites de palabra); su limpieza es SC-006.
- [ ] **SC-006** Limpieza de lo heredado: `core/` y `scrapers/base.py` vienen del scraper viejo y no se usan
  (`retry_and_consolidate` deduplica por `code`, que los scrapers nuevos no devuelven). Usar o borrar.

- [x] **SC-007** Tipo de cambio (fuente BCRP) · Spec: `../compufinder-workspace/specs/scraper/tipo-cambio-sunat.md` (aprobada)
  - Hecho (2026-12-17): `src/pc_scraper/tipo_cambio.py`
    (`obtener_tc_vigente`, `RepositorioPostgres` con `source='bcrp'` y `DO NOTHING`, `FuenteBCRP` PD04639PD-PD04640PD,
    rango 15 días) + `tests/test_tipo_cambio.py`, `tests/test_fuente_bcrp.py`, `tests/conftest.py`. 76 tests, sin red.
  - Fixture real `tests/fixtures/bcrp/tc-sbs-PD04639PD-PD04640PD-2026-12-02_2026-12-17.json`: series "TC Sistema bancario
    SBS (S/ por US$) - Compra/Venta", 3 decimales, "n.d." también en días hábiles. SUNAT descartada (WAF + reCAPTCHA).

## Bloque 2 — Datos que la API ya espera

- [x] **SC-010** Stock por producto · Spec: `../compufinder-workspace/specs/scraper/stock.md` (aprobada; R1–R5, R7, E1–E7, B1–B4)
  - Hecho (2026-12-20): `parsers/stock.py` (`parsear_stock`: `+N`/`>N` -> N,
    agotado -> 0, basura -> None), campo `stock` en los 4 extractores (CGS `div.product-card`, Computer Shopper
    `span.stock-mini` por prefijo `Stock:`, MemoryKings `div.stock`), `RegistroNormalizado.stock`, aviso por tienda
    (`sin_stock_marca`, WARNING si > 50 %), `parsers/typesense.py` (lista blanca `stock` + `specs_numero_de_parte`;
    `price_purchase` nunca se lee) y `tests/test_stock.py` + E7 en `tests/test_carga.py`.
  - **SC-010b (Impacto) hecha** (2026-12-21, pendiente de commit; E4, B4, R1, R6, R7, D1): `parsers/impacto.py` +
    `scrapers/impacto.py` con requests (sin Playwright), fixture real `impacto/typesense-fuentes.json` y
    `tests/test_impacto.py`. `code` igual que antes (`004-<CÓD de 6 dígitos>`). 5 peticiones reales.
  - ❓ Soles de Impacto: el buscador solo da US$; la web muestra US$ × `exchange_rate` de su `/ecommerce/Configuration`.
    Se hace igual. Esa respuesta **no se ha visto** (se leyó del JavaScript cómo se usa): verificar en la primera corrida.
  - Por verificar: en la muestra (43 fuentes) no hay ningún `stock = 0`; puede que el buscador no liste agotados.
- [~] **SC-015** MPN por producto · Spec: `../compufinder-workspace/specs/mpn-producto.md` (aprobada; R2–R4, E2–E4, E7, B1–B3)
  - Hecho (2026-12-20): `parsers/mpn.py` (`extraer_mpn`: `(PN:...)` en Computer Shopper, último paréntesis en
    Impacto, `None` en CGS y MemoryKings), `RegistroNormalizado.mpn`, columna `mpn` en el upsert de `carga.py` (R1:
    sobrescribe; la base de la beta necesita BE-066 aplicada), `tests/test_mpn.py`.
  - Criterio propio a confirmar (R4 dice "< 5 alfanuméricos"): además se descarta texto con espacios (`2 unidades`, B1) y
    sin ningún dígito (`OEM`).
- [ ] **SC-011** Precio sin oferta (tachado) y descuento (backend: BE-029, `discount_pct`).
- [ ] **SC-012** Destacado / oferta de la tienda (backend: BE-040, home "¿La oferta es real?").
- [ ] **SC-013** MemoryKings: confirmar si los listados tienen paginación (hoy se lee una sola página por listado;
  sigue sin confirmar tras SC-047) y la muestra de formato de precio.

- [x] **SC-014** Scraper de CompuVision · Spec: `../compufinder-workspace/specs/tienda-compuvision.md` (R1–R7, E2–E5,
  B1–B4, D1–D4)
  - 2026-12-21, pendiente de commit: `scrapers/compuvision.py`, `parsers/compuvision.py`, tienda `005`,
    `tests/test_compuvision.py` (fixtures reales del 2026-12-21) y E5 en `tests/test_carga_postgres.py`.
  - D5 (dueño, 2026-12-21): en oferta se carga `precio_ofer`, que es lo que muestra la tienda.
  - Done when: E2–E5 y B1–B4 con test; `uv run pytest` verde.
- [ ] **SC-016** Imágenes a S3 · Spec: `../compufinder-workspace/specs/imagenes-s3.md` (R1–R6, R8)
  - Done when: E1–E6 y B1–B3 con test sin red (S3 simulado).

## Bloque 3 — Carga a la base · Spec: `../compufinder-workspace/specs/carga-scraper.md`

- [x] **SC-020, SC-021, SC-022** Carga por tienda · Spec: `carga-scraper` (R1–R3, R6–R9)
  - `src/pc_scraper/carga.py` (`Carga`, `ejecutar_carga`; psycopg 3) + `tests/test_carga.py` con el doble en memoria
    `tests/fake_pg.py` (E1–E5, E9, B2, B3, B6). Mergeado (PR #7). Sin DDL ni DELETE.
  - Los 5 tests `-m postgres` (E1, E2, E3, B3, B6) pasaron contra un Postgres 16 temporal (README §6); el 2026-12-21
    pasaron otra vez, con el de CompuVision (E5), sobre las migraciones 0001–0013.
  - ❓ Formato exacto de `stores[...]` en error: guardo `{"status": "error", "error": "<NombreDeExcepción>"}` sin el mensaje.

- [x] **SC-047** MemoryKings cargaba 0 productos: `de_urls.json` apuntaba a índices `/subcategorias/` en vez de
  `/listados/` · Spec: `carga-scraper` (R5, R7) (2026-12-28, pendiente de commit)
  - Done when: la config de 003 solo tiene `/listados/` (un índice es error de configuración), sin listados repetidos;
    tests sin red de índice (0 productos) y listado.
  - 197 listados tomados de la grilla de 16 índices del 2026-12-28; pausa de 2 s. `tests/test_memorykings_listados.py`.
  - Dueño (2026-12-28): aprobó los listados incluidos y excluidos, y separar "Case | Fuentes" en Cases y Fuentes de
    poder (10 + 10 listados, `canonical` fijo).
  - Falta: una corrida real. Paginación: SC-013.

## Bloque 4 — Orquestación

- [~] **SC-030** Corrida completa y Dockerfile · Spec: `../compufinder-workspace/specs/despliegue-beta.md` (R6) + `carga-scraper`
  - Hecho (2026-12-20): `main.py` (termina con código != 0 si falla), `corrida.py`, `config_corrida.py`, `Dockerfile` +
    `.dockerignore`, `tests/test_corrida.py`. CGS `headless=True`; MemoryKings `scrape_listing(url)`.
  - **S1 (dueño, 2026-12-20):** categoría mixta por título (MemoryKings "Case | Fuentes") con `clasificador` en la config
    (`categorias.py`, `tests/test_categoria_mixta.py`). Desde SC-047 (2026-12-28) MemoryKings tiene dos ítems, Cases y
    Fuentes, y ningún ítem usa `clasificador`; el mecanismo sigue en el código.
  - Verificado (2026-12-21, sin red): la imagen se construye (3,3 GB) y, como `scraper` (uid 1000) con `--network none`,
    importa el paquete, incluye `de_urls.json` y Chromium abre una página local. Sin probar: una corrida completa.
  - Falta: el servicio en `deploy/` (lead), SC-033 y las variables `IMAGES_*` (spec `imagenes-s3`).
- [x] **SC-031** Cierre del pipeline · Spec: `carga-scraper` (R10, D2, B5): `src/pc_scraper/cierre.py` +
  `tests/test_cierre.py`. El contrato del cierre coincide con el backend (BE-064). Mergeado (PR #7).
- [x] **SC-032** Revalidación del front (R11, B4): en `cierre.py`, 3 reintentos; si falla, la corrida queda cerrada.
  Mergeado (PR #7).
- [~] **SC-033** Publicar la imagen en ECR · Spec: `despliegue-beta` (R1, §4). Necesita la cuenta AWS.
  - Done when: imagen en ECR, definición de tarea y variables documentadas; E5 y E7 verificados.
  - Hecho (2026-12-22): `.github/workflows/ci.yml` (tests en PR; publica con OIDC si existe `vars.AWS_REGION`,
    con el rol de `secrets.AWS_ROLE_ARN`; el release re-etiqueta la imagen del SHA, ADR 0015), README §3.2, `pylance` fuera y `pytest-playwright` en dev, `chmod` en la capa de Chromium.
  - Imagen: 3,3 GB → 1,53 GB (comprimida 892 → 419 MB), con `playwright install --only-shell`. Verificado sin red y
    como uid 1000: el scraper de CGS recorre dos páginas locales y `main` sin variables sale con código 1 y el motivo.
  - Sin verificar: el workflow en GitHub.
  - Falta: cuenta AWS (A6, A10, A13), E5 y E7. Los `-m postgres` no corren en CI (necesitan las migraciones del backend).

## Bloque 5 — Salud · Spec: `../compufinder-workspace/specs/scraper/salud-y-reparacion.md`

- [x] **SC-040** Chequeos H1–H7, `status` y `checks` en `products_scraperun.stores` (R1, R2). Done when: E1, E2, B1, B2 con test.
  - `salud.py`, `src/config/salud.toml`, `tests/test_salud.py` (2026-12-22, sin commit).
  - H2/H6 comparan con la última corrida en la que la tienda cargó (`ok` o `degraded`, `contrato-datos`).
- [x] **SC-041** Copias en `snapshots/` (30 días) y aviso por correo al terminar (R3, R4, D1). Done when: E1 con test.
  - `copias.py`, `aviso.py` (SMTP; probado solo con dobles). Falta: cuenta de correo, variables en `.env.example` y en
    `deploy/`, y dónde persisten las copias en Fargate (D4).
- [x] **SC-042** Validación de links e imágenes (R5). Done when: E3 con test.
- [~] **SC-045** Diagnóstico por página, copias en S3 y corrida de solo diagnóstico · Spec: `salud-y-reparacion` (R3, D4);
  encargo del dueño del 2026-12-23. Done when: con la corrida de diagnóstico se sabe por qué fallan 001–003.
  - Hecho (2026-12-23): `diagnostico.py`, `SubidorS3` en `copias.py` (`SNAPSHOTS_BUCKET`,
    `SNAPSHOTS_PREFIX`), `--solo-diagnostico [--tiendas]` y `tests/test_diagnostico.py`. Sin red.
  - Falta: variables en `.env.example`, bucket y permiso del rol de tarea (lead), publicar la imagen y correr el
    diagnóstico (con permiso del dueño).
  - ❓ Precisar la spec: esta tarea no está en su §7; R3 dice "hasta 5 páginas" (el diagnóstico guarda hasta 40) y solo
    tiendas `error`/`degraded` (ahora también las páginas caídas de una `ok`).
  - ❓ ¿Se permite cargar solo algunas tiendas? Choca con `carga-scraper` R9 (`ok` = cargaron todas).

## Bloque 6 — Homologación · Spec: `../compufinder-workspace/specs/homologacion-productos.md` (ADR 0018)

- [x] **SC-050** Paso `homologar`, fase 1 (R1–R4, R10), portando `grouping.py`. Done when: E1–E3, E8, B1–B3 con test.
  - `homologacion.py`, `tests/test_homologacion.py` y un test `-m postgres` (2026-12-22, sin commit).
  - ❗ Se despliega junto con BE-072: si el cierre sigue corriendo `agrupar_productos`, pisa los grupos.
  - Sin prefijo para MPN truncados de Impacto (decisión del lead, pendiente de consultar al dueño): fase 2.
  - R2: solo `group_locked` fija una oferta; una `llm` sin MPN en común se conserva.
- [ ] **SC-052** Prueba de modelos LLM: ~100 pares etiquetados por el dueño, tabla comparativa (D1). Va antes de SC-051.
  Done when: tabla con aciertos, falsos positivos, costo y latencia; el dueño elige el modelo.
- [ ] **SC-051** Fase 2 con LLM, validador, caché y tope (R5–R9, R11). Done when: E4–E7, B4, B5 con test (LLM simulado).

---

## Cómo se actualiza este archivo

1. Al empezar una tarea: `[ ]` → `[~]`.
2. Al terminar: `[x]`, con fecha y "pendiente de commit" (o el hash del commit).
3. Tarea nueva: siguiente ID libre del bloque.
