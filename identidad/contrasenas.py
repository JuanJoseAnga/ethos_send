"""Cifrado y verificación de contraseñas.

argon2id con t=3, 64 MiB, p=4. No usar bcrypt ni PBKDF2: argon2id resiste el
ataque con GPU, que es el que se usa contra una base de contraseñas filtrada.

Longitud mínima 12 y **ninguna regla de composición**. Exigir mayúscula, número
y símbolo produce `Password1!` en toda la organización; exigir longitud produce
frases que la gente recuerda y que son más difíciles de romper.
"""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from identidad.config import Ajustes
from identidad.errores import SolicitudInvalida


def _hasher(a: Ajustes) -> PasswordHasher:
    return PasswordHasher(
        time_cost=a.argon2_time_cost,
        memory_cost=a.argon2_memory_cost,
        parallelism=a.argon2_parallelism,
    )


def cifrar(contrasena: str, a: Ajustes) -> str:
    validar_politica(contrasena, a)
    return _hasher(a).hash(contrasena)


def verificar(contrasena: str, hash_guardado: str, a: Ajustes) -> bool:
    try:
        return _hasher(a).verify(hash_guardado, contrasena)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def necesita_recifrado(hash_guardado: str, a: Ajustes) -> bool:
    """Si el hash se creó con parámetros más débiles que los actuales: se
    actualiza en el siguiente inicio de sesión correcto, sin pedir nada."""
    try:
        return _hasher(a).check_needs_rehash(hash_guardado)
    except InvalidHashError:
        return True


def validar_politica(contrasena: str, a: Ajustes) -> None:
    if len(contrasena) < a.password_min_longitud:
        raise SolicitudInvalida(
            f"La contraseña debe tener al menos {a.password_min_longitud} caracteres."
        )
