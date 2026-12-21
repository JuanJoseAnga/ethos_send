"""Acceso a las tablas de la base de control. Privado del módulo `identidad`."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from identidad.control import a_texto, ahora, de_texto, nuevo_id


@dataclass(frozen=True)
class UsuarioFila:
    id: str
    email: str
    password_hash: str | None
    nombre: str
    estado: str
    intentos_fallidos: int
    bloqueado_hasta: datetime | None

    @property
    def bloqueado(self) -> bool:
        if self.estado == "bloqueado":
            return True
        return self.bloqueado_hasta is not None and self.bloqueado_hasta > ahora()


@dataclass(frozen=True)
class MembresiaFila:
    empresa_id: str
    empresa_slug: str
    rol: str
    habilitacion: str
    areas: tuple[str, ...]


def _usuario(fila: sqlite3.Row | None) -> UsuarioFila | None:
    if fila is None:
        return None
    return UsuarioFila(
        id=fila["id"],
        email=fila["email"],
        password_hash=fila["password_hash"],
        nombre=fila["nombre"],
        estado=fila["estado"],
        intentos_fallidos=fila["intentos_fallidos"],
        bloqueado_hasta=de_texto(fila["bloqueado_hasta"]),
    )


def _membresia(fila: sqlite3.Row | None) -> MembresiaFila | None:
    if fila is None:
        return None
    return MembresiaFila(
        empresa_id=fila["empresa_id"],
        empresa_slug=fila["empresa_slug"],
        rol=fila["rol"],
        habilitacion=fila["habilitacion"],
        areas=tuple(json.loads(fila["areas"] or "[]")),
    )


# --- Usuarios --------------------------------------------------------------

_COLUMNAS_USUARIO = (
    "id, email, password_hash, nombre, estado, intentos_fallidos, bloqueado_hasta"
)


def buscar_usuario_por_email(con: sqlite3.Connection, email: str) -> UsuarioFila | None:
    return _usuario(
        con.execute(
            f"SELECT {_COLUMNAS_USUARIO} FROM usuarios WHERE email = ?",
            (email.strip().lower(),),
        ).fetchone()
    )


def datos_basicos(con: sqlite3.Connection, usuario_id: str) -> dict[str, str] | None:
    fila = con.execute("SELECT nombre, email FROM usuarios WHERE id = ?", (usuario_id,)).fetchone()
    return dict(fila) if fila else None


def crear_o_reutilizar_usuario(
    con: sqlite3.Connection, email: str, nombre: str, password_hash: str
) -> tuple[str, bool]:
    """Idempotente por correo. Si el usuario ya existe NO se toca su contraseña:
    reejecutar un aprovisionamiento no puede ser una forma de tomar una cuenta."""
    email = email.strip().lower()
    existente = con.execute("SELECT id FROM usuarios WHERE email = ?", (email,)).fetchone()
    if existente:
        con.execute("UPDATE usuarios SET nombre = ? WHERE id = ?", (nombre, existente["id"]))
        return existente["id"], False
    usuario_id = nuevo_id()
    momento = a_texto(ahora())
    con.execute(
        "INSERT INTO usuarios (id, email, nombre, password_hash, estado, password_cambiada_at, creado_at)"
        " VALUES (?, ?, ?, ?, 'activo', ?, ?)",
        (usuario_id, email, nombre, password_hash, momento, momento),
    )
    return usuario_id, True


def registrar_intento_fallido(
    con: sqlite3.Connection, usuario_id: str, maximo: int, bloqueo_minutos: int
) -> None:
    """Suma un intento y bloquea al alcanzar el máximo."""
    hasta = a_texto(ahora() + timedelta(minutes=bloqueo_minutos))
    con.execute(
        """
        UPDATE usuarios
           SET intentos_fallidos = intentos_fallidos + 1,
               bloqueado_hasta = CASE WHEN intentos_fallidos + 1 >= ? THEN ? ELSE bloqueado_hasta END
         WHERE id = ?
        """,
        (maximo, hasta, usuario_id),
    )


def registrar_login(con: sqlite3.Connection, usuario_id: str) -> None:
    con.execute(
        "UPDATE usuarios SET ultimo_login_at = ? WHERE id = ?", (a_texto(ahora()), usuario_id)
    )


def limpiar_intentos(con: sqlite3.Connection, usuario_id: str) -> None:
    con.execute(
        "UPDATE usuarios SET intentos_fallidos = 0, bloqueado_hasta = NULL WHERE id = ?",
        (usuario_id,),
    )


def actualizar_hash(
    con: sqlite3.Connection, usuario_id: str, nuevo_hash: str, es_cambio: bool = False
) -> None:
    con.execute(
        "UPDATE usuarios SET password_hash = ?, password_cambiada_at = COALESCE(?, password_cambiada_at)"
        " WHERE id = ?",
        (nuevo_hash, a_texto(ahora()) if es_cambio else None, usuario_id),
    )


# --- Empresas y membresías -------------------------------------------------


def crear_empresa(
    con: sqlite3.Connection, slug: str, nombre: str, db_ruta: str
) -> tuple[str, bool]:
    existente = con.execute("SELECT id FROM empresas WHERE slug = ?", (slug,)).fetchone()
    if existente:
        return existente["id"], False
    empresa_id = nuevo_id()
    con.execute(
        "INSERT INTO empresas (id, slug, nombre, estado, db_ruta, creada_at)"
        " VALUES (?, ?, ?, 'activa', ?, ?)",
        (empresa_id, slug, nombre, db_ruta, a_texto(ahora())),
    )
    con.execute("INSERT INTO marca_empresa (empresa_id, nombre_visible) VALUES (?, ?)", (empresa_id, nombre))
    return empresa_id, True


def contar_empresas(con: sqlite3.Connection) -> int:
    return con.execute("SELECT COUNT(*) AS n FROM empresas").fetchone()["n"]


def contar_usuarios(con: sqlite3.Connection) -> int:
    return con.execute("SELECT COUNT(*) AS n FROM usuarios").fetchone()["n"]


def listar_empresas(con: sqlite3.Connection) -> list[dict[str, Any]]:
    return [
        dict(f)
        for f in con.execute(
            "SELECT id, slug, nombre, estado, db_ruta FROM empresas ORDER BY slug"
        ).fetchall()
    ]


_SELECT_MEMBRESIA = """
    SELECT e.id AS empresa_id, e.slug AS empresa_slug, m.rol, m.habilitacion, m.areas
      FROM membresias m JOIN empresas e ON e.id = m.empresa_id
     WHERE m.usuario_id = ? AND {filtro}
       AND e.estado = 'activa' AND m.estado = 'activo'
"""


def buscar_membresia(
    con: sqlite3.Connection, usuario_id: str, empresa_slug: str
) -> MembresiaFila | None:
    return _membresia(
        con.execute(_SELECT_MEMBRESIA.format(filtro="e.slug = ?"), (usuario_id, empresa_slug)).fetchone()
    )


def buscar_membresia_por_empresa_id(
    con: sqlite3.Connection, usuario_id: str, empresa_id: str
) -> MembresiaFila | None:
    return _membresia(
        con.execute(_SELECT_MEMBRESIA.format(filtro="e.id = ?"), (usuario_id, empresa_id)).fetchone()
    )


def guardar_membresia(
    con: sqlite3.Connection,
    usuario_id: str,
    empresa_id: str,
    rol: str,
    habilitacion: str,
    areas: list[str],
) -> None:
    con.execute(
        """
        INSERT INTO membresias (usuario_id, empresa_id, rol, habilitacion, areas, creada_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT (usuario_id, empresa_id) DO UPDATE
            SET rol = excluded.rol, habilitacion = excluded.habilitacion, areas = excluded.areas
        """,
        (usuario_id, empresa_id, rol, habilitacion, json.dumps(areas), a_texto(ahora())),
    )


def listar_miembros(con: sqlite3.Connection, empresa_id: str) -> list[dict[str, Any]]:
    filas = con.execute(
        """
        SELECT u.id, u.nombre, u.email, m.rol, m.habilitacion, m.areas, m.estado AS estado_membresia,
               u.estado AS estado_usuario, u.ultimo_login_at
          FROM membresias m JOIN usuarios u ON u.id = m.usuario_id
         WHERE m.empresa_id = ?
         ORDER BY lower(u.nombre)
        """,
        (empresa_id,),
    ).fetchall()
    salida = []
    for f in filas:
        d = dict(f)
        d["areas"] = json.loads(d["areas"] or "[]")
        d["activo"] = d["estado_membresia"] == "activo" and d["estado_usuario"] != "bloqueado"
        salida.append(d)
    return salida


def membresia_de(con: sqlite3.Connection, usuario_id: str, empresa_id: str) -> sqlite3.Row | None:
    return con.execute(
        "SELECT rol, habilitacion, areas, estado FROM membresias WHERE usuario_id = ? AND empresa_id = ?",
        (usuario_id, empresa_id),
    ).fetchone()


def cambiar_rol(con: sqlite3.Connection, usuario_id: str, empresa_id: str, rol: str) -> None:
    con.execute(
        "UPDATE membresias SET rol = ? WHERE usuario_id = ? AND empresa_id = ?",
        (rol, usuario_id, empresa_id),
    )


def cambiar_estado_membresia(
    con: sqlite3.Connection, usuario_id: str, empresa_id: str, estado: str
) -> None:
    con.execute(
        "UPDATE membresias SET estado = ? WHERE usuario_id = ? AND empresa_id = ?",
        (estado, usuario_id, empresa_id),
    )


def contar_administradores_activos(con: sqlite3.Connection, empresa_id: str, rol_admin: str) -> int:
    return con.execute(
        "SELECT COUNT(*) AS n FROM membresias WHERE empresa_id = ? AND rol = ? AND estado = 'activo'",
        (empresa_id, rol_admin),
    ).fetchone()["n"]


def marca_por_slug(con: sqlite3.Connection, slug: str) -> dict[str, Any] | None:
    fila = con.execute(
        """
        SELECT e.slug, e.nombre, m.nombre_visible, m.logo_url, m.color_primario, m.color_acento
          FROM empresas e LEFT JOIN marca_empresa m ON m.empresa_id = e.id
         WHERE e.slug = ? AND e.estado = 'activa'
        """,
        (slug,),
    ).fetchone()
    return dict(fila) if fila else None


# --- Testigos de refresco --------------------------------------------------


def guardar_refresco(
    con: sqlite3.Connection,
    usuario_id: str,
    empresa_id: str,
    token_hash: str,
    familia_id: str,
    expira_at: datetime,
) -> None:
    con.execute(
        "INSERT INTO tokens_refresco (id, usuario_id, empresa_id, token_hash, familia_id, expira_at, creado_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (nuevo_id(), usuario_id, empresa_id, token_hash, familia_id, a_texto(expira_at), a_texto(ahora())),
    )


def buscar_refresco(con: sqlite3.Connection, token_hash: str) -> dict[str, Any] | None:
    fila = con.execute(
        "SELECT id, usuario_id, empresa_id, familia_id, expira_at, revocado_at"
        " FROM tokens_refresco WHERE token_hash = ?",
        (token_hash,),
    ).fetchone()
    if fila is None:
        return None
    d = dict(fila)
    d["expira_at"] = de_texto(d["expira_at"])
    d["revocado_at"] = de_texto(d["revocado_at"])
    return d


def revocar_refresco(con: sqlite3.Connection, token_id: str) -> bool:
    """Revoca UN testigo. Devuelve si lo revocó: si otro lo canjeó antes (carrera
    entre dos pestañas), devuelve False y el llamador lo trata como reúso."""
    return (
        con.execute(
            "UPDATE tokens_refresco SET revocado_at = ? WHERE id = ? AND revocado_at IS NULL",
            (a_texto(ahora()), token_id),
        ).rowcount
        == 1
    )


def revocar_familia(con: sqlite3.Connection, familia_id: str) -> int:
    """Revoca toda la cadena de una sesión. Se dispara al recibir un testigo ya
    revocado: señal de que alguien lo copió, y ante la duda se corta todo."""
    return con.execute(
        "UPDATE tokens_refresco SET revocado_at = ? WHERE familia_id = ? AND revocado_at IS NULL",
        (a_texto(ahora()), familia_id),
    ).rowcount


def revocar_todos_del_usuario(con: sqlite3.Connection, usuario_id: str) -> int:
    """Cierra la sesión en todos los dispositivos. Obligatorio al cambiar la
    contraseña: si no, quien haya robado una sesión la conserva."""
    return con.execute(
        "UPDATE tokens_refresco SET revocado_at = ? WHERE usuario_id = ? AND revocado_at IS NULL",
        (a_texto(ahora()), usuario_id),
    ).rowcount


def revocar_de_empresa(con: sqlite3.Connection, usuario_id: str, empresa_id: str) -> int:
    return con.execute(
        "UPDATE tokens_refresco SET revocado_at = ?"
        " WHERE usuario_id = ? AND empresa_id = ? AND revocado_at IS NULL",
        (a_texto(ahora()), usuario_id, empresa_id),
    ).rowcount


def limpiar_caducados(con: sqlite3.Connection) -> int:
    """Borra refrescos caducados hace más de 7 días (conserva el rastro reciente)."""
    limite = a_texto(ahora() - timedelta(days=7))
    return con.execute("DELETE FROM tokens_refresco WHERE expira_at < ?", (limite,)).rowcount


def estado_usuario(con: sqlite3.Connection, usuario_id: str) -> str | None:
    fila = con.execute("SELECT estado FROM usuarios WHERE id = ?", (usuario_id,)).fetchone()
    return fila["estado"] if fila else None


def contar_membresias(con: sqlite3.Connection, usuario_id: str) -> int:
    return con.execute(
        "SELECT COUNT(*) AS n FROM membresias WHERE usuario_id = ?", (usuario_id,)
    ).fetchone()["n"]


def desbloquear(con: sqlite3.Connection, usuario_id: str) -> None:
    con.execute(
        "UPDATE usuarios SET intentos_fallidos = 0, bloqueado_hasta = NULL,"
        " estado = CASE WHEN estado = 'bloqueado' THEN 'activo' ELSE estado END WHERE id = ?",
        (usuario_id,),
    )
