"""Modelo de error con código estable, pensado para cruzar la frontera HTTP.

Regla de fuga: un recurso que existe pero que el solicitante no puede ver
devuelve 404, no 403. El 403 se reserva para cuando el recurso es visible pero
la acción no está permitida.
"""

from __future__ import annotations

from typing import Any


class ErrorPlataforma(Exception):
    codigo = "error_interno"
    estado = 500

    def __init__(self, mensaje: str, detalle: dict[str, Any] | None = None) -> None:
        super().__init__(mensaje)
        self.mensaje = mensaje
        self.detalle = detalle or {}

    def como_respuesta(self) -> dict[str, Any]:
        return {"error": {"codigo": self.codigo, "mensaje": self.mensaje, "detalle": self.detalle}}


class CredencialesInvalidas(ErrorPlataforma):
    codigo = "credenciales_invalidas"
    estado = 401


class TestigoInvalido(ErrorPlataforma):
    codigo = "testigo_invalido"
    estado = 401


class CuentaBloqueada(ErrorPlataforma):
    codigo = "cuenta_bloqueada"
    estado = 423


class PermisoInsuficiente(ErrorPlataforma):
    codigo = "permiso_insuficiente"
    estado = 403


class NoEncontrado(ErrorPlataforma):
    codigo = "no_encontrado"
    estado = 404


class SolicitudInvalida(ErrorPlataforma):
    codigo = "solicitud_invalida"
    estado = 400
