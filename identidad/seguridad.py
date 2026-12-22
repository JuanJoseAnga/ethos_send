"""Guardas de seguridad de Flask: puerta global de `/api` y `exigir(permiso)`.

Una cabecera la escribe el navegador; un testigo firmado no. Por eso el
`Solicitante` (usuario, empresa, rol) sale SOLO del testigo verificado, nunca de
cabeceras ni del cuerpo.

La verificación no hace ninguna llamada de red ni consulta la base: la clave
pública está en memoria.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import wraps
from typing import Any

from flask import Flask, Response, g, jsonify, request

from identidad import testigos
from identidad.config import ajustes
from identidad.errores import ErrorPlataforma, PermisoInsuficiente, TestigoInvalido
from identidad.solicitante import Solicitante

# Rutas de /api que responden sin sesión: son las de ANTES de tenerla.
PUBLICAS = (
    "/api/v1/auth/login",
    "/api/v1/auth/refresh",
    "/api/v1/auth/logout",
    "/api/v1/publico/",
    "/api/health/",
)

# Dominios de túneles de desarrollo cuyo subdominio es aleatorio y nunca es un
# slug de empresa real.
_DOMINIOS_SIN_EMPRESA = ("trycloudflare.com", "ngrok-free.app", "ngrok.app", "loca.lt")


def empresa_del_host(host: str | None) -> str | None:
    """Slug deducido del subdominio (`acme.ethk.ec` -> `acme`).

    Solo vale para pantallas PREVIAS al login. Para cualquier petición
    autenticada la fuente de verdad es el `tenant_id` del testigo firmado, nunca
    el Host, que el cliente controla.
    """
    host = (host or "").split(":")[0].lower()
    if not host or host.endswith(_DOMINIOS_SIN_EMPRESA):
        return None
    partes = host.split(".")
    # Una IPv4 tiene cuatro partes separadas por punto: sin esta comprobación la
    # IP de un servidor se leería como el subdominio "3".
    if all(parte.isdigit() for parte in partes):
        return None
    if len(partes) < 3 or partes[0] in {"www", "api", "app", "rag", "ethosend", "localhost"}:
        return None
    return partes[0]


def _token() -> str | None:
    cabecera = request.headers.get("Authorization", "")
    esquema, _, valor = cabecera.partition(" ")
    if esquema.lower() == "bearer" and valor.strip():
        return valor.strip()
    return None


def solicitante_actual() -> Solicitante:
    """Verifica el testigo de la petición (una vez por petición) y devuelve quién es."""
    if getattr(g, "solicitante", None) is not None:
        return g.solicitante
    token = _token()
    if token is None:
        raise TestigoInvalido("Falta la cabecera Authorization: Bearer", {"codigo": "testigo_ausente"})
    g.solicitante = testigos.verificar(token, ajustes())
    return g.solicitante


def exigir(*permisos: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Guarda de ruta: `@exigir("campanas.aprobar")`. Sin argumentos exige solo sesión.

    El permiso se comprueba SIEMPRE aquí, aunque el front ya haya ocultado el
    control: ocultar un botón es comodidad, no seguridad, porque cualquiera puede
    llamar a la API con curl sin pasar por el navegador.
    """

    def decorador(vista: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(vista)
        def interno(*args: Any, **kwargs: Any) -> Any:
            quien = solicitante_actual()
            for permiso in permisos:
                if not quien.puede(permiso):
                    raise PermisoInsuficiente(
                        "No tienes permiso para esta acción.", {"permiso": permiso}
                    )
            return vista(*args, **kwargs)

        return interno

    return decorador


def _responder(error: ErrorPlataforma) -> Response:
    """Las rutas nuevas (/api/v1/*) usan el contrato `{error: {codigo, mensaje, detalle}}`.
    Las del flujo de campañas, que ya existían, leen `error` como texto."""
    if request.path.startswith("/api/v1/"):
        cuerpo: dict[str, Any] = error.como_respuesta()
    else:
        cuerpo = {"error": error.mensaje, "codigo": error.codigo}
    respuesta = jsonify(cuerpo)
    respuesta.status_code = error.estado
    if error.estado == 401:
        respuesta.headers["WWW-Authenticate"] = "Bearer"
    return respuesta


def instalar(app: Flask) -> None:
    """Registra la puerta global: todo `/api/*` exige testigo salvo `PUBLICAS`.

    Lo que no es `/api` (el front compilado, `/static`, el JWKS) es público por
    diseño: no contiene datos, solo el código de la interfaz.
    """

    @app.errorhandler(ErrorPlataforma)
    def _error_plataforma(error: ErrorPlataforma) -> Response:
        return _responder(error)

    @app.before_request
    def _puerta() -> Response | None:
        ruta = request.path
        if not ruta.startswith("/api/") or request.method == "OPTIONS":
            return None
        if any(ruta == p or ruta.startswith(p) for p in PUBLICAS):
            return None
        try:
            solicitante_actual()
        except ErrorPlataforma as error:
            return _responder(error)
        return None

    @app.after_request
    def _sin_cache(respuesta: Response) -> Response:
        # Respuestas con testigos, perfil o marca nunca deben quedar en cachés.
        if request.path.startswith(("/api/v1/auth/", "/api/v1/publico/")):
            respuesta.headers["Cache-Control"] = "no-store"
        return respuesta
