FROM python:3.11-slim

WORKDIR /app

# Install system deps for psycopg2 + openssl (horodatage RFC 3161 des sceaux du registre)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc libpq-dev openssl && \
    rm -rf /var/lib/apt/lists/*

# Copy only what's needed — context is ./backend
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# app/, alembic/, alembic.ini, scripts/ et email_sender.py (tests, base et .env
# exclus par .dockerignore). « COPY app . » mettait le CONTENU de app/ dans
# /app : le module « app » était introuvable et le conteneur ne démarrait pas.
COPY . .

# Inject VERSION from build arg (docker-compose passes it)
ARG VERSION=0.0.0
RUN echo "$VERSION" > /app/VERSION

# SD_SECRET_KEY est obligatoire à l'exécution : aucune clé n'est inscrite dans l'image.

EXPOSE 8005

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${SD_PORT:-8005}"]
