"""Lógica de autenticación: inicio de sesión, refresco, cierre y administración de miembros.

Es la parte que más conviene mantener casi literal respecto al módulo original
(servicio.py): cada comentario "por qué" protege una decisión de seguridad.
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from typing import Any

from identidad import contrasenas, repositorio, testigos
from identidad.config import SLUG, Ajustes, ajustes
from identidad.control import Control, ahora, obtener
from identidad.errores import (
    CredencialesInvalidas,
    CuentaBloqueada,
    NoEncontrado,
    SolicitudInvalida,
    TestigoInvalido,
)
from identidad.permisos import ADMIN, ROLES_EMPRESA
from identidad.solicitante import Solicitante

logger = logging.getLogger(__name__)

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$|^[^@\s]+@[^@\s]+$")


@dataclass(frozen=True)
class Sesion:
    access_token: str
    refresh_token: str
    expira_en: int
    solicitante: Solicitante

    def como_respuesta(self) -> dict[str, Any]:
        return {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "token_type": "Bearer",
            "expira_en": self.expira_en,
            "empresa": {"id": self.solicitante.empresa_id, "slug": self.solicitante.empresa_slug},
            "rol": self.solicitante.rol,
            "habilitacion": self.solicitante.habilitacion,
        }


def _control(control: Control | None) -> Control:
    return control or obtener()


# --- Inicio, refresco y cierre ----------------------------------------------


def iniciar_sesion(
    email: str,
    contrasena: str,
    empresa_slug: str,
    *,
    control: Control | None = None,
    a: Ajustes | None = None,
) -> Sesion:
    """Verifica credenciales y emite el par de testigos.

    Todos los fallos —usuario inexistente, contraseña incorrecta, sin membresía
    en esa empresa— devuelven el MISMO error. Distinguirlos permitiría a un
    atacante enumerar qué correos existen y en qué empresa están.
    """
    a, control = a or ajustes(), _control(control)
    with control.conexion() as con:
        usuario = repositorio.buscar_usuario_por_email(con, email)

        if usuario is None or usuario.password_hash is None:
            # Se cifra igualmente contra un hash falso para que el tiempo de
            # respuesta no delate si el correo existe.
            _quemar_tiempo(a)
            raise CredencialesInvalidas("Correo o contraseña incorrectos")

        if usuario.bloqueado:
            raise CuentaBloqueada(
                "Cuenta bloqueada temporalmente por intentos fallidos. "
                f"Vuelve a intentarlo en {a.bloqueo_minutos} minutos."
            )

        if not contrasenas.verificar(contrasena, usuario.password_hash, a):
            repositorio.registrar_intento_fallido(
                con, usuario.id, a.max_intentos_fallidos, a.bloqueo_minutos
            )
            # Sin este commit, el rollback de la excepción borra el intento y el
            # contador nunca sube: el bloqueo por fuerza bruta quedaría escrito
            # pero inoperante, que es peor que no tenerlo.
            con.commit()
            raise CredencialesInvalidas("Correo o contraseña incorrectos")

        if usuario.estado != "activo":
            raise CredencialesInvalidas("Correo o contraseña incorrectos")

        membresia = repositorio.buscar_membresia(con, usuario.id, empresa_slug)
        if membresia is None:
            raise CredencialesInvalidas("Correo o contraseña incorrectos")

        repositorio.limpiar_intentos(con, usuario.id)
        repositorio.registrar_login(con, usuario.id)

        # Endurecer los parámetros de argon2 con el tiempo no le cuesta nada al
        # usuario: el hash se actualiza en el siguiente login correcto.
        if contrasenas.necesita_recifrado(usuario.password_hash, a):
            repositorio.actualizar_hash(con, usuario.id, contrasenas.cifrar(contrasena, a))

        quien = Solicitante(
            usuario_id=usuario.id,
            empresa_id=membresia.empresa_id,
            empresa_slug=membresia.empresa_slug,
            rol=membresia.rol,
            habilitacion=membresia.habilitacion,
            areas=membresia.areas,
        )
        return _emitir(con, a, quien, testigos.nueva_familia())


def refrescar(
    refresh_token: str,
    empresa_id: str | None = None,
    *,
    control: Control | None = None,
    a: Ajustes | None = None,
) -> Sesion:
    """Canjea un testigo de refresco por uno nuevo, rotándolo.

    `empresa_id` permite cambiar de empresa sin volver a escribir la contraseña,
    para quien pertenece a varias.
    """
    a, control = a or ajustes(), _control(control)
    huella = testigos.huella(refresh_token)
    with control.conexion() as con:
        guardado = repositorio.buscar_refresco(con, huella)
        if guardado is None:
            raise TestigoInvalido("Testigo de refresco desconocido")

        # Reúso detectado: este testigo ya se canjeó. O bien alguien lo copió, o
        # bien un cliente reintentó. En ambos casos se corta la sesión entera y
        # se obliga a iniciar de nuevo; es el único modo de expulsar a quien
        # tenga una copia.
        if guardado["revocado_at"] is not None:
            return _reuso(con, guardado["familia_id"])

        if guardado["expira_at"] <= ahora():
            raise TestigoInvalido("Testigo de refresco expirado")

        if repositorio.estado_usuario(con, guardado["usuario_id"]) != "activo":
            raise TestigoInvalido("La cuenta no está activa")

        objetivo = empresa_id or guardado["empresa_id"]
        membresia = repositorio.buscar_membresia_por_empresa_id(con, guardado["usuario_id"], objetivo)
        if membresia is None:
            raise TestigoInvalido("Sin membresía activa en esa empresa")

        # Si dos peticiones canjean el mismo testigo a la vez, solo una lo
        # revoca; la otra ve `False` y se trata como reúso.
        if not repositorio.revocar_refresco(con, guardado["id"]):
            return _reuso(con, guardado["familia_id"])

        quien = Solicitante(
            usuario_id=guardado["usuario_id"],
            empresa_id=membresia.empresa_id,
            empresa_slug=membresia.empresa_slug,
            rol=membresia.rol,
            habilitacion=membresia.habilitacion,
            areas=membresia.areas,
        )
        return _emitir(con, a, quien, guardado["familia_id"])


def _reuso(con, familia_id: str):
    revocados = repositorio.revocar_familia(con, familia_id)
    # Confirmar ANTES de lanzar: el gestor de contexto hace rollback al salir por
    # excepción, y sin este commit la revocación se deshace y el atacante
    # conserva la sesión, mientras el aviso dice que se revocó.
    con.commit()
    logger.warning("Reúso de testigo de refresco: familia %s revocada (%d testigos)", familia_id, revocados)
    raise TestigoInvalido("Testigo de refresco ya utilizado")


def cerrar_sesion(refresh_token: str, *, control: Control | None = None) -> None:
    """Revoca la familia entera, no solo el testigo presentado: cerrar sesión
    debe cerrarla también en la pestaña de al lado."""
    huella = testigos.huella(refresh_token)
    with _control(control).conexion() as con:
        guardado = repositorio.buscar_refresco(con, huella)
        if guardado is not None:
            repositorio.revocar_familia(con, guardado["familia_id"])


def cerrar_todas(usuario_id: str, *, control: Control | None = None) -> int:
    with _control(control).conexion() as con:
        return repositorio.revocar_todos_del_usuario(con, usuario_id)


def _emitir(con, a: Ajustes, quien: Solicitante, familia_id: str) -> Sesion:
    acceso, expira_en = testigos.emitir_acceso(quien, a)
    secreto, huella = testigos.nuevo_refresco()
    repositorio.guardar_refresco(
        con, quien.usuario_id, quien.empresa_id, huella, familia_id, testigos.caducidad_refresco(a)
    )
    return Sesion(access_token=acceso, refresh_token=secreto, expira_en=expira_en, solicitante=quien)


_senuelo: dict[tuple[int, int, int], str] = {}
_lock_senuelo = threading.Lock()


def _quemar_tiempo(a: Ajustes) -> None:
    """Verifica una contraseña ficticia para igualar el tiempo de respuesta.

    Sin esto, un correo inexistente responde en microsegundos y uno existente en
    decenas de milisegundos, lo que permite enumerar usuarios con un cronómetro.

    El hash señuelo se genera con los MISMOS parámetros que los reales y se
    guarda en memoria: uno fijo y mal formado haría que la verificación fallara
    de inmediato y no consumiera tiempo.
    """
    clave = (a.argon2_time_cost, a.argon2_memory_cost, a.argon2_parallelism)
    with _lock_senuelo:
        if clave not in _senuelo:
            _senuelo[clave] = contrasenas._hasher(a).hash("contrasena-que-nadie-usa")
        hash_falso = _senuelo[clave]
    contrasenas.verificar("contrasena-inexistente", hash_falso, a)


# --- Perfil y marca ---------------------------------------------------------


def datos_de_usuario(usuario_id: str, *, control: Control | None = None) -> dict[str, str]:
    with _control(control).conexion() as con:
        datos = repositorio.datos_basicos(con, usuario_id)
    if datos is None:
        raise NoEncontrado("Usuario no encontrado")
    return datos


def marca_publica(slug: str, *, control: Control | None = None) -> dict[str, Any]:
    """Solo nombre y colores: al ser pública, cualquiera podría usarla para
    sondear qué empresas existen y en qué situación están."""
    with _control(control).conexion() as con:
        marca = repositorio.marca_por_slug(con, slug)
    if marca is None:
        raise NoEncontrado("Organización no encontrada")
    return {
        "empresa": marca["slug"],
        "nombre": marca["nombre_visible"] or marca["nombre"],
        "logo_url": marca["logo_url"],
        "color_primario": marca["color_primario"],
        "color_acento": marca["color_acento"],
    }


# --- Empresas y miembros ------------------------------------------------------


def crear_empresa(
    slug: str, nombre: str, db_ruta: str, *, control: Control | None = None
) -> tuple[str, bool]:
    slug = slug.strip().lower()
    if not SLUG.fullmatch(slug):
        raise SolicitudInvalida(
            "El identificador de la empresa debe tener de 3 a 40 caracteres: "
            "minúsculas, números y guiones."
        )
    if not nombre.strip():
        raise SolicitudInvalida("Falta el nombre de la empresa.")
    with _control(control).conexion() as con:
        return repositorio.crear_empresa(con, slug, nombre.strip(), db_ruta)


def crear_usuario_con_membresia(
    empresa_id: str,
    email: str,
    nombre: str,
    rol: str,
    contrasena: str,
    *,
    habilitacion: str = "interno",
    areas: tuple[str, ...] = (),
    control: Control | None = None,
    a: Ajustes | None = None,
) -> tuple[str, bool]:
    """Crea (o reutiliza) un usuario y le da membresía en una empresa.

    **La contraseña solo se fija al crear.** Si el correo ya existe porque la
    persona está en otra empresa, NO se reemplaza: hacerlo dejaría fuera a
    alguien que ya trabaja y convertiría esto en una forma de tomar una cuenta
    ajena. Devuelve `(usuario_id, se_creo)` para decir la verdad sobre si la
    contraseña indicada sirve o no.
    """
    a = a or ajustes()
    email = email.strip().lower()
    nombre = nombre.strip()
    if not _EMAIL.match(email):
        raise SolicitudInvalida("Indica un correo válido.")
    if not 1 <= len(nombre) <= 100:
        raise SolicitudInvalida("El nombre debe tener entre 1 y 100 caracteres.")
    if rol not in ROLES_EMPRESA:
        raise SolicitudInvalida(f"Rol inválido. Usa uno de: {', '.join(ROLES_EMPRESA)}.")
    hash_contrasena = contrasenas.cifrar(contrasena, a)
    with _control(control).conexion() as con:
        usuario_id, se_creo = repositorio.crear_o_reutilizar_usuario(con, email, nombre, hash_contrasena)
        repositorio.guardar_membresia(con, usuario_id, empresa_id, rol, habilitacion, list(areas))
    return usuario_id, se_creo


def listar_miembros(empresa_id: str, *, control: Control | None = None) -> list[dict[str, Any]]:
    with _control(control).conexion() as con:
        return repositorio.listar_miembros(con, empresa_id)


def actualizar_miembro(
    empresa_id: str,
    usuario_id: str,
    *,
    rol: str | None = None,
    activo: bool | None = None,
    contrasena: str | None = None,
    actor_id: str | None = None,
    control: Control | None = None,
    a: Ajustes | None = None,
) -> None:
    """Rol, suspensión y contraseña de un miembro, con las salvaguardas de siempre:
    nadie se quita su propio acceso de administrador y la empresa nunca se queda
    sin uno. Un cambio de contraseña o una suspensión cierran sus sesiones."""
    a = a or ajustes()
    if rol is not None and rol not in ROLES_EMPRESA:
        raise SolicitudInvalida(f"Rol inválido. Usa uno de: {', '.join(ROLES_EMPRESA)}.")
    with _control(control).conexion() as con:
        actual = repositorio.membresia_de(con, usuario_id, empresa_id)
        if actual is None:
            raise NoEncontrado("Ese usuario no pertenece a la empresa")

        deja_de_ser_admin = actual["rol"] == ADMIN and (
            (rol is not None and rol != ADMIN) or activo is False
        )
        if deja_de_ser_admin:
            if actor_id == usuario_id:
                raise SolicitudInvalida("No puedes quitarte tu propio acceso de administrador")
            if repositorio.contar_administradores_activos(con, empresa_id, ADMIN) <= 1:
                raise SolicitudInvalida("La empresa debe conservar al menos un administrador")

        if contrasena:
            if repositorio.contar_membresias(con, usuario_id) > 1:
                raise SolicitudInvalida(
                    "Esa persona pertenece a más de una empresa: su contraseña la cambia ella misma."
                )
            repositorio.actualizar_hash(con, usuario_id, contrasenas.cifrar(contrasena, a), es_cambio=True)
            repositorio.limpiar_intentos(con, usuario_id)
            repositorio.revocar_todos_del_usuario(con, usuario_id)
        if rol is not None and rol != actual["rol"]:
            repositorio.cambiar_rol(con, usuario_id, empresa_id, rol)
            repositorio.revocar_de_empresa(con, usuario_id, empresa_id)
        if activo is not None:
            repositorio.cambiar_estado_membresia(
                con, usuario_id, empresa_id, "activo" if activo else "suspendido"
            )
            if not activo:
                repositorio.revocar_de_empresa(con, usuario_id, empresa_id)


def desbloquear_usuario(email: str, *, control: Control | None = None) -> bool:
    with _control(control).conexion() as con:
        usuario = repositorio.buscar_usuario_por_email(con, email)
        if usuario is None:
            return False
        repositorio.desbloquear(con, usuario.id)
        return True


# --- Arranque -----------------------------------------------------------------


def preparar(a: Ajustes | None = None) -> dict[str, Any]:
    """Deja listo lo mínimo para que el login funcione: base de control, claves de
    firma y la empresa por defecto (apuntando a la base de datos que ya usaba la
    aplicación). No crea usuarios: la contraseña de la primera persona la elige
    quien administra el sistema, con `python -m identidad.cli crear-usuario`."""
    from identidad.config import claves

    a = a or ajustes()
    claves(a)
    control = obtener(a)
    with control.conexion() as con:
        _, empresa_nueva = repositorio.crear_empresa(
            con, a.empresa_defecto, a.empresa_defecto_nombre, str(a.ruta_db_defecto)
        )
        repositorio.limpiar_caducados(con)
        usuarios = repositorio.contar_usuarios(con)
    return {"empresa": a.empresa_defecto, "empresa_nueva": empresa_nueva, "usuarios": usuarios}
