---
paths:
  - "**"
---

# Seguridad

- Nunca leer, imprimir ni commitear `.env` ni credenciales de la base o de la nube. Para saber qué variables
  existen: `.env.example` (sin valores).
- **Ningún secreto en código, notebooks ni comentarios** (tampoco "de ejemplo"). Si aparece uno, avisar al dueño:
  hay que rotarlo, no solo borrarlo (queda en el historial de git).
- `pruebas.ipynb` se versiona con sus salidas: revisar que no queden cadenas de conexión ni tokens antes de commitear.
