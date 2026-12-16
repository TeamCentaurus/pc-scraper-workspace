---
paths:
  - "src/pc_scraper/**"
  - "tests/**"
---

# Scrapers

- **Un scraper por tienda** en `src/pc_scraper/scrapers/`, identificado por su código de tienda (`001`…). Al agregar
  una tienda: fila nueva en `README.md` §4 y columna en el diccionario de datos (§5.1).
- El scraper **extrae**; no convierte ni limpia. Parsear precios, marcas y códigos va en `src/pc_scraper/parsers/`
  (funciones puras, fáciles de testear).
- Datos faltantes como `None` en el registro normalizado, nunca textos centinela (`"Sin dato"`) aguas abajo.
- **Montos como `Decimal`**, nunca `float`. Fechas con zona horaria (UTC al guardar).
- **Tests sin red:** HTML guardado en `tests/fixtures/<tienda>/` (una página real recortada). Ningún test llama a
  una tienda. Cada test cita el ID de la spec (`test_e2_precio_con_coma_decimal`).
- **Cortesía con las tiendas:** timeout en cada petición, pausa entre páginas, concurrencia acotada y un
  `User-Agent` fijo. No correr un scraper real sin que el dueño lo pida.
- Logging con `logging.getLogger(__name__)`, no `print` ni `logging.basicConfig` dentro de módulos.
- Si una tienda cambia su HTML y el scraper devuelve 0 productos, eso es un **error**, no una corrida vacía.
