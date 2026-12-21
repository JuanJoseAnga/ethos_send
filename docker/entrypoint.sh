#!/bin/sh
# Arranque del contenedor: datos persistentes en /data, pantalla virtual para Chromium,
# noVNC para ver esa pantalla (escanear el QR) y la aplicación.
set -eu

# --- 1. Todo lo que cambia vive en el volumen /data ----------------------------
mkdir -p /data/datos/colas /data/uploads /data/reportes /data/whatsapp
touch /data/resultados_envio.csv
for d in datos uploads reportes; do
    rm -rf "/app/$d"
    ln -s "/data/$d" "/app/$d"
done

# --- 2. Pantalla virtual donde se abren las ventanas de WhatsApp Web -------------
rm -f /tmp/.X99-lock
Xvfb :99 -screen 0 "${ETHOS_PANTALLA:-1440x900x24}" -nolisten tcp &
for _ in 1 2 3 4 5 6 7 8 9 10; do [ -e /tmp/.X11-unix/X99 ] && break; sleep 0.5; done
fluxbox >/dev/null 2>&1 &

# --- 3. noVNC: ver esa pantalla desde el navegador (solo con contraseña) ---------
if [ -n "${VNC_PASSWORD:-}" ]; then
    mkdir -p "$HOME/.vnc"
    x11vnc -storepasswd "$VNC_PASSWORD" "$HOME/.vnc/passwd" >/dev/null
    x11vnc -display :99 -rfbauth "$HOME/.vnc/passwd" -localhost -forever -shared -quiet -rfbport 5900 &
    websockify --web /usr/share/novnc 6080 127.0.0.1:5900 >/dev/null 2>&1 &
    echo "noVNC listo en el puerto 6080 (abre /vnc.html)."
else
    echo "AVISO: sin VNC_PASSWORD no se levanta noVNC; no podrás escanear el QR de las cuentas."
fi

# --- 4. Primer usuario (opcional, solo si aún no hay ninguno) --------------------
if [ -n "${ADMIN_EMAIL:-}" ] && [ -n "${ADMIN_PASSWORD:-}" ]; then
    python - <<'PY'
import os
from identidad import servicio, control
info = servicio.preparar()
if not info["usuarios"]:
    f = control.obtener().ficha_por_slug(info["empresa"])
    servicio.crear_usuario_con_membresia(f.id, os.environ["ADMIN_EMAIL"], os.environ.get("ADMIN_NOMBRE", "Administrador"),
                                         "admin", os.environ["ADMIN_PASSWORD"])
    print(f"Administrador creado: {os.environ['ADMIN_EMAIL']} (empresa {info['empresa']})")
PY
fi

# --- 5. La aplicación ------------------------------------------------------------
exec python app.py
