# SL-AstraCore - Repository Observatory
# The base is pinned by digest so a rebuilt image is the same OS layer the
# last one was tested on; a floating `-slim` tag silently moves.
FROM python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY pyproject.toml README.md ./
COPY astra/ astra/
COPY dashboard_app.py dashboard_real.html manifest.webmanifest favicon.ico ./
COPY static/ static/
RUN pip install --no-cache-dir .

# Non-root runtime; repo DBs and journal live in this mounted volume.
ENV ASTRA_HOME=/data ASTRA_HOST=0.0.0.0
RUN mkdir -p /data && useradd -m astra && chown -R astra:astra /data /app
USER astra

EXPOSE 8780

# Liveness: the dashboard binds 8780; a token-gated /api/health would answer
# 401 to Docker's probe, so the check is a plain TCP connect.
HEALTHCHECK --interval=30s --timeout=3s --start-period=15s --retries=3 \
    CMD python -c "import socket; socket.create_connection(('127.0.0.1', 8780), 3)"

CMD ["python", "dashboard_app.py"]
