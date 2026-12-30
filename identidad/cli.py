"""Administración desde la terminal (no hay pantalla de plataforma).

  python -m identidad.cli crear-empresa --slug acme --nombre "Acme S.A."
  python -m identidad.cli crear-usuario --empresa ethk --email admin@local.com --nombre Admin --rol admin
  python -m identidad.cli crear-operador            (pregunta correo, nombre y contraseña; rol operador)
  python -m identidad.cli listar [--empresa ethk]
  python -m identidad.cli cambiar-clave --empresa ethk --email admin@local.com
  python -m identidad.cli desbloquear --email admin@local.com

La contraseña se pide por teclado (sin eco). Con --generar se crea una aleatoria
y se muestra UNA vez; no queda guardada en ningún sitio en claro.
"""

from __future__ import annotations

import argparse
import getpass
import secrets
import sys
from pathlib import Path

from identidad import servicio
from identidad.config import ajustes
from identidad.control import obtener
from identidad.errores import ErrorPlataforma
from identidad.permisos import ROLES_EMPRESA


def _clave(args: argparse.Namespace) -> tuple[str, bool]:
    if getattr(args, "generar", False):
        return secrets.token_urlsafe(18), True
    primera = getpass.getpass("Contraseña (mínimo 12 caracteres): ")
    if primera != getpass.getpass("Repite la contraseña: "):
        sys.exit("Las contraseñas no coinciden.")
    return primera, False


def _empresa(slug: str):
    try:
        return obtener().ficha_por_slug(slug)
    except ErrorPlataforma:
        sys.exit(f"No existe la empresa «{slug}». Créala con: python -m identidad.cli crear-empresa")


def cmd_crear_empresa(args: argparse.Namespace) -> None:
    servicio.preparar()
    ruta = args.db_ruta or str(Path(ajustes().ruta_db_defecto).parent / f"{args.slug}.db")
    empresa_id, nueva = servicio.crear_empresa(args.slug, args.nombre, ruta)
    print(f"{'Creada' if nueva else 'Ya existía'} la empresa «{args.slug}» ({empresa_id}). Datos: {ruta}")


def cmd_crear_usuario(args: argparse.Namespace) -> None:
    servicio.preparar()
    ficha = _empresa(args.empresa)
    clave, generada = _clave(args)
    try:
        _, nuevo = servicio.crear_usuario_con_membresia(
            ficha.id, args.email, args.nombre, args.rol, clave
        )
    except ErrorPlataforma as error:
        sys.exit(error.mensaje)
    if not nuevo:
        print(
            f"{args.email} ya existía: ahora tiene el rol «{args.rol}» en «{args.empresa}» "
            "y conserva su contraseña."
        )
    elif generada:
        print(f"Usuario creado. Contraseña generada (guárdala, no se vuelve a mostrar): {clave}")
    else:
        print("Usuario creado.")


def _preguntar(texto: str) -> str:
    valor = input(texto).strip()
    if not valor:
        sys.exit("Ese dato es obligatorio.")
    return valor


def cmd_crear_operador(args: argparse.Namespace) -> None:
    """Atajo para quien solo envía (pantalla Enviar mensajes). Pregunta lo que falte.

    No le cambia el rol a alguien que ya existe con otro rol: así no se baja por error a un admin."""
    servicio.preparar()
    ficha = _empresa(args.empresa)
    args.email = (args.email or _preguntar("Correo del operador: ")).strip().lower()
    actual = next((m for m in servicio.listar_miembros(ficha.id) if m["email"] == args.email), None)
    if actual is not None and actual["rol"] != "operador":
        sys.exit(f"{args.email} ya existe con el rol «{actual['rol']}». No se cambió nada.")
    if actual is not None:
        sys.exit(f"{args.email} ya es operador. Para su contraseña usa: ./servicio.sh clave {args.email}")
    args.nombre = args.nombre or _preguntar("Nombre: ")
    args.rol = "operador"
    cmd_crear_usuario(args)
    print("Entra con ese correo y contraseña; solo verá «Enviar mensajes».")


def cmd_listar(args: argparse.Namespace) -> None:
    servicio.preparar()
    ficha = _empresa(args.empresa)
    for m in servicio.listar_miembros(ficha.id):
        marca = "activo" if m["activo"] else "SUSPENDIDO"
        print(f"{m['email']:<34} {m['nombre']:<24} {m['rol']:<12} {marca}")


def cmd_cambiar_clave(args: argparse.Namespace) -> None:
    servicio.preparar()
    ficha = _empresa(args.empresa)
    miembro = next(
        (m for m in servicio.listar_miembros(ficha.id) if m["email"] == args.email.strip().lower()), None
    )
    if miembro is None:
        sys.exit("Esa persona no pertenece a la empresa.")
    clave, generada = _clave(args)
    try:
        servicio.actualizar_miembro(ficha.id, miembro["id"], contrasena=clave)
    except ErrorPlataforma as error:
        sys.exit(error.mensaje)
    print(f"Contraseña cambiada y sesiones cerradas. {'Nueva: ' + clave if generada else ''}".strip())


def cmd_desbloquear(args: argparse.Namespace) -> None:
    servicio.preparar()
    print("Desbloqueada." if servicio.desbloquear_usuario(args.email) else "No existe ese correo.")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m identidad.cli", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    e = sub.add_parser("crear-empresa")
    e.add_argument("--slug", required=True)
    e.add_argument("--nombre", required=True)
    e.add_argument("--db-ruta", help="Archivo SQLite de datos de la empresa (por defecto datos/<slug>.db)")
    e.set_defaults(fn=cmd_crear_empresa)

    u = sub.add_parser("crear-usuario")
    u.add_argument("--empresa", default=ajustes().empresa_defecto)
    u.add_argument("--email", required=True)
    u.add_argument("--nombre", required=True)
    u.add_argument("--rol", choices=ROLES_EMPRESA, default="solicitante")
    u.add_argument("--generar", action="store_true", help="Genera una contraseña aleatoria")
    u.set_defaults(fn=cmd_crear_usuario)

    o = sub.add_parser("crear-operador", help="Usuario que solo puede enviar (rol operador)")
    o.add_argument("--empresa", default=ajustes().empresa_defecto)
    o.add_argument("--email", help="Si falta, se pregunta")
    o.add_argument("--nombre", help="Si falta, se pregunta")
    o.add_argument("--generar", action="store_true", help="Genera una contraseña aleatoria")
    o.set_defaults(fn=cmd_crear_operador)

    li = sub.add_parser("listar")
    li.add_argument("--empresa", default=ajustes().empresa_defecto)
    li.set_defaults(fn=cmd_listar)

    c = sub.add_parser("cambiar-clave")
    c.add_argument("--empresa", default=ajustes().empresa_defecto)
    c.add_argument("--email", required=True)
    c.add_argument("--generar", action="store_true")
    c.set_defaults(fn=cmd_cambiar_clave)

    d = sub.add_parser("desbloquear")
    d.add_argument("--email", required=True)
    d.set_defaults(fn=cmd_desbloquear)

    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
