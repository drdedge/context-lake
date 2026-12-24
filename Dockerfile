# Building inside a firm's own network (docs/guides/own-copy.md): the first two settings name base images in the firm's
# registry, the next two its package mirrors. Logins for the mirrors go in as build secrets, never as settings.
ARG NODE_IMAGE=node:24-slim
ARG PYTHON_IMAGE=python:3.14-slim

# --- web build ---
FROM ${NODE_IMAGE} AS web
WORKDIR /src/apps/web
COPY apps/web/package*.json ./
# Unset: registry.npmjs.org, or what the npmrc secret names
ARG NPM_CONFIG_REGISTRY
RUN --mount=type=secret,id=npmrc,target=/root/.npmrc npm ci
COPY apps/web/ ./
# The explainer page (docs/explainer) is copied into public/ by the prebuild step and served at <base>/explainer.html.
COPY docs/explainer/ /src/docs/explainer/
ARG VITE_BASE_PATH=/ecl/
ENV VITE_BASE_PATH=$VITE_BASE_PATH
RUN npm run build

# --- runtime ---
FROM ${PYTHON_IMAGE}
ENV PYTHONUNBUFFERED=1 PYTHONUTF8=1 PIP_NO_CACHE_DIR=1
# ripgrep runs the text search. A base image that already has it needs no Debian mirror
RUN command -v rg || (apt-get update && apt-get install -y --no-install-recommends ripgrep && rm -rf /var/lib/apt/lists/*); rg --version
RUN useradd -u 10001 -m ecl
WORKDIR /app
# Editable install: the code locates fixtures/ and apps/web/dist relative to the source tree at /app.
COPY pyproject.toml constraints.txt README.md LICENSE LICENSING.md ./
COPY packages/ packages/
COPY fixtures/ fixtures/
# The MCP server serves plugin/skills/ecl-curate/SKILL.md as its curate prompt (ECL_SKILL_PATH overrides).
COPY plugin/ plugin/
COPY scripts/backup.sh scripts/backup.sh
# Optional sign-in module, for example --build-arg EXTRAS=[signin-entra] (packages/signin). Empty: SSO proxy only.
ARG EXTRAS=
# Unset: pypi.org, or what the pipconf secret names
ARG PIP_INDEX_URL
RUN --mount=type=secret,id=pipconf,target=/etc/pip.conf pip install -c constraints.txt -e ".${EXTRAS}"
COPY --from=web /src/apps/web/dist /app/apps/web/dist
ENV ENVIRONMENT=production \
    AUTH_MODE=portal \
    CONTEXT_LAKE_DB=/app/data/lake.sqlite3 \
    CONTEXT_LAKE_RUNTIME_DIR=/app/data \
    CONTEXT_LAKE_SEED=none
RUN mkdir -p /app/data && chown -R ecl /app/data
USER ecl
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s CMD python -c "import urllib.request,sys;sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz').status==200 else 1)"
# One worker is deliberate: the SSE bus, caches and SQLite writer assume a single process.
CMD ["uvicorn", "context_api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers"]
