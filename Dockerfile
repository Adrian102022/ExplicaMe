# ExplicaMe — Producción en Render (Python 3.12 + Node 20 + FFmpeg + Chromium + motor embebido)
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    EXPLICAME_ENGINE=/app/engine \
    EXPLICAME_VOICE_PROVIDER=elevenlabs \
    EXPLICAME_VOICE_FALLBACK=none \
    EXPLICAME_PLANNER=general

WORKDIR /app

# Dependencias del sistema: FFmpeg, Node.js 20 y utilidades para Playwright Chromium
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg curl ca-certificates gnupg \
  && mkdir -p /etc/apt/keyrings \
  && curl -fsSL https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key | gpg --dearmor -o /etc/apt/keyrings/nodesource.gpg \
  && echo "deb [signed-by=/etc/apt/keyrings/nodesource.gpg] https://deb.nodesource.com/node_20.x nodistro main" > /etc/apt/sources.list.d/nodesource.list \
  && apt-get update && apt-get install -y --no-install-recommends nodejs \
  && apt-get clean && rm -rf /var/lib/apt/lists/*

# Dependencias Python
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Dependencias Node + Playwright Chromium en Linux
COPY jobs/package.json jobs/package-lock.json ./jobs/
RUN npm --prefix jobs ci --omit=dev \
  && npx --prefix jobs playwright install --with-deps chromium

# Código de la aplicación y motor audiovisual incluido en el repo
COPY backend ./backend
COPY explicame ./explicame
COPY engine ./engine
COPY frontend ./frontend
COPY panel ./panel
COPY README.md ./

RUN mkdir -p /app/.data

EXPOSE 8000

CMD ["sh", "-c", "uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
