"""Base de control (SQLite): empresas, usuarios, membresías y testigos de refresco.

Los usuarios viven aquí y no en la base de cada empresa por una razón concreta:
el inicio de sesión tiene que resolver un correo ANTES de saber a qué empresa
pertenece. Los datos de trabajo —lo que importa aislar— salen de la ficha de la
empresa (`db_ruta`).

Una sola persona puede pertenecer a varias empresas con roles distintos: la
tabla `membresias` es la que dice quién es quién en cada una.
"""

from __future__ import annotations

import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from identidad.config import Ajustes, ajustes
from identidad.errores import NoEncontrado

ESQUEMA = """
CREATE TABLE IF NOT EXISTS empresas (
    id          TEXT PRIMARY KEY,
    slug        TEXT NOT NULL UNIQUE,
    nombre      TEXT NOT NULL,
    estado      TEXT NOT NULL DEFAULT 'activa'
                CHECK (estado IN ('aprovisionando','activa','suspendida','cerrada')),
    db_ruta     TEXT NOT NULL,
    creada_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS marca_empresa (
    empresa_id      TEXT PRIMARY KEY REFERENCES empresas(id) ON DELETE CASCADE,
    nombre_visible  TEXT,
    logo_url        TEXT,
    color_primario  TEXT NOT NULL DEFAULT '#12704a',
    color_acento    TEXT NOT NULL DEFAULT '#c29a3a'
);

CREATE TABLE IF NOT EXISTS usuarios (
    id                    TEXT PRIMARY KEY,
    email                 TEXT NOT NULL UNIQUE CHECK (email = lower(email)),
    password_hash         TEXT,
    nombre                TEXT NOT NULL,
    estado                TEXT NOT NULL DEFAULT 'activo'
                          CHECK (estado IN ('invitado','activo','bloqueado')),
    intentos_fallidos     INTEGER NOT NULL DEFAULT 0,
    bloqueado_hasta       TEXT,
    password_cambiada_at  TEXT,
    ultimo_login_at       TEXT,
    creado_at             TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS membresias (
    usuario_id    TEXT NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    empresa_id    TEXT NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    rol           TEXT NOT NULL,
    habilitacion  TEXT NOT NULL DEFAULT 'interno'
                  CHECK (habilitacion IN ('publico','interno','confidencial','restringido')),
    areas         TEXT NOT NULL DEFAULT '[]',
    estado        TEXT NOT NULL DEFAULT 'activo' CHECK (estado IN ('activo','suspendido')),
    creada_at     TEXT NOT NULL,
    PRIMARY KEY (usuario_id, empresa_id)
);

CREATE TABLE IF NOT EXISTS tokens_refresco (
    id          TEXT PRIMARY KEY,
    usuario_id  TEXT NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    empresa_id  TEXT NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    token_hash  TEXT NOT NULL UNIQUE,
    familia_id  TEXT NOT NULL,
    expira_at   TEXT NOT NULL,
    revocado_at TEXT,
    creado_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS tokens_refresco_usuario_idx ON tokens_refresco (usuario_id, expira_at);
CREATE INDEX IF NOT EXISTS tokens_refresco_familia_idx ON tokens_refresco (familia_id);
"""


def ahora() -> datetime:
    return datetime.now(UTC)


def a_texto(momento: datetime) -> str:
    return momento.astimezone(UTC).isoformat(timespec="seconds")


def de_texto(texto: str | None) -> datetime | None:
    return datetime.fromisoformat(texto) if texto else None


def nuevo_id() -> str:
    return str(uuid.uuid4())


@dataclass(frozen=True)
class Ficha:
    """Lo que el resto de la aplicación necesita saber de una empresa."""

    id: str
    slug: str
    nombre: str
    estado: str
    db_ruta: str


class Control:
    def __init__(self, ruta: Path) -> None:
        self.ruta = Path(ruta)
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self.ruta, timeout=15)
        try:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript(ESQUEMA)
        finally:
            con.close()
        try:
            self.ruta.chmod(0o600)
        except OSError:
            pass

    @contextmanager
    def conexion(self) -> Iterator[sqlite3.Connection]:
        """Transacción de escritura (BEGIN IMMEDIATE): serializa lo que debe ser
        atómico, como canjear un testigo de refresco.

        Sale por excepción con rollback. Por eso, cuando un fallo tiene que dejar
        rastro —un intento fallido, una familia revocada— el código llama a
        `conexion.commit()` ANTES de lanzar: sin eso el rollback borra justo lo
        que se quería registrar.
        """
        con = sqlite3.connect(self.ruta, timeout=15, isolation_level=None)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("BEGIN IMMEDIATE")
        try:
            yield con
            if con.in_transaction:
                con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise
        finally:
            con.close()

    def ficha(self, empresa_id: str) -> Ficha:
        with self.conexion() as con:
            fila = con.execute(
                "SELECT id, slug, nombre, estado, db_ruta FROM empresas WHERE id = ?",
                (empresa_id,),
            ).fetchone()
        if fila is None:
            raise NoEncontrado("Empresa no encontrada")
        return Ficha(**dict(fila))

    def ficha_por_slug(self, slug: str) -> Ficha:
        with self.conexion() as con:
            fila = con.execute(
                "SELECT id, slug, nombre, estado, db_ruta FROM empresas WHERE slug = ?",
                (slug,),
            ).fetchone()
        if fila is None:
            raise NoEncontrado("Empresa no encontrada")
        return Ficha(**dict(fila))


_instancias: dict[str, Control] = {}
_lock = threading.Lock()


def obtener(a: Ajustes | None = None) -> Control:
    """Un `Control` por archivo; el esquema se asegura al abrirlo la primera vez."""
    a = a or ajustes()
    clave = str(a.ruta_control)
    with _lock:
        if clave not in _instancias:
            _instancias[clave] = Control(a.ruta_control)
        return _instancias[clave]
