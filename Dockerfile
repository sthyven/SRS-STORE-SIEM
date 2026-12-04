FROM python:3.12-slim

# Modul aplikasi yang dijalankan image. Bawaan: konsol SIEM.
# Pipeline storefront membangun image dengan APP_MODULE=store.main:app.
ARG APP_MODULE=main:app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_DATA_DIR=/app/data \
    STORE_DATA_DIR=/store-data \
    APP_MODULE=${APP_MODULE}

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --system --uid 10001 --create-home app \
    && mkdir -p /app/data \
    && mkdir -p /store-data \
    && chown -R app:app /app
RUN chown -R app:app /store-data

COPY --chown=app:app main.py .
COPY --chown=app:app static ./static
COPY --chown=app:app store ./store

USER app
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn ${APP_MODULE} --host 0.0.0.0 --port 8000"]
