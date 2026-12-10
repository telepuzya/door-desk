FROM python:3.12.8-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN useradd -m -u 1000 app
COPY --chown=app:app . .
RUN mkdir -p state logs && chown -R app:app state logs
USER app
ENV APP_ENV=production DOCS_ENABLED=false DATA_DIR=/app/state LOG_FILE=
EXPOSE 7860
CMD ["sh", "-c", "python scripts/init_data.py && exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port ${PORT:-7860}"]
