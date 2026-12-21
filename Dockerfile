# Pinned by tag and digest; bump both together (docker pull python:3.11-slim-bookworm).
FROM python:3.11-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Unprivileged user with a fixed uid so a read-only container and volume permissions are predictable.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin stonesync

# Dependencies first so they cache; pytest is a dev-only dependency.
COPY requirements.txt .
RUN grep -vi '^pytest' requirements.txt > /tmp/runtime-requirements.txt \
    && pip install -r /tmp/runtime-requirements.txt \
    && rm /tmp/runtime-requirements.txt

# Only what the server serves or imports; root-owned and read-only to the app user.
COPY server ./server
COPY frontend ./frontend
COPY scripts/gen_sounds.py ./scripts/gen_sounds.py
USER 10001:10001

EXPOSE 8080

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python3", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/go', timeout=3)"]

# Binds all interfaces inside the container; the deployment decides who can reach it
# (e.g. `docker run -p 127.0.0.1:8080:8080`). The repo's docker-compose.yml publishes on all interfaces.
CMD ["uvicorn", "server.app:app", "--host", "0.0.0.0", "--port", "8080"]
