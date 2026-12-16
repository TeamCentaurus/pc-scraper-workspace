---
paths:
  - "src/pc_scraper/**"
---

# Carga a la base (tablas de Django del backend)

Las tablas `products_*` son del backend (`../CompuFinder_BackEnd`, Django). Este repo solo escribe datos.

- **Nunca** crear, alterar ni borrar tablas o columnas desde aquí. Un cambio de esquema es una migración del backend.
- Escribir solo las columnas del contrato (`../compufinder-workspace/docs/contrato-scraper.md`). **No tocar**
  `group_id`, `group_locked` ni `slug` (los manejan Django y triggers).
- `products_product`: upsert por `code` (`INSERT … ON CONFLICT (code) DO UPDATE SET <columnas del contrato>`).
- `products_price` y `products_stock`: una fila por producto y corrida (historial); no actualizar filas viejas.
- No borrar productos que dejan de aparecer: el backend los marca "no vigentes" por `datetime_scraper`.
- Una corrida = una transacción por tienda: si falla a medias, no queda una tienda cargada a medias.
- Credenciales de la base solo por variables de entorno (`.env`, nunca en código). Detalle en
  `../CompuFinder_BackEnd/.claude/rules/django.md`.
