"""Ajustes de identidad: base de control, JWT, contraseñas y bloqueo.

Todo se puede cambiar por variable de entorno `NEXUS_*` sin tocar código. Los
valores por defecto son los del módulo original (access 15 min, refresco 30
días, argon2id t=3 / 64 MiB / p=4, mínimo 12 caracteres, 5 intentos y 15 min).
"""

from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass, replace
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$")


def _entero(nombre: str, defecto: int) -> int:
    try:
        return int(os.environ.get(nombre, defecto))
    except ValueError:
        return defecto


@dataclass(frozen=True)
class Ajustes:
    ruta_control: Path
    ruta_claves: Path
    empresa_defecto: str = "ethk"
    empresa_defecto_nombre: str = "Ethonik"
    ruta_db_defecto: Path = BASE / "datos" / "campanas.db"

    # Emisión y verificación de testigos. `iss` y `aud` son configuración, no
    # constantes: pasar a un proveedor gestionado es cambiarlos y apuntar a otro
    # JWKS, sin tocar a quien verifica.
    jwt_issuer: str = "nexus-whatsapp"
    jwt_audience: str = "nexus-api"
    jwt_private_key_pem: str | None = None
    jwt_public_key_pem: str | None = None
    access_token_ttl_minutos: int = 15
    refresh_token_ttl_dias: int = 30

    # Contraseñas: argon2id, mínimo de longitud y ninguna regla de composición.
    argon2_time_cost: int = 3
    argon2_memory_cost: int = 65_536
    argon2_parallelism: int = 4
    password_min_longitud: int = 12
    max_intentos_fallidos: int = 5
    bloqueo_minutos: int = 15

    def con(self, **cambios) -> Ajustes:
        return replace(self, **cambios)


def desde_entorno() -> Ajustes:
    datos = BASE / "datos"
    return Ajustes(
        ruta_control=Path(os.environ.get("NEXUS_CONTROL_DB", datos / "control.db")),
        ruta_claves=Path(os.environ.get("NEXUS_JWT_DIR", datos / "jwt")),
        empresa_defecto=os.environ.get("NEXUS_EMPRESA", "ethk").strip().lower() or "ethk",
        empresa_defecto_nombre=os.environ.get("NEXUS_EMPRESA_NOMBRE", "Ethonik"),
        ruta_db_defecto=Path(os.environ.get("NEXUS_EMPRESA_DB", datos / "campanas.db")),
        jwt_issuer=os.environ.get("NEXUS_JWT_ISSUER", "nexus-whatsapp"),
        jwt_audience=os.environ.get("NEXUS_JWT_AUDIENCE", "nexus-api"),
        jwt_private_key_pem=os.environ.get("NEXUS_JWT_PRIVATE_KEY_PEM") or None,
        jwt_public_key_pem=os.environ.get("NEXUS_JWT_PUBLIC_KEY_PEM") or None,
        access_token_ttl_minutos=_entero("NEXUS_ACCESS_TTL_MIN", 15),
        refresh_token_ttl_dias=_entero("NEXUS_REFRESH_TTL_DIAS", 30),
        argon2_time_cost=_entero("NEXUS_ARGON2_T", 3),
        argon2_memory_cost=_entero("NEXUS_ARGON2_M", 65_536),
        argon2_parallelism=_entero("NEXUS_ARGON2_P", 4),
        password_min_longitud=_entero("NEXUS_PASSWORD_MIN", 12),
        max_intentos_fallidos=_entero("NEXUS_MAX_INTENTOS", 5),
        bloqueo_minutos=_entero("NEXUS_BLOQUEO_MIN", 15),
    )


_actual: Ajustes | None = None
_lock = threading.Lock()


def ajustes() -> Ajustes:
    global _actual
    with _lock:
        if _actual is None:
            _actual = desde_entorno()
        return _actual


def fijar(nuevos: Ajustes | None) -> None:
    """Sustituye los ajustes (tests, o un arranque que no usa el entorno)."""
    global _actual
    with _lock:
        _actual = nuevos


# --- Claves de firma -------------------------------------------------------

_lock_claves = threading.Lock()


def claves(a: Ajustes) -> tuple[str, str]:
    """(privada, pública) en PEM. Si no hay ninguna configurada, se genera un
    par RSA 2048 en `ruta_claves` la primera vez. La privada queda con permisos
    600: quien la lea puede emitir testigos de cualquier usuario."""
    if a.jwt_private_key_pem and a.jwt_public_key_pem:
        return a.jwt_private_key_pem, a.jwt_public_key_pem

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    privada, publica = a.ruta_claves / "jwt-private.pem", a.ruta_claves / "jwt-public.pem"
    with _lock_claves:
        if not privada.exists():
            a.ruta_claves.mkdir(parents=True, exist_ok=True)
            clave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            pem = clave.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
            descriptor = os.open(privada, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "wb") as f:
                f.write(pem)
        if not publica.exists():
            clave = serialization.load_pem_private_key(privada.read_bytes(), password=None)
            publica.write_bytes(
                clave.public_key().public_bytes(
                    serialization.Encoding.PEM,
                    serialization.PublicFormat.SubjectPublicKeyInfo,
                )
            )
    return privada.read_text(encoding="utf-8"), publica.read_text(encoding="utf-8")
