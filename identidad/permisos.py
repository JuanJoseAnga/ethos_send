"""Mapa de roles a permisos: la ÚNICA fuente de verdad sobre qué puede hacer cada rol.

**Prohibido comparar roles por igualdad fuera de este archivo.** Escribir
`if rol == "admin"` en una ruta significa que el día que se añada otro rol hay
que tocar decenas de archivos en vez de uno. Preguntar siempre por el permiso:
`quien.puede("campanas.aprobar")`.

Los roles son los que ya usaba el flujo de campañas (admin, aprobador,
solicitante); lo nuevo es que ahora se resuelven aquí.
"""

from __future__ import annotations

from typing import Final

ADMIN: Final = "admin"
APROBADOR: Final = "aprobador"
SOLICITANTE: Final = "solicitante"
OPERADOR: Final = "operador"   # operador de envio: solo el envio manual

ROLES_EMPRESA: Final[tuple[str, ...]] = (ADMIN, APROBADOR, SOLICITANTE, OPERADOR)

NIVELES: Final[dict[str, int]] = {"publico": 0, "interno": 1, "confidencial": 2, "restringido": 3}

_SOLICITANTE: Final[frozenset[str]] = frozenset(
    {
        "campanas.ver",
        "campanas.crear",
        "envio.ver",
        "envio.detalle",   # ver el envio numero por numero (resultados, cuentas, reporte del envio en curso)
    }
)

# Carga mensaje, adjuntos y contactos en el envio manual y lo lanza (prueba, iniciar, detener, reanudar).
# Solo ve el avance (porcentaje y totales), nunca el resultado numero por numero.
# No gestiona cuentas de WhatsApp, exclusiones, plantillas ni configuracion; no ve campanas ni reportes.
# Las pausas y limites los fija el servidor (ver PERFIL_OPERADOR en app.py), no el navegador del operador.
_OPERADOR: Final[frozenset[str]] = frozenset({"envio.ver", "envio.enviar"})

_APROBADOR: Final[frozenset[str]] = _SOLICITANTE | _OPERADOR | {
    "campanas.aprobar",       # aprobar, rechazar, programar, pausar, analizar, cerrar...
    "aprendizajes.resolver",
    "envio.operar",           # envío manual, cuentas de WhatsApp, plantillas, exclusiones
    "config.ver",
    "reportes.ver",
}

_ADMIN: Final[frozenset[str]] = _APROBADOR | {
    "config.editar",
    "usuarios.gestionar",
}

PERMISOS_POR_ROL: Final[dict[str, frozenset[str]]] = {
    SOLICITANTE: _SOLICITANTE,
    APROBADOR: _APROBADOR,
    OPERADOR: _OPERADOR,
    ADMIN: _ADMIN,
}

TODOS_LOS_PERMISOS: Final[frozenset[str]] = _ADMIN


def permisos_de(rol: str) -> frozenset[str]:
    """Un rol desconocido no tiene ningún permiso (falla cerrado)."""
    return PERMISOS_POR_ROL.get(rol, frozenset())


def niveles_visibles(habilitacion: str) -> list[str]:
    techo = NIVELES.get(habilitacion)
    if techo is None:
        return []
    return [nombre for nombre, valor in NIVELES.items() if valor <= techo]
