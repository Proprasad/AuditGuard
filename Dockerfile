FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    gcc \
    libpq-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy metadata and package sources before editable installation so setuptools discovers all packages
COPY pyproject.toml README.md ./
COPY src ./src
COPY data ./data
COPY eval ./eval
COPY config ./config
COPY scripts ./scripts

# Install Python dependencies (including Chainlit UI + dev checks). Add `rag` for the neural retrieval backend
# (docker-compose.yml passes AUDITGUARD_KB_IMAGE_EXTRAS to the services that search or ingest).
ARG EXTRAS=ui,dev
RUN pip install --no-cache-dir -e ".[${EXTRAS}]"

# Create non-root user (the model cache exists in the image so the hf_cache volume inherits its owner)
RUN useradd -m -u 1000 auditguard && mkdir -p /home/auditguard/.cache/huggingface \
    && chown -R auditguard:auditguard /app /home/auditguard/.cache
USER auditguard

EXPOSE 8000 8001 8010 8011 8012 8013

CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
