# --- frontend build stage (EPIC-07) ---
FROM node:22-slim AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ .
RUN npm run build

# --- python runtime ---
FROM python:3.12-slim AS runtime
WORKDIR /app
ENV PYTHONUNBUFFERED=1
# Non-editable install lands under site-packages; point the code at the tree that
# actually holds config/ prompts/ frontend/ (see app/config/settings.py).
ENV APP_ROOT=/app

# Exactly the versions in uv.lock, using the image's own Python.
# Compiled now, because the app user cannot write bytecode and would compile on every start.
ENV UV_PYTHON=/usr/local/bin/python UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock README.md ./
COPY src/ src/
RUN pip install --no-cache-dir uv==0.11.6 \
    && uv sync --locked --no-editable --no-cache --compile-bytecode
ENV PATH="/app/.venv/bin:$PATH"

COPY config/ config/
COPY prompts/ prompts/
COPY data/ data/
COPY docker-entrypoint.sh ./
COPY --from=frontend /build/dist frontend/dist

# The entrypoint starts as root only to fix volume ownership, then becomes "app".
RUN useradd --system --create-home --home-dir /home/app --user-group app \
    && mkdir -p data /data && chown -R app:app data /data \
    && chmod +x docker-entrypoint.sh
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s CMD \
    python -c "import os, urllib.request as u; u.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8000') + '/api/health')"
ENTRYPOINT ["./docker-entrypoint.sh"]
# Bind $PORT when the platform injects one (Render), fall back to 8000 (Fly, compose, local).
CMD ["sh", "-c", "exec uvicorn app.api.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
