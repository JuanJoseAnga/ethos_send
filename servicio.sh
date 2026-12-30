#!/usr/bin/env bash
# Ethos Send: instala lo que falte y levanta el servicio en segundo plano.
#
#   ./servicio.sh             instala/actualiza lo necesario y arranca
#   ./servicio.sh parar       lo detiene (corta cualquier envío en curso)
#   ./servicio.sh reiniciar   parar + arrancar
#   ./servicio.sh estado      dice si está corriendo
#   ./servicio.sh log         muestra el registro en vivo (Ctrl+C para salir)
#   ./servicio.sh instalar    lo deja como servicio del sistema: arranca solo, junto con nginx y el firewall
#   ./servicio.sh operador    crea un usuario que solo envía (pregunta correo, nombre y contraseña)
#   ./servicio.sh usuarios    lista los usuarios; ./servicio.sh clave CORREO cambia una contraseña
#
# La app escucha en el 5056; nginx la publica en el 5055 (ver nginx/).
# Otro puerto:  ETHOS_PORT=5060 ./servicio.sh
set -euo pipefail

cd "$(dirname "$(readlink -f "$0")")"
RAIZ=$PWD
PUERTO=${ETHOS_PORT:-5056}
LOG=$RAIZ/datos/servicio.log
NODE_BASE=$HOME/.local/opt
URL=http://localhost:$PUERTO
# Con nginx instalado se entra por el 5055
if [ "$PUERTO" = 5056 ] && [ -f /etc/nginx/conf.d/ethos-send.conf ]; then URL=http://localhost:5055; fi

paso()  { printf '\n==> %s\n' "$*"; }
UNIDAD=ethos-send.service
con_systemd() { [ "$PUERTO" = 5056 ] && [ "$(systemctl show -p WorkingDirectory --value "$UNIDAD" 2>/dev/null)" = "$RAIZ" ]; }
error() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

# PID de app.py arrancado desde ESTA carpeta (no toca otros programas)
pid_servicio() {
    local p
    for p in $(pgrep -u "$(id -u)" -f 'python[0-9.]* (-u )?app\.py$' || true); do
        if [ "$(readlink "/proc/$p/cwd" 2>/dev/null || true)" = "$RAIZ" ]; then
            echo "$p"
            return
        fi
    done
}

responde() { curl -fs -m 3 -o /dev/null "http://127.0.0.1:$PUERTO/"; }

node_sirve() {
    command -v node >/dev/null && command -v npm >/dev/null &&
        node -e 'const [a,b,c]=process.versions.node.split(".").map(Number);
                 process.exit((a===22&&(b>22||(b===22&&c>=3)))||(a===24&&b>=15)||a>=26?0:1)'
}

preparar_node() {
    node_sirve && return
    local d arq archivo tmp base=https://nodejs.org/dist/latest-v22.x
    for d in "$NODE_BASE"/node-v*/bin; do
        [ -x "$d/node" ] || continue
        PATH=$d:$PATH
        node_sirve && return
    done
    case $(uname -m) in
        aarch64) arq=arm64 ;;
        x86_64)  arq=x64 ;;
        *) error "Instala Node 22 a mano: no hay descarga automática para $(uname -m)." ;;
    esac
    paso "Descargando Node 22 en $NODE_BASE"
    tmp=$(mktemp -d)
    curl -fsSL "$base/SHASUMS256.txt" -o "$tmp/sumas"
    archivo=$(grep -o "node-v22[0-9.]*-linux-$arq\.tar\.xz" "$tmp/sumas" | head -n 1)
    curl -fsSL "$base/$archivo" -o "$tmp/$archivo"
    (cd "$tmp" && grep " $archivo\$" sumas | sha256sum -c -) || error "La descarga de Node no coincide con su suma."
    mkdir -p "$NODE_BASE"
    tar -xJf "$tmp/$archivo" -C "$NODE_BASE"
    rm -rf "$tmp"
    PATH=$NODE_BASE/${archivo%.tar.xz}/bin:$PATH
    node_sirve || error "Node se descargó, pero no funciona."
}

preparar_python() {
    local suma marca=.venv/.requisitos
    command -v python3 >/dev/null || error "Falta python3."
    [ -x .venv/bin/python ] || { paso "Creando el entorno de Python"; python3 -m venv .venv; }
    suma=$(sha256sum < requirements.txt)
    if [ "$(cat "$marca" 2>/dev/null || true)" != "$suma" ]; then
        paso "Instalando dependencias de Python"
        .venv/bin/python -m pip install -q -r requirements.txt
        echo "$suma" > "$marca"
    fi
}

preparar_front() {
    local suma marca=node_modules/.requisitos indice=dist/agent-ui/browser/index.html
    export NG_CLI_ANALYTICS=false
    cd agent-ui
    suma=$(sha256sum < package-lock.json)
    if [ ! -f "$indice" ] || [ -n "$(find src public angular.json package-lock.json tsconfig*.json -newer "$indice" -print -quit)" ]; then
        preparar_node
        if [ "$(cat "$marca" 2>/dev/null || true)" != "$suma" ]; then
            paso "Instalando dependencias del front"
            npm ci --no-audit --no-fund
            echo "$suma" > "$marca"
        fi
        paso "Compilando el front"
        npm run build
        touch "$indice"
    fi
    cd "$RAIZ"
}

arrancar() {
    local pid
    pid=$(pid_servicio)
    if [ -n "$pid" ]; then
        echo "Ya está corriendo (PID $pid). Para aplicar cambios: ./servicio.sh reiniciar"
        return
    fi
    if (exec 3<>"/dev/tcp/127.0.0.1/$PUERTO") 2>/dev/null; then
        error "Otro programa usa el puerto $PUERTO. Prueba: ETHOS_PORT=5060 ./servicio.sh"
    fi
    paso "Arrancando el servicio"
    mkdir -p datos
    ( umask 077; : >> "$LOG" )
    if con_systemd; then
        sudo systemctl start "$UNIDAD"
        esperar "$(systemctl show -p MainPID --value "$UNIDAD")"
        return
    fi
    ETHOS_PORT=$PUERTO ETHOS_SERVIDOR=${ETHOS_SERVIDOR:-waitress} ETHOS_ABRIR_NAVEGADOR=${ETHOS_ABRIR_NAVEGADOR:-0} \
        setsid nohup .venv/bin/python -u app.py >> "$LOG" 2>&1 < /dev/null &
    esperar $!
}

esperar() {
    local pid=$1
    for _ in $(seq 60); do
        if responde; then
            echo "Listo: $URL"
            if [ -z "$(.venv/bin/python -m identidad.cli listar)" ]; then
                echo "Aún no hay usuarios. Crea el primero con:"
                echo "  .venv/bin/python -m identidad.cli crear-usuario --email TU@CORREO --nombre \"Tu Nombre\" --rol admin"
            fi
            return
        fi
        [ -d "/proc/$pid" ] || break
        sleep 0.5
    done
    tail -n 20 "$LOG" >&2
    error "El servicio no respondió. Registro completo: $LOG"
}

parar() {
    local pid
    pid=$(pid_servicio)
    [ -n "$pid" ] || { echo "No estaba corriendo."; return; }
    if con_systemd && [ "$(systemctl show -p MainPID --value "$UNIDAD")" = "$pid" ]; then
        sudo systemctl stop "$UNIDAD"
    else
        kill "$pid"
    fi
    for _ in $(seq 40); do
        kill -0 "$pid" 2>/dev/null || { echo "Detenido."; return; }
        sleep 0.5
    done
    error "El proceso $pid no terminó."
}

estado() {
    local pid
    pid=$(pid_servicio)
    if [ -z "$pid" ]; then
        echo "Detenido."
        return 1
    fi
    if responde; then
        echo "Corriendo (PID $pid): $URL"
    else
        echo "El proceso $pid existe, pero no responde en el puerto $PUERTO."
        return 1
    fi
}

instalar() {
    local v entorno=""
    [ "$PUERTO" = 5056 ] || error "El servicio del sistema usa siempre el puerto 5056."
    [ -f /etc/nginx/conf.d/ethos-send.conf ] || error "Instala antes nginx: sudo ./nginx/instalar.sh"
    # Chromium necesita el escritorio, y su llavero para leer la sesión de WhatsApp ya guardada
    [ -n "${DISPLAY:-}" ] || error "Ejecútalo desde una terminal del escritorio, no por SSH."
    for v in DISPLAY WAYLAND_DISPLAY XAUTHORITY XDG_RUNTIME_DIR XDG_SESSION_TYPE XDG_CURRENT_DESKTOP \
             DESKTOP_SESSION DBUS_SESSION_BUS_ADDRESS LANG; do
        [ -z "${!v:-}" ] || entorno+="Environment=\"$v=${!v}\""$'\n'
    done
    mkdir -p datos
    ( umask 077; : >> "$LOG" )
    sudo tee "/etc/systemd/system/$UNIDAD" >/dev/null <<FIN
# Generado por servicio.sh instalar
[Unit]
Description=Ethos Send
Wants=nginx.service nftables.service network-online.target
After=nginx.service nftables.service network-online.target

[Service]
User=$(id -un)
WorkingDirectory=$RAIZ
EnvironmentFile=-$RAIZ/.env
Environment=ETHOS_PORT=5056 ETHOS_SERVIDOR=waitress ETHOS_ABRIR_NAVEGADOR=0
${entorno}ExecStart=$RAIZ/.venv/bin/python -u app.py
StandardOutput=append:$LOG
StandardError=inherit
Restart=on-failure
RestartSec=5
# Al reiniciar la app no se cierran las ventanas de WhatsApp Web
KillMode=process

[Install]
WantedBy=multi-user.target
FIN
    sudo systemctl daemon-reload
    sudo systemctl enable "$UNIDAD"
    parar
    arrancar
}

preparar() { preparar_python; preparar_front; }

case ${1:-arrancar} in
    arrancar)  preparar; arrancar ;;
    parar)     parar ;;
    reiniciar) preparar; parar; arrancar ;;   # se prepara antes: si algo falla, el actual sigue vivo
    estado)    estado ;;
    instalar)  preparar; instalar ;;
    log)       tail -n 50 -f "$LOG" ;;
    operador)  shift; preparar_python; .venv/bin/python -m identidad.cli crear-operador "$@" ;;
    usuarios)  preparar_python; .venv/bin/python -m identidad.cli listar ;;
    clave)     [ -n "${2:-}" ] || error "Uso: ./servicio.sh clave CORREO"
               preparar_python; .venv/bin/python -m identidad.cli cambiar-clave --email "$2" ;;
    *)         sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
