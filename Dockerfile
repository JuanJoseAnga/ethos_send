# Ethos Send: una sola imagen con el front (Angular compilado), la API (Flask) y el motor de envío
# (Chromium + WhatsApp Web). Chromium corre en una pantalla virtual (Xvfb) que se ve por noVNC,
# para escanear el QR de cada cuenta desde el navegador.

# ---------------------------------------------------------------- 1. front
FROM node:22-bookworm-slim AS front
WORKDIR /front
COPY agent-ui/package.json agent-ui/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY agent-ui/angular.json agent-ui/tsconfig*.json ./
COPY agent-ui/public ./public
COPY agent-ui/src ./src
RUN npm run build

# ---------------------------------------------------------------- 2. aplicación
FROM python:3.11-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=America/Guayaquil

# Chromium y su driver (arm64 y amd64), pantalla virtual, VNC + noVNC, fuentes con emojis,
# tini para recoger los procesos de Chromium que terminan.
RUN apt-get update && apt-get install -y --no-install-recommends \
        chromium chromium-driver \
        xvfb x11vnc fluxbox novnc websockify \
        fonts-liberation fonts-noto-color-emoji fonts-dejavu-core \
        tini tzdata ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY *.py ./
COPY identidad ./identidad
COPY static ./static
COPY ejemplos ./ejemplos
COPY --from=front /front/dist/agent-ui/browser ./agent-ui/dist/agent-ui/browser
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh

# Usuario sin privilegios. Todo lo que cambia vive en /data (volumen).
RUN useradd --create-home --uid 1000 ethos \
    && chmod 755 /usr/local/bin/entrypoint.sh \
    && mkdir -p /data /tmp/.X11-unix && chmod 1777 /tmp/.X11-unix \
    && chown -R ethos:ethos /app /data
USER ethos

ENV ETHOS_HOST=0.0.0.0 \
    ETHOS_PORT=5055 \
    ETHOS_SERVIDOR=waitress \
    ETHOS_ABRIR_NAVEGADOR=0 \
    ETHOS_LOG=/data/resultados_envio.csv \
    ETHOS_PERFIL=/data/whatsapp/whatsapp_user_data \
    ETHOS_NAVEGADOR=/usr/bin/chromium \
    ETHOS_CHROME_FLAGS="--no-sandbox --disable-dev-shm-usage --disable-gpu" \
    CHROMEDRIVER=/usr/bin/chromedriver \
    DISPLAY=:99

VOLUME ["/data"]
EXPOSE 5055 6080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:5055/api/health/live || exit 1

ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/entrypoint.sh"]
