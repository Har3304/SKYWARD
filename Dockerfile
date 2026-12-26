FROM node:22-slim AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /app/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./
COPY --from=ui /ui/dist /app/frontend/dist
ENV SKYWARD_DATABASE_URL=sqlite:////data/skyward.db SKYWARD_STATIC_DIR=/app/frontend/dist
VOLUME /data
EXPOSE 8000
CMD ["sh", "-c", "python -m skyward.cli init-db && uvicorn skyward.api:app --host 0.0.0.0 --port 8000"]
