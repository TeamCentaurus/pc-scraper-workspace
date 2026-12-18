---
paths:
  - "src/pc_scraper/**"
---

# Carga a la base (tablas de Django del backend)

Las tablas `products_*` son del backend (`../CompuFinder_BackEnd`, Django). Este repo solo escribe datos.

- **Nunca** crear, alterar ni borrar tablas o columnas desde aquí. Un cambio de esquema es una migración del backend.
- Escribir solo las columnas del contrato (`../compufinder-workspace/docs/contrato-scraper.md`). **No tocar**
  `group_id` ni `group_locked` de `products_product` (los maneja `agrupar_productos`/admin) ni el `slug` de
  `products_company/brand/category` (lo pone un trigger; `products_product` no tiene `slug`).
- `products_product`: upsert por `code` (`INSERT … ON CONFLICT (code) DO UPDATE SET <columnas del contrato>`).
- `products_price` y `products_stock`: una fila por producto y corrida (historial); no actualizar filas viejas.
- No borrar productos que dejan de aparecer: el backend los marca "no vigentes" por `datetime_scraper`.
- `products_scraperun` (la crea el backend, BE-051): el scraper crea la fila de la corrida (`started_at`, `status`
  `running`) y escribe `loaded_at`, `status` (`ok` | `partial` | `failed`, R9) y `stores`. **`finished_at` es del
  backend** (lo pone `cerrar_corrida`): nunca escribirlo. `products_exchangerate` también la escribe el scraper (BCRP).
- Una corrida = una transacción por tienda: si falla a medias, no queda una tienda cargada a medias.
- Credenciales de la base solo por variables de entorno (`.env`, nunca en código). Detalle en
  `../CompuFinder_BackEnd/.claude/rules/django.md`.
