# Scraper de CompuFinder para ECS Fargate (spec despliegue-beta R6, SC-030). Una tarea = una corrida completa:
#   docker build -t compufinder-scraper .
# Toda la configuración llega por variables de entorno (ver .env.example); ningún secreto va en la imagen.
# `src/config/de_urls.json` entra con `COPY src` (SC-001); si no existe, la corrida
# termina con error de configuración.
FROM python:3.11-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.8 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src

WORKDIR /app

# Dependencias primero (capa cacheable); Chromium con sus librerías del sistema. `--only-shell`: solo el navegador sin
# pantalla, que es el que usa `headless=True`; un scraper con `headless=False` no arrancaría en esta imagen.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project \
    && uv run --no-sync playwright install --with-deps --only-shell chromium \
    && chmod -R a+rX /ms-playwright \
    && rm -rf /var/lib/apt/lists/*
# El chmod va en la misma capa que la instalación: en otra, Docker duplicaría el navegador completo.

COPY src ./src

# Sin root. (Playwright lanza Chromium sin su sandbox por defecto.)
RUN useradd --create-home scraper && install -d -o scraper -g scraper /app/snapshots
USER scraper

# Termina con código != 0 si la corrida falla (la alarma de CloudWatch avisa, R6).
CMD ["/app/.venv/bin/python", "-m", "pc_scraper.main"]
