# One image: builds the web app, trains the delay-risk model, then serves everything from FastAPI on :8000.
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/ backend/
COPY --from=web /web/dist web/dist
WORKDIR /app/backend
# Train once at build time so the container starts with the model ready (about a minute).
RUN python -m linehaul.predict --seeds 16
RUN useradd --create-home app && chown -R app /app
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/health')"
CMD ["uvicorn", "linehaul.api:app", "--host", "0.0.0.0", "--port", "8000"]
