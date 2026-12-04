# ----------------------------------------------------------------
# AI Chemical Risk Assessment Generator — container image
# ----------------------------------------------------------------
FROM python:3.11-slim

# System deps: build tools for PyMuPDF, plus locale support
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        libmupdf-dev \
        ca-certificates \
        curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies first (better Docker layer caching)
COPY requirements.txt ./
# CPU-only PyTorch first, so sentence-transformers does not pull the CUDA build.
RUN pip install --no-cache-dir --upgrade pip \
 && pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir -r requirements.txt

# Download the embedding and reranker models at build time so the first
# assessment does not wait for them (cached in the image).
ENV HF_HOME=/app/.cache/huggingface
RUN python -c "from sentence_transformers import SentenceTransformer, CrossEncoder; \
SentenceTransformer('BAAI/bge-base-en-v1.5'); CrossEncoder('BAAI/bge-reranker-base')"

# Copy application code, then run as a non-root user
COPY . .
RUN useradd --create-home appuser && mkdir -p data outputs && chown -R appuser /app
USER appuser

# Streamlit configuration
ENV PORT=8080 \
    STREAMLIT_SERVER_ADDRESS=0.0.0.0 \
    STREAMLIT_SERVER_HEADLESS=true \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD curl -fsS http://localhost:${PORT}/_stcore/health || exit 1

# Cloud Run sets $PORT; default 8080 locally.
CMD streamlit run app_health_saas.py --server.port=${PORT}
