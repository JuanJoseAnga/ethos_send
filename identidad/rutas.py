"""Rutas de autenticación.

  POST /api/v1/auth/login     email + password + empresa -> access_token + refresh_token
  POST /api/v1/auth/refresh   canjea el refresco por un par nuevo (rotación)
  POST /api/v1/auth/logout    revoca toda la familia de testigos
  GET  /api/v1/auth/yo        perfil, rol y permisos resueltos
  GET  /api/v1/publico/marca  nombre y colores de la empresa, SIN sesión (para el login)
  GET  /.well-known/jwks.json clave pública de verificación

La empresa se resuelve por subdominio y solo si no hay (localhost, IP) se acepta
el campo `empresa` del formulario: si el cliente pudiera indicarla siempre,
podría probar la misma contraseña contra todas las empresas.
"""

from __future__ import annotations

from typing import Any

from flask import Blueprint, Response, jsonify, request

from identidad import servicio, testigos
from identidad.config import ajustes
from identidad.control import obtener
from identidad.errores import SolicitudInvalida
from identidad.seguridad import empresa_del_host, solicitante_actual

bp = Blueprint("identidad", __name__)


def _cuerpo() -> dict[str, Any]:
    datos = request.get_json(silent=True)
    if not isinstance(datos, dict):
        raise SolicitudInvalida("El cuerpo de la petición debe ser un objeto JSON.")
    return datos


def _texto(datos: dict[str, Any], campo: str, obligatorio: bool = True) -> str | None:
    valor = datos.get(campo)
    if valor is None or valor == "":
        if obligatorio:
            raise SolicitudInvalida(f"Falta el campo «{campo}».")
        return None
    if not isinstance(valor, str):
        raise SolicitudInvalida(f"El campo «{campo}» debe ser texto.")
    return valor


def _empresa(indicada: str | None) -> str:
    slug = empresa_del_host(request.host) or (indicada or "").strip().lower()
    if not slug:
        raise SolicitudInvalida(
            "No se pudo determinar la empresa. Entra por el subdominio de tu "
            "organización o indica su identificador."
        )
    return slug


@bp.post("/api/v1/auth/login")
def login() -> Response:
    datos = _cuerpo()
    sesion = servicio.iniciar_sesion(
        _texto(datos, "email") or "",
        _texto(datos, "password") or "",
        _empresa(_texto(datos, "empresa", obligatorio=False)),
    )
    return jsonify(sesion.como_respuesta())


@bp.post("/api/v1/auth/refresh")
def refresh() -> Response:
    datos = _cuerpo()
    sesion = servicio.refrescar(
        _texto(datos, "refresh_token") or "", _texto(datos, "empresa_id", obligatorio=False)
    )
    return jsonify(sesion.como_respuesta())


@bp.post("/api/v1/auth/logout")
def logout() -> Response:
    servicio.cerrar_sesion(_texto(_cuerpo(), "refresh_token") or "")
    return Response(status=204)


@bp.get("/api/v1/auth/yo")
def yo() -> Response:
    """Los permisos se resuelven aquí y no viajan en el testigo: queda pequeño y
    un cambio en `permisos.py` surte efecto sin reemitir nada."""
    quien = solicitante_actual()
    persona = servicio.datos_de_usuario(quien.usuario_id)
    ficha = obtener().ficha(quien.empresa_id)
    return jsonify(
        {
            "usuario_id": quien.usuario_id,
            "nombre": persona["nombre"],
            "email": persona["email"],
            "empresa": {"id": quien.empresa_id, "slug": quien.empresa_slug, "nombre": ficha.nombre},
            "rol": quien.rol,
            "habilitacion": quien.habilitacion,
            "areas": list(quien.areas),
            "permisos": sorted(quien.permisos),
        }
    )


@bp.get("/api/v1/publico/marca")
def marca() -> Response:
    """Lo único del sistema (junto con el login) que responde sin sesión."""
    slug = empresa_del_host(request.host) or (request.args.get("empresa") or "").strip().lower()
    if not slug:
        raise SolicitudInvalida("Indica la organización por subdominio o parámetro.")
    return jsonify(servicio.marca_publica(slug))


@bp.get("/api/health/live")
def salud() -> Response:
    return jsonify({"estado": "ok"})


@bp.get("/.well-known/jwks.json")
def jwks() -> Response:
    """Publicado desde el día uno para que migrar a un proveedor gestionado sea
    cambiar configuración, no tocar a los consumidores."""
    return jsonify(testigos.jwks(ajustes()))
