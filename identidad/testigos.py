"""Emisión y verificación de testigos JWT.

Firmado con RS256: la clave privada solo la conoce el emisor y la pública se
publica en `/.well-known/jwks.json`. Con HS256 (clave compartida) cualquiera que
pueda verificar también podría firmar.

**El testigo lleva el rol, no la lista de permisos.** Queda pequeño y un cambio
en `permisos.py` surte efecto sin reemitir nada: los permisos llegan aparte por
`/api/v1/auth/yo`.

Los testigos de refresco son secretos opacos, no JWT: tienen que poder
revocarse, y un JWT no se revoca sin consultar una lista. En la base solo se
guarda su SHA-256, igual que con una contraseña.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from cryptography.hazmat.primitives.serialization import load_pem_public_key

from identidad.config import Ajustes, claves
from identidad.errores import TestigoInvalido
from identidad.solicitante import Solicitante

ALGORITMO = "RS256"


@dataclass(frozen=True)
class ParTestigos:
    access_token: str
    refresh_token: str
    familia_id: str
    expira_en: int


def _kid(a: Ajustes) -> str:
    return hashlib.sha256(claves(a)[1].encode("utf-8")).hexdigest()[:16]


def emitir_acceso(solicitante: Solicitante, a: Ajustes) -> tuple[str, int]:
    ahora = datetime.now(UTC)
    ttl = timedelta(minutes=a.access_token_ttl_minutos)
    cuerpo: dict[str, Any] = {
        "iss": a.jwt_issuer,
        "aud": a.jwt_audience,
        "sub": solicitante.usuario_id,
        "iat": ahora,
        "exp": ahora + ttl,
        "tenant_id": solicitante.empresa_id,
        "tenant_slug": solicitante.empresa_slug,
        "rol": solicitante.rol,
        "habilitacion": solicitante.habilitacion,
        "areas": list(solicitante.areas),
    }
    testigo = jwt.encode(cuerpo, claves(a)[0], algorithm=ALGORITMO, headers={"kid": _kid(a)})
    return testigo, int(ttl.total_seconds())


def verificar(testigo: str, a: Ajustes) -> Solicitante:
    """Firma, vigencia, emisor y destinatario. Sin red ni base de datos: la
    clave pública está en memoria, así que quien ya tiene sesión no depende de
    nada más."""
    try:
        datos = jwt.decode(
            testigo,
            claves(a)[1],
            algorithms=[ALGORITMO],
            audience=a.jwt_audience,
            issuer=a.jwt_issuer,
            options={"require": ["exp", "iat", "sub", "aud", "iss"]},
        )
    except jwt.PyJWTError as error:
        raise TestigoInvalido("Testigo inválido o expirado") from error

    faltantes = {"tenant_id", "tenant_slug", "rol", "habilitacion"} - set(datos)
    if faltantes:
        raise TestigoInvalido(f"Al testigo le faltan campos: {sorted(faltantes)}")

    return Solicitante(
        usuario_id=datos["sub"],
        empresa_id=datos["tenant_id"],
        empresa_slug=datos["tenant_slug"],
        rol=datos["rol"],
        habilitacion=datos["habilitacion"],
        areas=tuple(datos.get("areas", ())),
    )


# --- Testigos de refresco --------------------------------------------------


def huella(secreto: str) -> str:
    return hashlib.sha256(secreto.encode("utf-8")).hexdigest()


def nuevo_refresco() -> tuple[str, str]:
    """(secreto en claro, hash para guardar)."""
    secreto = secrets.token_urlsafe(48)
    return secreto, huella(secreto)


def nueva_familia() -> str:
    return str(uuid.uuid4())


def caducidad_refresco(a: Ajustes) -> datetime:
    return datetime.now(UTC) + timedelta(days=a.refresh_token_ttl_dias)


# --- JWKS ------------------------------------------------------------------


def _b64(numero: int) -> str:
    largo = (numero.bit_length() + 7) // 8
    return base64.urlsafe_b64encode(numero.to_bytes(largo, "big")).rstrip(b"=").decode("ascii")


def jwks(a: Ajustes) -> dict[str, Any]:
    """Clave pública en formato JWKS, publicada desde el día uno: pasar a un
    proveedor gestionado es cambiar `jwt_issuer` y apuntar a otro JWKS."""
    numeros = load_pem_public_key(claves(a)[1].encode("utf-8")).public_numbers()
    return {
        "keys": [
            {
                "kty": "RSA",
                "use": "sig",
                "alg": ALGORITMO,
                "kid": _kid(a),
                "n": _b64(numeros.n),
                "e": _b64(numeros.e),
            }
        ]
    }
