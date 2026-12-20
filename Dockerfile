FROM python:3.11-slim
ARG BUILD_COMMIT=unknown
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 BUILD_COMMIT=${BUILD_COMMIT} SHOP_DB=/app/runtime/shop.sqlite TRACE_FILE=/app/runtime/requests.jsonl
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home --uid 10001 shop
COPY app app
COPY shop shop
COPY prompts prompts
COPY profiles profiles
COPY eval eval
COPY pipeline pipeline
COPY dags dags
COPY tests tests
COPY document_search document_search
COPY requirements-ops.txt Dockerfile ./
RUN mkdir -p runtime && chown -R shop:shop runtime
USER shop
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health',timeout=2)"
CMD ["uvicorn","app.main:create_app","--factory","--host","0.0.0.0","--port","8080"]
