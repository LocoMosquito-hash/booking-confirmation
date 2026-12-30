# syntax=docker/dockerfile:1
FROM python:3.12-slim

WORKDIR /src
COPY . .
RUN pip install --no-cache-dir .

# The services write to ./data. A new named volume copies the owner of this folder.
WORKDIR /service
RUN useradd --system --uid 1001 service && install -d -o service data
USER service

# The app to run and its port come from compose.yaml.
ENTRYPOINT ["python", "-m", "uvicorn", "--host", "0.0.0.0", "--workers", "1"]
