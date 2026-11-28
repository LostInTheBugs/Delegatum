FROM python:3.11-slim

WORKDIR /app

# Install system deps for psycopg2 + openssl (horodatage RFC 3161 des sceaux du registre)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc libpq-dev openssl && \
    rm -rf /var/lib/apt/lists/*

# Copy only what's needed — context is ./backend
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app .

# Inject VERSION from build arg (docker-compose passes it)
ARG VERSION=2026.11.010
RUN echo "$VERSION" > /app/VERSION

# Generate a proper secret key at build time (override via SD_SECRET_KEY env var)
RUN python -c "import secrets; print(f'SECRET_KEY={secrets.token_hex(32)}')" > /app/.env

EXPOSE 8005

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${SD_PORT:-8005}"]
