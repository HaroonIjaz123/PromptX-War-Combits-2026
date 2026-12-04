# Web UI: Flask interface (port 5000)
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY docker/requirements.txt /app/docker/requirements.txt
RUN pip install --no-cache-dir -r docker/requirements.txt
COPY relief.py ingest.py app.py /app/
COPY core /app/core
COPY services /app/services
COPY web /app/web
EXPOSE 5000
CMD ["python", "-c", "import app; app.app.run(host='0.0.0.0', port=5000)"]
