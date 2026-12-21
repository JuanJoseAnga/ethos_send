# Ethos Send: front + login (JWT) del envío masivo de WhatsApp

> Producto antes llamado «Nexus» (nombre del proyecto de origen). Los identificadores internos conservan `nexus` (p. ej. `NEXUS_*`, `nexus:token`).

Réplica del front (`agent-ui/`, Angular 22) y del método de login (`identidad/`, Flask + SQLite) del repo
`Gestor_Conocimiento_Ethk` (rama `feature/avancelevantamiento`).

## Primer arranque

```bash
# 1. dependencias de Python (entorno conda "whatsapp")
pip install -r requirements.txt

# 2. crear la primera persona (pide la contraseña sin eco; mínimo 12 caracteres)
python -m identidad.cli crear-usuario --empresa ethk --email admin@local.com --nombre "Admin" --rol admin
#   (o --generar para que cree una contraseña y la muestre una sola vez)

# 3. arrancar
python app.py            # http://localhost:5055
```

`python app.py` sirve el front ya compilado (`agent-ui/dist`). Para cambiar el front necesitas **Node 22+**:

```bash
cd agent-ui && npm ci
npm run build            # recompila lo que sirve Flask
npm start                # desarrollo con recarga: http://localhost:4200 (proxy a Flask en :5055)
npm run test:ci          # pruebas del front
```

Pruebas del backend: `pip install -r requirements-dev.txt && pytest`.

## Qué hay

| Pieza | Dónde |
|---|---|
| Login, refresco con rotación, bloqueo, `/yo`, marca pública, JWKS | `identidad/` → rutas `/api/v1/auth/*`, `/api/v1/publico/marca`, `/.well-known/jwks.json` |
| Roles → permisos (única fuente de verdad) | `identidad/permisos.py` |
| Puerta global: todo `/api/*` exige `Authorization: Bearer` salvo login, refresh, logout, marca y salud | `identidad/seguridad.py` |
| Administración por terminal (empresas, usuarios, claves, desbloqueo) | `python -m identidad.cli --help` |
| Front: login, carcasa, tema, marca por empresa, interceptor, guards | `agent-ui/src/app/` |
| Pantallas anteriores (campañas, envío manual) dentro de la carcasa | `static/*.html` + `static/puente-auth.js` (iframe del mismo origen) |

- Access token (15 min): solo en memoria. Refresh (30 días, opaco, rotado): `localStorage` clave `ethk.refresco`.
- Claves RS256 y base de control se generan solas en `datos/jwt/` y `datos/control.db` (permisos 600). **No las subas a git ni las compartas.**
- Variables opcionales `NEXUS_*` (ver `identidad/config.py`): TTL, argon2, empresa por defecto, claves por PEM.

## Roles (identidad/permisos.py)

| Rol | Puede |
|---|---|
| solicitante | ver y crear campañas; ver el estado del envío |
| aprobador | + aprobar/programar/pausar/cerrar, envío manual y cuentas, configuración (lectura), estandarización, reportes |
| admin | + editar configuración y gestionar usuarios |

## Diferencias respecto al original

- Base de control en **SQLite**, no Postgres. La empresa `ethk` apunta a `datos/campanas.db`.
- Roles propios de este proyecto (admin / aprobador / solicitante), no los de gestión documental.
- Sin consola de plataforma ni suplantación: empresas y usuarios se administran con `identidad.cli`.
- El texto del login habla de campañas de WhatsApp (en `features/auth/login-page.component.ts`).
- El hash señuelo anti-enumeración se genera con los mismos parámetros que los reales (el del original estaba mal formado y no consumía tiempo).
- Un refresco canjeado a la vez desde dos sitios se trata como reúso (comparación atómica en SQLite).

## Límites conocidos

- **Aislamiento de datos por empresa**: el login, el token y las membresías ya son multiempresa, pero las campañas, colas y
  cuentas siguen en el único `datos/campanas.db` / `datos/*.json`. Una segunda empresa vería los mismos datos de trabajo
  hasta que `db.py` y `app.py` se hagan sensibles a `empresa_id` del token.
- Los usuarios antiguos de la tabla `usuarios` de `campanas.db` (`juaangam`) **no se migran** (sin correo, y su hash era PBKDF2):
  hay que recrearlos con `identidad.cli` o desde la pantalla Usuarios.
- Un cambio de rol o una suspensión cierran sus refrescos, pero el access token vigente sigue valiendo hasta 15 min.
- 5 intentos fallidos bloquean la cuenta 15 min y el error `423` revela que el correo existe (anotado como mejorable en el original).
- `datos/secret.key` ya no se usa (era la clave de la sesión por cookie); puedes borrarlo.
- Descargas de reportes: ahora van por `fetch` con token (`nexusDescargar`), no por enlace directo.

Copia de los archivos modificados antes de empezar: `_respaldo_antes_de_nexus/`.


## Campañas: entrada y revisión en dos etapas

**Entrada (dos opciones)**
1. **Correo completo (.eml)** en «Nueva campaña»: se leen asunto, remitente, cuerpo, lista de contactos (CSV/Excel), imágenes y PDF. Las imágenes diminutas de las firmas se ignoran.
2. **Manual**: pegar el texto y adjuntar los archivos. (Además, el buzón automático por IMAP sigue disponible en Configuración → correo.)

**Flujo**

```
Recepción → Revisión (IA) → Creación (IA) → Validación → REVISIÓN DEL ÁREA → APROBACIÓN → Envío → Revisión → Cierre
```

| Etapa | Quién | Puede |
|---|---|---|
| Revisión del área (`REVISION_AREA`) | solicitante, aprobador o admin | editar mensaje/lista/adjuntos/límites, pedir cambios a la IA, enviar prueba, anotar, **confirmar y enviar a aprobación** |
| Aprobación (`POR_APROBAR`) | aprobador o admin | **aprobar**, **devolver al área con anotaciones** (obligatorias), pedir cambios a la IA, editar, cancelar |

Reglas:
- Nada llega al equipo aprobador sin que el área la confirme; no se puede aprobar ni programar desde `REVISION_AREA`.
- En aprobación, el área ya no toca el contenido (responde 403): solo anota. Si hay que cambiar algo, el aprobador la devuelve.
- Lo que la IA rehace (por cambios pedidos, incluso por el aprobador) vuelve siempre a revisión del área.
- Devolver una campaña ya aprobada anula la aprobación. La aprobación sigue valiendo solo para la versión exacta.
- Anotaciones, devoluciones y confirmaciones quedan en la tarjeta «Anotaciones» y en el historial, con autor y hora.
- Las campañas que ya estaban en `POR_APROBAR` siguen ahí (etapa del aprobador).


## Contenedor (Docker)

Una sola imagen con el front compilado, la API y el motor de envío (Chromium + WhatsApp Web en una pantalla virtual).

```bash
cp .env.example .env          # cambia VNC_PASSWORD y ADMIN_PASSWORD (mínimo 12 caracteres)
docker compose up -d --build
```

| Qué | Dónde |
|---|---|
| Aplicación | http://localhost:5055 |
| Pantalla de WhatsApp Web (escanear el QR) | http://localhost:6080/vnc.html, contraseña `VNC_PASSWORD` |
| Datos persistentes | volumen `ethos-data` → `/data` (base de control, claves JWT, campañas, colas, adjuntos, reportes, sesiones de WhatsApp) |

- **Vincular una cuenta:** en Envío manual → Cuentas → «Abrir / vincular». La ventana se abre dentro del contenedor; ábrela en noVNC y escanea el QR con el teléfono. La sesión queda en el volumen y sobrevive a reinicios y redespliegues.
- **noVNC solo escucha en 127.0.0.1.** En un servidor, entra con un túnel: `ssh -L 6080:localhost:6080 usuario@servidor` y abre `http://localhost:6080/vnc.html`. No lo publiques a internet.
- **En la nube pon HTTPS delante** (Caddy, Nginx, el balanceador del proveedor) apuntando al puerto 5055.
- **Un solo contenedor por instalación:** el envío, la cola y los hilos de fondo viven en memoria (waitress con un proceso). No escales a varias réplicas.
- **Respaldo:** `docker run --rm -v ethos-data:/data -v "$PWD":/r debian tar czf /r/respaldo.tgz /data`.
- **Recursos:** unos 300-500 MB de RAM por cuenta de WhatsApp abierta, más `shm_size: 2gb`.
- El aviso de Chromium sobre `--no-sandbox` es esperado dentro del contenedor.
- `agent-ui/Dockerfile` (Nginx solo para el front) se conserva del proyecto de origen, pero no hace falta: la imagen raíz ya sirve todo.
