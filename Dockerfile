FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    gcc \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy metadata and package sources before editable installation so setuptools discovers all packages
COPY pyproject.toml README.md ./
COPY src ./src
COPY data ./data
COPY eval ./eval
COPY config ./config
COPY scripts ./scripts

# Install Python dependencies (Chainlit UI, dev checks, and the [rag] extra for compliance-kb's cross-encoder and
# Qdrant client; CPU-only torch wheels)
RUN pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu -e ".[ui,dev,rag,observability]"

# Create non-root user
# /app/var holds the SQLite DB (a named volume in docker-compose); created here so the volume is owned by the app user
RUN useradd -m -u 1000 auditguard && mkdir -p /app/var && chown -R auditguard:auditguard /app
USER auditguard

# Bake the default reranker and the MiniLM bi-encoder into the image so containers never download models at runtime
RUN python -c "from sentence_transformers import CrossEncoder; CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2')"
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"

EXPOSE 8000 8001 8010 8011 8012 8013

CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
