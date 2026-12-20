# Golden Hour 2.0 API (prototype). Owner: M2 (M2-06). Not a production image: see docs/v2/07_DEPLOYMENT.md.
# Only the v2 code and the statewide-001 manifest and schema are copied. The 99 MB release database and the
# CSV/JSON release files are NOT copied: compose mounts the release folder read-only, and the active
# database lives in a named volume. Keys are never copied in; they come from the environment at run time.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Runtime dependencies imported by api/v2, core_v2 and scripts/v2/import_release.py.
# httpx is needed by the provider adapters even in mock mode. pyproject.toml is not installed, so the
# heavy v1 pipeline dependencies (pandas, geopandas, reportlab) are not pulled in.
RUN pip install \
      "fastapi>=0.110" "uvicorn[standard]>=0.29" "pydantic>=2.6" "httpx>=0.27" \
      "jsonschema>=4.18" "referencing>=0.30" "pyyaml>=6.0"

COPY api ./api
COPY core_v2 ./core_v2
COPY contracts/v2 ./contracts/v2
COPY db/v2 ./db/v2
COPY config/v2 ./config/v2
COPY scripts/v2 ./scripts/v2
COPY data/statewide/releases/statewide-001/manifest.json ./data/statewide/releases/statewide-001/manifest.json
COPY data/statewide/releases/statewide-001/dataset.schema.json ./data/statewide/releases/statewide-001/dataset.schema.json

# Non-root runtime user. The database folder is the only writable path under /app.
RUN useradd --system --uid 10001 --home-dir /app --shell /usr/sbin/nologin golden \
 && mkdir -p /app/data/out \
 && chown golden:golden /app/data/out
USER golden

EXPOSE 8000
# Bind inside the container network only. compose does not publish this port; put a TLS reverse proxy in front.
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
