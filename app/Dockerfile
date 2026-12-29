# Project-KG · Single-container build (Vue 3 + Vite frontend & FastAPI backend)
ARG NODE_IMAGE=node:22-slim
ARG PYTHON_IMAGE=python:3.13-slim
ARG NPM_REGISTRY=https://registry.npmjs.org
ARG PIP_INDEX=https://pypi.org/simple

FROM ${NODE_IMAGE} AS web
ARG NPM_REGISTRY
WORKDIR /web
COPY web/package*.json ./
RUN npm config set registry "$NPM_REGISTRY" && npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM ${PYTHON_IMAGE} AS runtime
ARG PIP_INDEX
ENV PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -i "$PIP_INDEX" -r requirements.txt
COPY backend/ ./backend/
COPY --from=web /web/dist ./static
RUN mkdir -p /app/appdata /app/uploads /app/backups /app/attachments \
 && chmod -R a+rX /app/backend /app/static
EXPOSE 8080
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8080"]
