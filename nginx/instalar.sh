#!/usr/bin/env bash
# Instala nginx con los límites de Ethos Send (Debian / Raspberry Pi OS).
#   sudo ./nginx/instalar.sh
# La app debe estar en el 5056 (./servicio.sh ya lo hace): el 5055 es para nginx.
# Se puede repetir para aplicar cambios de ethos-send.conf. No toca la app ni el túnel.
set -euo pipefail

[ "$(id -u)" = 0 ] || { echo "Ejecuta: sudo $0" >&2; exit 1; }
ORIGEN=$(dirname "$(readlink -f "$0")")/ethos-send.conf
DESTINO=/etc/nginx/conf.d/ethos-send.conf

if ! dpkg -s nginx >/dev/null 2>&1; then
    apt-get update
    apt-get install -y nginx
    # La web de ejemplo escucha en el puerto 80 de toda la red. Solo se quita si nginx es nuevo.
    rm -f /etc/nginx/sites-enabled/default
fi

ANTERIOR=$(mktemp)
trap 'rm -f "$ANTERIOR"' EXIT
[ ! -f "$DESTINO" ] || cp "$DESTINO" "$ANTERIOR"
install -m 644 "$ORIGEN" "$DESTINO"
if ! nginx -t; then
    if [ -s "$ANTERIOR" ]; then install -m 644 "$ANTERIOR" "$DESTINO"; else rm -f "$DESTINO"; fi
    echo "ERROR: configuración no válida; se dejó la anterior." >&2
    exit 1
fi
systemctl enable nginx
systemctl restart nginx

codigo=$(curl -s -m 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:5055/ || true)
if [ "$codigo" = 200 ]; then
    echo "Listo: nginx responde en http://127.0.0.1:5055"
else
    echo "nginx está activo, pero la app no responde (código $codigo). Arráncala con ./servicio.sh"
fi
echo "El Service del túnel en Cloudflare debe ser http://localhost:5055 (nginx), nunca el 5056 (la app)."
