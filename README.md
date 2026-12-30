# Ethos Send

Envío masivo de WhatsApp con revisión y aprobación: backend Flask + SQLite y front Angular.

La documentación funcional (roles, campañas, Docker) está en [LEEME_NEXUS.md](LEEME_NEXUS.md).
Esta guía explica cómo levantar el servicio directamente en un equipo Linux, sin Docker.

## Levantar el servicio

```bash
./servicio.sh
```

Instala lo que falte, compila el front si cambió y deja el servicio en segundo plano.
Se entra por **http://localhost:5055** si nginx está instalado (ver más abajo); sin nginx, por http://localhost:5056.
La primera vez tarda uno o dos minutos y necesita internet.

| Comando | Qué hace |
|---|---|
| `./servicio.sh` | Instala lo necesario y arranca |
| `./servicio.sh reiniciar` | Aplica cambios, por ejemplo después de un `git pull` |
| `./servicio.sh parar` | Lo detiene |
| `./servicio.sh estado` | Dice si está corriendo |
| `./servicio.sh instalar` | Lo deja como servicio del sistema: arranca solo al encender, junto con nginx |
| `./servicio.sh log` | Muestra el registro en vivo (`datos/servicio.log`) |
| `./servicio.sh operador` | Crea un usuario que solo envía (pregunta correo, nombre y contraseña) |
| `./servicio.sh usuarios` | Lista los usuarios |
| `./servicio.sh clave CORREO` | Cambia la contraseña de un usuario |

Para usar otro puerto, ponlo en cada comando: `ETHOS_PORT=5060 ./servicio.sh`.

- **`parar` y `reiniciar` cortan los envíos en curso.** Comprueba antes que no haya ninguno activo.
- Con `instalar`, la app arranca nginx y el firewall (`nftables`) si no están activos, y se reinicia sola si se cae.
  Necesita nginx instalado y que el usuario inicie sesión en el escritorio para poder abrir WhatsApp Web.
  Desde entonces, arrancar, parar y reiniciar usan `sudo`.
- Solo se puede abrir desde el propio equipo. Desde otro, usa un túnel SSH (si el firewall lo permite) y abre http://localhost:5055:
  `ssh -L 5055:localhost:5055 USUARIO@IP_DEL_EQUIPO`

### Requisitos

- Linux ARM64 o x86_64, con `python3` (y su módulo `venv`), `curl`, `tar` y `xz`.
- Chromium, Chrome o Edge, y una sesión de escritorio: WhatsApp Web se abre en una ventana.
- Node no hace falta instalarlo: si no hay una versión compatible, el script descarga la 22 oficial en `~/.local/opt`.

## Protección del túnel (nginx)

Recorrido: internet → Cloudflare → cloudflared → nginx (`127.0.0.1:5055`) → app (`127.0.0.1:5056`).

1. Levanta la app con `./servicio.sh` (usa el 5056; `python app.py` a secas intentaría usar el 5055).
2. Bloquea con el firewall las conexiones entrantes: el túnel solo necesita salida, no hay que abrir puertos.
3. Instala nginx y sus límites: `sudo ./nginx/instalar.sh` (repítelo si cambias `nginx/ethos-send.conf`).
4. En Cloudflare, el Service del túnel debe ser `http://localhost:5055`. Nunca el 5056: se saltaría nginx.

Limita los intentos de login, las peticiones, las conexiones y el tamaño de los envíos por visitante.
Los valores están en `nginx/ethos-send.conf`.

Al superar los límites se responde 429. Los bloqueos quedan en `/var/log/nginx/error.log`.
Un DDoS de gran volumen lo tiene que frenar Cloudflare, no nginx.

## Usuarios

La contraseña se pide por teclado y debe tener al menos 12 caracteres.

```bash
# crear
.venv/bin/python -m identidad.cli crear-usuario --email CORREO --nombre "Nombre" --rol ROL
# ver los que hay
.venv/bin/python -m identidad.cli listar
# cambiar la contraseña
.venv/bin/python -m identidad.cli cambiar-clave --email CORREO
```

| Rol | Puede |
|---|---|
| `solicitante` | Ver y crear campañas; ver el estado del envío número por número |
| `operador` | Solo la pantalla **Enviar mensajes**: carga contactos, mensaje y adjuntos, lanza el envío y ve el porcentaje. No ve números ni resultados, no vincula WhatsApp y no elige pausas ni límites |
| `aprobador` | Lo de los dos anteriores, más el envío manual completo, vincular WhatsApp, aprobar campañas y ver reportes |
| `admin` | Todo, incluida la configuración y los usuarios |

## Envío desde otro equipo (rol `operador`)

La app corre en la Raspberry, y **WhatsApp Web solo se abre en la Raspberry**: el servidor maneja las ventanas
de Chromium con Selenium en el escritorio de ese equipo. Quien entra desde otro computador o el teléfono no abre
ninguna pestaña de WhatsApp; solo ve la pantalla de la app.

1. **En la Raspberry, una vez:** entra con un `aprobador` o `admin`, ve a Envío manual → Cuentas → «Abrir / vincular»
   y escanea el QR. La ventana se abre en la pantalla de la Raspberry y la sesión queda guardada.
   La app tiene que correr dentro de la sesión de escritorio (`./servicio.sh` desde una terminal del escritorio,
   o `./servicio.sh instalar`, que guarda el `DISPLAY` de esa sesión).
2. **Crea el usuario del operador:** `./servicio.sh operador`. Pregunta el correo, el nombre y la contraseña
   (dos veces, sin mostrarla) y lo crea con el rol `operador`. Si el correo ya existe con otro rol, no cambia nada.
   `./servicio.sh usuarios` lista quién hay y `./servicio.sh clave CORREO` cambia una contraseña.
3. **El operador entra** con su correo y contraseña. Solo ve **Enviar mensajes** (`/enviar`): sube el archivo de contactos,
   escribe el mensaje, agrega imágenes o PDF si hace falta y pulsa **Iniciar envío**. Ve una barra con el porcentaje,
   cuántos salieron y cuántos fallaron. Puede detener su envío y reanudar uno pendiente.

Lo que hace el servidor por el operador:

- **Pausas y límites:** se ignoran los que mande su navegador. Se usan los de `envio_operador` en `datos/config.json`
  (por defecto 8 a 20 s entre mensajes, pausa larga cada 10, 30 por hora y 200 por día por cuenta), sin modo rápido
  ni programación, y con pausa automática si fallan más del 10 % de los primeros 20.
- **Cuentas:** envía con todas las cuentas que tienen número vinculado (o con la cuenta 1 si ninguna lo tiene).
- **Avance:** su pantalla lee `/api/progreso`, que da porcentaje y totales sin números ni nombres.
  El detalle número por número (`/api/estado`) exige el permiso `envio.detalle`, que el operador no tiene.
- **Campañas:** si la Raspberry está enviando una campaña aprobada, el operador solo ve que el equipo está ocupado
  y no puede detenerla.
- Si la cuenta de WhatsApp perdió la sesión, su pantalla le pide que avise a un aprobador para vincularla en la Raspberry.

Para que el operador llegue a la app desde otro equipo, usa el túnel de Cloudflare de más abajo (o el túnel SSH).
nginx y el firewall solo aceptan conexiones del propio equipo.

## Primer envío

1. Entra con un usuario `aprobador` o `admin`.
2. En Envío manual → Cuentas → «Abrir / vincular», escanea el QR con el teléfono.
3. Envía una prueba a tu propio número antes de cargar la lista completa.

Las funciones de IA necesitan una clave de Groq: en Configuración (como `admin`) o en la variable `GROQ_API_KEY` al arrancar.

## Cambios realizados (21 y 22 de diciembre de 2026)

No se modificó el código de la aplicación.

**Archivos nuevos en el repositorio**

| Archivo | Para qué |
|---|---|
| `servicio.sh` | Instalar, arrancar, parar, reiniciar y dejar la app como servicio del sistema. Usa `waitress` en lugar del servidor de desarrollo de Flask |
| `nginx/ethos-send.conf` | Límites contra fuerza bruta y abuso |
| `nginx/instalar.sh` | Instala nginx y aplica esa configuración |
| `README.md` | Esta guía |

**Cambio de puertos**

| Puerto (solo `127.0.0.1`) | Antes | Ahora |
|---|---|---|
| 5055 | app | nginx |
| 5056 | libre | app |

El túnel de Cloudflare ya apuntaba al 5055. Al poner ahí nginx, todo su tráfico queda protegido sin tocar el panel.

Para volver atrás (sin protección):

```bash
sudo systemctl disable --now nginx
sudo systemctl disable --now ethos-send
ETHOS_PORT=5055 ./servicio.sh
```

**Comprobado**
- La app levanta nginx al arrancar y se recupera de una caída.
- Pruebas del backend y del front sobre el commit `157f2c6`, todas correctas.
- `servicio.sh` en una copia limpia del repositorio, y los límites de nginx con ataques simulados.

## Cambios del 30 de diciembre de 2026 (rama `feature/operador-envio-progreso`)

| Archivo | Cambio |
|---|---|
| `identidad/permisos.py` | Nuevo permiso `envio.detalle` (solicitante, aprobador, admin). El operador sigue con `envio.ver` y `envio.enviar` |
| `app.py` | `/api/progreso` (porcentaje y totales); `/api/estado` exige `envio.detalle`; pausas, límites y cuentas del operador las pone el servidor, también al reanudar y reintentar; el operador no puede detener una campaña |
| `config.py` | Perfil `envio_operador` con las pausas y límites del operador |
| `static/enviar.html` | Pantalla del operador: contactos, mensaje, adjuntos, prueba, iniciar, detener y barra de avance |
| `agent-ui` | Ruta `/enviar` y su entrada en el menú y en Inicio; `/envio` exige `envio.detalle` |
| `servicio.sh`, `identidad/cli.py` | `./servicio.sh operador` crea un usuario operador; `usuarios` y `clave CORREO` |
| `tests/` | Pruebas del operador (backend), del atajo de terminal y de los atajos de Inicio (front) |

## Qué no se sube a git

Contraseñas, tokens (túnel, IA, correo), claves JWT, bases de datos, sesiones de WhatsApp, listas de contactos y notas
del servidor. Van en `.env` o en `datos/`, que `.gitignore` ya excluye. Tampoco los pongas en este README.
