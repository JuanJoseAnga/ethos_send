"""Workflow de campanas: del correo al reporte (ver PLAN_WORKFLOW_CAMPANAS.md).

  1 Recepcion -> 2 Revision (IA + reglas) -> 3 Creacion (agente) -> 4 Validacion (codigo)
  -> 5 Prueba y aprobacion (persona) -> 6 Envio (motor de app.py) -> 7 Revision -> 8 Estandarizacion

Regla principal: la IA propone y una persona aprueba. Ninguna campana sale sin aprobacion, y la aprobacion
vale solo para esa version exacta (mensaje + contactos + adjuntos + limites): si algo cambia, se pierde.
"""
import hashlib
import json
import os
import re
import threading
import time
import traceback
import uuid
from datetime import datetime, timedelta
from functools import wraps

from flask import Blueprint, jsonify, request
from werkzeug.utils import secure_filename

import agente
import config
import correo
import db
import sender
import validacion
from identidad import seguridad, servicio as identidad
from identidad.control import obtener as control_identidad
from identidad.errores import ErrorPlataforma
from identidad.seguridad import exigir

bp = Blueprint("campanas", __name__)
DEPS = None  # lo inyecta app.py (evita importar app.py de vuelta)

BASE = os.path.dirname(os.path.abspath(__file__))
F_GUIA = os.path.join(BASE, "datos", "guia_marca.md")

ESTADOS = ["RECIBIDA", "EN_REVISION", "FALTAN_DATOS", "EN_CREACION", "EN_VALIDACION", "REVISION_AREA", "POR_APROBAR", "APROBADA",
           "PROGRAMADA", "ENVIANDO", "ENVIADA", "EN_ANALISIS", "CERRADA", "CANCELADA", "DESCARTADA"]
TRANSICIONES = {
    "RECIBIDA": {"EN_REVISION", "CANCELADA"},
    "EN_REVISION": {"FALTAN_DATOS", "EN_CREACION", "DESCARTADA", "CANCELADA"},
    "FALTAN_DATOS": {"EN_REVISION", "CANCELADA"},
    # Dos revisiones humanas: primero el AREA que creo la campana (REVISION_AREA), luego el equipo aprobador (POR_APROBAR).
    "EN_CREACION": {"EN_VALIDACION", "REVISION_AREA", "CANCELADA"},
    "EN_VALIDACION": {"EN_CREACION", "REVISION_AREA", "CANCELADA"},
    "REVISION_AREA": {"EN_CREACION", "EN_VALIDACION", "POR_APROBAR", "CANCELADA"},
    "POR_APROBAR": {"EN_CREACION", "EN_VALIDACION", "REVISION_AREA", "APROBADA", "CANCELADA"},
    "APROBADA": {"POR_APROBAR", "REVISION_AREA", "EN_VALIDACION", "PROGRAMADA", "CANCELADA"},
    "PROGRAMADA": {"APROBADA", "ENVIANDO", "ENVIADA", "CANCELADA"},
    "ENVIANDO": {"PROGRAMADA", "ENVIADA", "CANCELADA"},
    "ENVIADA": {"EN_ANALISIS"},
    "EN_ANALISIS": {"CERRADA"},
    "CANCELADA": set(), "CERRADA": set(), "DESCARTADA": set(),
}
EDITABLES = {"EN_VALIDACION", "REVISION_AREA", "POR_APROBAR", "APROBADA"}   # el mensaje, la lista y los limites se pueden tocar
EN_APROBACION = {"POR_APROBAR", "APROBADA"}   # en manos del equipo aprobador: el area ya no la toca, solo se le devuelve
MAX_RONDAS_IA = 3          # tras tres rondas de cambios con la IA, se termina a mano
MAX_CORRECCIONES_AUTO = 2  # reescrituras automaticas cuando falla la validacion del texto
HORAS_AVISO = 48
TIPOS_ANOTACION = {"nota", "devolucion", "confirmacion_area"}   # lo que las personas se dicen entre si

CFG_DEFECTO = {  # mismos valores que la pantalla de envio manual
    "delay_min": 8, "delay_max": 20, "larga_cada": 10, "larga_min": 60, "larga_max": 120,
    "lim_hora": 30, "lim_dia": 200, "calentamiento": False, "horario": False, "h_ini": "08:00", "h_fin": "20:00",
    "navegador": "auto", "pie": True, "baja": False, "programado": "", "rapido": False,
}
CFG_EDITABLE = set(CFG_DEFECTO) | {"cuentas"}

_tareas = {}                 # codigo -> texto de lo que esta haciendo la IA en segundo plano
_lock_tareas = threading.Lock()
_lock_envio = threading.RLock()
_pruebas = {}                # codigo -> huella con la que se lanzo la prueba


class Error(Exception):
    """Error de negocio mostrable al usuario (HTTP 400 por defecto)."""
    def __init__(self, msg, codigo=400):
        super().__init__(msg)
        self.codigo = codigo


def configurar(deps):
    global DEPS
    DEPS = deps


# ================================================================= usuarios y sesion
# El login (JWT, refresco, bloqueo) vive en identidad/. Aqui solo se pregunta quien es
# y que permiso tiene: la puerta global de /api ya exigio un testigo valido.
def usuario_actual():
    """{id, nombre, email, rol, empresa} de quien hace la peticion (sale del testigo firmado)."""
    quien = seguridad.solicitante_actual()
    persona = identidad.datos_de_usuario(quien.usuario_id)
    return {"id": quien.usuario_id, "nombre": persona["nombre"], "email": persona["email"], "rol": quien.rol,
            "empresa": quien.empresa_slug, "empresa_id": quien.empresa_id, "solicitante": quien}


@bp.before_request
def _proteger():
    """Anti-CSRF: las acciones que cambian algo exigen una cabecera propia (el navegador la bloquea entre sitios)."""
    if request.method in ("POST", "PUT", "DELETE") and request.headers.get("X-Campanas") != "1":
        return jsonify(error="Petición no permitida"), 403


@bp.errorhandler(Error)
def _error_negocio(e):
    return jsonify(error=str(e)), e.codigo


@bp.errorhandler(agente.AgenteError)
def _error_agente(e):
    return jsonify(error=str(e)), 502


def _json():
    return request.get_json(silent=True) or {}


def _miembro(m):
    return {"id": m["id"], "nombre": m["nombre"], "email": m["email"], "rol": m["rol"], "activo": m["activo"],
            "ultimo_login": m["ultimo_login_at"]}


def _ante_error(fn):
    try:
        return fn()
    except ErrorPlataforma as e:
        raise Error(e.mensaje, e.estado)


@bp.get("/api/usuarios")
@exigir("usuarios.gestionar")
def usuarios_listar():
    return jsonify([_miembro(m) for m in identidad.listar_miembros(seguridad.solicitante_actual().empresa_id)])


@bp.post("/api/usuarios")
@exigir("usuarios.gestionar")
def usuarios_crear():
    d = _json()
    quien = seguridad.solicitante_actual()
    _, nuevo = _ante_error(lambda: identidad.crear_usuario_con_membresia(
        quien.empresa_id, d.get("email") or "", d.get("nombre") or "", d.get("rol") or "solicitante", d.get("clave") or ""))
    return jsonify(ok=True, nuevo=nuevo)


@bp.post("/api/usuarios/<id_>")
@exigir("usuarios.gestionar")
def usuarios_editar(id_):
    d = _json()
    quien = seguridad.solicitante_actual()
    _ante_error(lambda: identidad.actualizar_miembro(
        quien.empresa_id, id_, rol=d.get("rol") or None, activo=(bool(d["activo"]) if "activo" in d else None),
        contrasena=d.get("clave") or None, actor_id=quien.usuario_id))
    return jsonify(ok=True)


# ================================================================= configuracion
@bp.get("/api/config")
@exigir("config.ver")
def config_leer():
    guia = open(F_GUIA, encoding="utf-8").read() if os.path.exists(F_GUIA) else ""
    return jsonify(config=config.publica(), guia_marca=guia, ia_lista=agente.configurado(), proveedor=agente.proveedor())


@bp.post("/api/config")
@exigir("config.editar")
def config_guardar():
    d = _json()
    cambios = {}
    if d.get("proveedor") not in (None, "anthropic", "groq"):
        raise Error("Proveedor de IA inválido")
    for k in ("proveedor", "anthropic_api_key", "groq_api_key", "groq_modelo", "exigir_prueba", "bloquear_envio_manual", "revision_automatica", "responsable_email"):
        if k in d:
            cambios[k] = d[k]
    if isinstance(d.get("correo"), dict):
        c = d["correo"]
        permitido = ("activo", "imap_host", "imap_port", "smtp_host", "smtp_port", "usuario", "clave", "carpeta",
                     "remitentes_autorizados", "exigir_autenticacion", "intervalo_min")
        cambios["correo"] = {k: c[k] for k in permitido if k in c}
        if isinstance(cambios["correo"].get("remitentes_autorizados"), str):
            cambios["correo"]["remitentes_autorizados"] = [x.strip() for x in re.split(r"[\n,;]+", cambios["correo"]["remitentes_autorizados"]) if x.strip()]
    config.guardar(cambios)
    if "guia_marca" in d:
        os.makedirs(os.path.dirname(F_GUIA), exist_ok=True)
        with open(F_GUIA, "w", encoding="utf-8") as f:
            f.write(str(d["guia_marca"]))
    return jsonify(ok=True)


@bp.get("/api/correos/apartados")
@exigir("config.ver")
def correos_apartados():
    return jsonify(db.correos_apartados())


# ================================================================= utilidades de campana
def _campana(codigo):
    c = db.obtener(codigo)
    if not c:
        raise Error("Campaña no encontrada", 404)
    return c


def cambiar_estado(codigo, nuevo, usuario="", detalle=""):
    c = _campana(codigo)
    if c["estado"] == nuevo:
        return
    if nuevo not in TRANSICIONES.get(c["estado"], set()):
        raise Error(f"No se puede pasar de {c['estado']} a {nuevo}", 409)
    db.actualizar(codigo, estado=nuevo)
    db.evento(codigo, "estado", f"{c['estado']} → {nuevo}" + (f". {detalle}" if detalle else ""), usuario)


def columnas_de(c):
    return (c.get("contactos") or {}).get("columnas", [])


def rutas_adjuntos(c):
    return [os.path.join(DEPS.UPLOADS, a) for a in c.get("adjuntos", []) if os.path.exists(os.path.join(DEPS.UPLOADS, a))]


def cfg_de(c):
    """Config guardada de la campana (formato de peticion), con valores por defecto y una cuenta elegida."""
    cfg = dict(CFG_DEFECTO)
    cfg.update(c.get("cfg") or {})
    if not cfg.get("cuentas"):
        cfg["cuentas"] = [x["id"] for x in DEPS.leer_cuentas()[:1]]
    return cfg


def cfg_parseada(c, **extra):
    return DEPS.parsear_cfg(dict(cfg_de(c), adjuntos=c.get("adjuntos", []), **extra))


def lista_contactos(c):
    """Contactos del archivo en el mismo formato que arma la pantalla de envio manual."""
    d = c.get("contactos") or {}
    cn, cm, ca = d.get("col_numero"), d.get("col_nombre"), d.get("col_adjunto")
    return [{"numero": f.get(cn, ""), "datos": dict(f, name=f.get(cm, "") if cm else ""), "adjunto": f.get(ca, "") if ca else ""}
            for f in d.get("filas", [])]


def parsear(c, omitir_enviados=True):
    d = c.get("contactos") or {}
    prefijo = re.sub(r"\D", "", str(d.get("prefijo", "")))
    return DEPS.parsear_contactos({"contactos": lista_contactos(c)}, prefijo, omitir_enviados, campana=c["codigo"])


def huella(c):
    """Identifica la version exacta de lo que se aprueba (mensaje, lista, adjuntos y limites)."""
    ver = db.version(c["codigo"], c["version_actual"]) if c["version_actual"] else None
    cfg = {k: v for k, v in cfg_de(c).items() if k != "programado"}
    base = {"m": ver["mensaje"] if ver else "", "a": sorted(c.get("adjuntos", [])), "c": c.get("contactos"), "cfg": cfg}
    return hashlib.sha256(json.dumps(base, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def checklist(c, mensaje=None):
    ver = db.version(c["codigo"], c["version_actual"]) if c["version_actual"] else None
    if mensaje is None:
        mensaje = ver["mensaje"] if ver else ""
    cfgp = cfg_parseada(c)
    ctx = dict(
        mensaje=mensaje, brief=c.get("brief"), correo_texto=c.get("correo_texto"), cfg=cfgp, contactos=c.get("contactos"),
        adjuntos=c.get("adjuntos", []), n_cuentas=len(cfgp["cuentas"]), calentamiento=DEPS.CALENTAMIENTO,
        existe_adjunto=lambda a: os.path.exists(os.path.join(DEPS.UPLOADS, a)),
        resolver_adjuntos=DEPS.resolver_adjuntos_contacto, parsear=lambda datos, cfg: parsear(c),
    )
    return validacion.validar(ctx)


def estimacion(c):
    cfgp = cfg_parseada(c)
    contactos, omitidos = parsear(c) if c.get("contactos") else ([], {})
    dias = validacion.estimar_duracion(len(contactos), cfgp, len(cfgp["cuentas"]), DEPS.CALENTAMIENTO)
    return {"destinatarios": len(contactos), "omitidos": omitidos, "dias": dias,
            "por_dia": validacion.capacidad_diaria_cuenta(cfgp) * max(1, len(cfgp["cuentas"]))}


# ----------------------------------------------------------------- segundo plano
def en_fondo(codigo, texto, fn):
    """Ejecuta fn() en un hilo (las llamadas a la IA tardan). Un error queda en la campana y en su historial."""
    with _lock_tareas:
        if codigo in _tareas:
            raise Error("La IA todavía está trabajando en esta campaña", 409)
        _tareas[codigo] = texto
    db.actualizar(codigo, ultimo_error="")

    def corre():
        try:
            fn()
        except (agente.AgenteError, Error) as e:
            db.actualizar(codigo, ultimo_error=str(e))
            db.evento(codigo, "error", str(e))
        except Exception as e:
            traceback.print_exc()
            db.actualizar(codigo, ultimo_error=f"Error inesperado: {str(e)[:200]}")
            db.evento(codigo, "error", f"Error inesperado: {str(e)[:200]}")
        finally:
            with _lock_tareas:
                _tareas.pop(codigo, None)

    threading.Thread(target=corre, daemon=True).start()


def guia_marca():
    try:
        with open(F_GUIA, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def plantillas_para_agente():
    pl = DEPS.leer_json(DEPS.F_PLANTILLAS, [])
    return [{"nombre": p.get("nombre"), "tipo": p.get("tipo", ""), "mensaje": p.get("mensaje", "")} for p in pl][-8:]


def resultados_previos():
    salida = []
    for c in db.listar(["EN_ANALISIS", "CERRADA"])[:5]:
        m = metricas(c["codigo"])
        ver = db.version(c["codigo"], c["version_aprobada"]) if c["version_aprobada"] else None
        salida.append({"codigo": c["codigo"], "objetivo": (c.get("brief") or {}).get("objetivo", ""),
                       "metricas": m, "manuales": c.get("metricas_manuales"), "mensaje": (ver or {}).get("mensaje", "")[:400]})
    return salida


# ================================================================= PASO 1: correo
def guardar_adjuntos_correo(codigo, adjuntos, usuario=""):
    """Los CSV/Excel son la lista de contactos; el resto (imagenes, PDF) son adjuntos de la campana."""
    c = _campana(codigo)
    ids = list(c.get("adjuntos", []))
    contactos = c.get("contactos")
    for a in adjuntos:
        nombre, datos = a["nombre"], a["datos"]
        if not datos or len(datos) > 25 * 1024 * 1024:
            continue
        ext = os.path.splitext(nombre)[1].lower()
        if ext in (".csv", ".xlsx", ".xlsm", ".txt"):
            try:
                contactos = armar_contactos(nombre, datos, contactos.get("prefijo", "") if contactos else "")
                db.evento(codigo, "contactos", f"Lista recibida: {nombre} ({len(contactos['filas'])} filas)", usuario)
            except Exception as e:
                db.evento(codigo, "error", f"No se pudo leer {nombre}: {e}", usuario)
        else:
            id_ = f"{uuid.uuid4().hex[:8]}_{secure_filename(nombre) or 'archivo'}"
            with open(os.path.join(DEPS.UPLOADS, id_), "wb") as f:
                f.write(datos)
            ids.append(id_)
            db.evento(codigo, "adjunto", f"Adjunto recibido: {nombre}", usuario)
    db.actualizar(codigo, adjuntos=ids, **({"contactos": contactos} if contactos else {}))


def armar_contactos(nombre, datos, prefijo=""):
    columnas, filas = DEPS.leer_tabla(nombre, datos)
    return {
        "archivo": nombre, "columnas": columnas, "filas": filas, "prefijo": prefijo,
        "col_numero": DEPS.detectar(columnas, ["numero", "número", "celular", "phone", "telefono", "teléfono", "movil", "whatsapp"]) or columnas[0],
        "col_nombre": DEPS.detectar(columnas, ["name", "nombre"]),
        "col_adjunto": DEPS.detectar(columnas, ["imagen", "archivo", "adjunto", "pdf", "catalogo", "catálogo"]),
    }


def procesar_correo(info):
    """Un correo llega al buzon. Registra la campana nueva o suma la respuesta a la existente."""
    cfg = config.leer()
    msgid = info.get("msgid") or "sin-id-" + hashlib.sha1(f"{info['remitente']}{info['asunto']}{info['texto'][:200]}".encode()).hexdigest()
    if db.correo_visto(msgid):
        return
    ok, motivo = correo.autorizado(info, cfg["correo"])
    if not ok:
        db.registrar_correo(msgid, None, "apartado", info["remitente"], f"{info['asunto']} [{motivo}]")
        return
    codigo = db.campana_de_msgids(info["en_respuesta_a"] + info["referencias"]) or correo.codigo_en_asunto(info["asunto"])
    c = db.obtener(codigo) if codigo else None
    if c and c["estado"] not in ("CANCELADA", "DESCARTADA", "CERRADA"):
        sello = datetime.now().strftime("%Y-%m-%d %H:%M")
        db.actualizar(codigo, correo_texto=c["correo_texto"] + f"\n\n--- Respuesta de {info['remitente']} ({sello}) ---\n{info['texto']}")
        guardar_adjuntos_correo(codigo, info["adjuntos"])
        db.registrar_correo(msgid, codigo, "respuesta", info["remitente"], info["asunto"])
        db.evento(codigo, "correo", f"Respuesta de {info['remitente']}")
        if c["estado"] == "FALTAN_DATOS":
            reevaluar(codigo)
        return
    codigo = db.crear_campana(asunto=info["asunto"], remitente=info["remitente"],
                              correo_texto=f"Asunto: {info['asunto']}\nDe: {info['remitente']}\n\n{info['texto']}")
    db.registrar_correo(msgid, codigo, "nueva", info["remitente"], info["asunto"])
    db.evento(codigo, "recibida", f"Correo de {info['remitente']}: {info['asunto']}")
    guardar_adjuntos_correo(codigo, info["adjuntos"])
    iniciar_revision(codigo)


def sondear_correo():
    cfg = config.leer()["correo"]
    if not (cfg.get("activo") and cfg.get("usuario") and cfg.get("clave")):
        return 0
    return correo.sondear(cfg, procesar_correo)


def enviar_correo_hilo(c, destino, asunto, cuerpo):
    """Responde en el hilo de la campana y recuerda el Message-ID para reconocer la respuesta."""
    cfg = config.leer()["correo"]
    if not (cfg.get("usuario") and cfg.get("clave") and "@" in (destino or "")):
        return False
    try:
        msgid = correo.enviar(cfg, destino, f"{asunto} [{c['codigo']}]", cuerpo)
        db.registrar_correo(msgid, c["codigo"], "enviado", destino, asunto)
        return True
    except Exception as e:
        db.evento(c["codigo"], "error", f"No se pudo enviar el correo a {destino}: {str(e)[:150]}")
        return False


# ================================================================= PASOS 2 y 3
def fusionar_brief(viejo, nuevo):
    """El brief nuevo completa al viejo; un campo vacio nunca borra uno ya conocido."""
    salida = dict(viejo or {})
    for k, v in nuevo.items():
        if k in ("preguntas", "es_campana"):
            continue
        if isinstance(v, bool):
            salida[k] = v or bool(salida.get(k))
        elif str(v or "").strip():
            salida[k] = v
        else:
            salida.setdefault(k, "")
    return salida


def iniciar_revision(codigo):
    if db.obtener(codigo)["estado"] == "RECIBIDA":
        cambiar_estado(codigo, "EN_REVISION")
    en_fondo(codigo, "Revisando el correo y armando el brief", lambda: _revisar(codigo))


def reevaluar(codigo):
    """Hubo datos nuevos (respuesta, archivo, brief editado): se vuelve a revisar si faltaba algo."""
    c = _campana(codigo)
    if c["estado"] == "FALTAN_DATOS":
        cambiar_estado(codigo, "EN_REVISION")
        en_fondo(codigo, "Revisando la respuesta", lambda: _revisar(codigo))
    elif c["estado"] == "EN_REVISION":
        en_fondo(codigo, "Revisando el correo y armando el brief", lambda: _revisar(codigo))
    elif c["estado"] in EDITABLES:
        revalidar(codigo)


def _revisar(codigo):
    c = _campana(codigo)
    nuevo = agente.extraer_brief(c["correo_texto"], c.get("brief"), columnas_de(c), bool(c.get("contactos")), rutas_adjuntos(c))
    if not nuevo.get("es_campana", True) and not c.get("brief"):
        cambiar_estado(codigo, "DESCARTADA", detalle="El correo no trata de una campaña")
        return
    brief = fusionar_brief(c.get("brief"), nuevo)
    _evaluar_brief(codigo, brief, nuevo.get("preguntas", []))


def _evaluar_brief(codigo, brief, preguntas_ia=()):
    """Con el brief completo sigue la creacion; si no, se piden los datos que faltan (un solo correo)."""
    c = _campana(codigo)
    faltan = validacion.campos_faltantes(brief, bool(c.get("contactos")))
    frases = {p["campo"]: p["pregunta"] for p in preguntas_ia if p.get("pregunta")}
    for f in faltan:
        f["pregunta"] = frases.get(f["campo"], f["pregunta"])
    db.actualizar(codigo, brief=brief, faltantes=faltan)
    if not faltan:
        cambiar_estado(codigo, "EN_CREACION")
        _crear(codigo)
        return
    cambiar_estado(codigo, "FALTAN_DATOS", detalle=", ".join(f["etiqueta"] for f in faltan))
    if not c["pregunta_enviada_en"] and "@" in c["remitente"]:
        cuerpo = ("Hola,\n\nPara continuar con tu campaña necesitamos estos datos:\n\n"
                  + "\n".join(f"{i}) {f['pregunta']}" for i, f in enumerate(faltan, 1))
                  + "\n\nResponde a este correo con todo junto (puedes adjuntar la lista de contactos).\n\nGracias.")
        if enviar_correo_hilo(_campana(codigo), c["remitente"], f"Re: {c['asunto']}", cuerpo):
            db.actualizar(codigo, pregunta_enviada_en=db.ahora())
            db.evento(codigo, "correo", f"Se pidieron {len(faltan)} dato(s) a {c['remitente']}")


def crear_desde_brief(codigo, usuario=""):
    """Paso 3 a pedido (despues de completar el brief a mano o de un error)."""
    c = _campana(codigo)
    if c["estado"] == "EN_REVISION":
        cambiar_estado(codigo, "EN_CREACION", usuario)
    elif c["estado"] != "EN_CREACION":
        raise Error("La campaña no está en el paso de creación")
    en_fondo(codigo, "El agente está redactando la campaña", lambda: _crear(codigo))


def _crear(codigo, feedback=""):
    c = _campana(codigo)
    r = agente.crear_campana(c["brief"], columnas_de(c), guia_marca(), plantillas_para_agente(), resultados_previos(),
                             rutas_adjuntos(c), feedback)
    n = db.nueva_version(codigo, r["recomendada"], r["alternativa"], c.get("adjuntos", []), r["nota"], "ia")
    db.evento(codigo, "version", f"El agente propuso la versión {n}")
    _validar_y_avanzar(codigo)


def _validar_y_avanzar(codigo):
    """Paso 4: si falla el TEXTO vuelve al agente (hasta 2 veces); lo demas lo corrige una persona."""
    for intento in range(MAX_CORRECCIONES_AUTO + 1):
        c = _campana(codigo)
        fallos = validacion.fallos_de_texto(checklist(c))
        if not fallos or intento == MAX_CORRECCIONES_AUTO or not agente.configurado():
            break
        ver = db.version(codigo, c["version_actual"])
        instr = "La validación automática encontró estos problemas, corrígelos:\n" + "\n".join(f"- {f['titulo']}: {f['detalle']}" for f in fallos)
        r = agente.corregir(c["brief"], columnas_de(c), guia_marca(), ver["mensaje"], instr, rutas_adjuntos(c))
        n = db.nueva_version(codigo, r["recomendada"], r["alternativa"], c.get("adjuntos", []), "Corrección automática: " + r["nota"], "ia")
        db.evento(codigo, "version", f"Corrección automática (v{n}) por: " + "; ".join(f["id"] for f in fallos))
    revalidar(codigo)


def revalidar(codigo, usuario=""):
    """Deja la campana en EN_VALIDACION (hay rojos), REVISION_AREA (todo verde, falta que el area la confirme) o
    POR_APROBAR (ya la confirmo el area). Quita una aprobacion que ya no vale."""
    c = _campana(codigo)
    if c["estado"] not in {"EN_CREACION", "EN_VALIDACION", "REVISION_AREA", "POR_APROBAR", "APROBADA", "PROGRAMADA"}:
        return
    verde = validacion.aprobable(checklist(c))
    if c["estado"] == "PROGRAMADA":
        if c["hash_aprobado"] != huella(c) or not verde:
            db.actualizar(codigo, version_aprobada=0, hash_aprobado="", aprobado_por="", aprobado_en="")
            db.evento(codigo, "aprobacion_revocada", "Cambió lo aprobado: hay que aprobar de nuevo", usuario)
            cambiar_estado(codigo, "APROBADA", usuario)
            c = _campana(codigo)
        else:
            return
    if c["estado"] == "APROBADA":
        if c["hash_aprobado"] == huella(c) and verde:
            return
        db.actualizar(codigo, version_aprobada=0, hash_aprobado="", aprobado_por="", aprobado_en="")
        db.evento(codigo, "aprobacion_revocada", "Cambió lo aprobado: hay que aprobar de nuevo", usuario)
        cambiar_estado(codigo, "POR_APROBAR" if verde else "EN_VALIDACION", usuario)
        return
    # Lo que acaba de salir de la IA o de una correccion pasa primero por el area; lo que ya esta con el equipo
    # aprobador se queda ahi mientras siga en verde (si se pone en rojo, al arreglarlo vuelve al area).
    verde_en = "POR_APROBAR" if c["estado"] in EN_APROBACION else "REVISION_AREA"
    destino = verde_en if verde else "EN_VALIDACION"
    if c["estado"] != destino:
        cambiar_estado(codigo, destino, usuario)


# ================================================================= endpoints de campanas
def _resumen(c):
    d = c.get("contactos") or {}
    return {"codigo": c["codigo"], "estado": c["estado"], "asunto": c["asunto"], "remitente": c["remitente"],
            "producto": (c.get("brief") or {}).get("producto", ""), "contactos": len(d.get("filas", [])),
            "creado": c["creado"], "actualizado": c["actualizado"], "pausada": bool(c["pausada"]),
            "tarea": _tareas.get(c["codigo"], ""), "error": c["ultimo_error"]}


@bp.get("/api/campanas")
@exigir("campanas.ver")
def listar():
    return jsonify([_resumen(c) for c in db.listar()])


def _detalle(c):
    u = usuario_actual()
    cod = c["codigo"]
    ver = db.version(cod, c["version_actual"]) if c["version_actual"] else None
    items = checklist(c) if c["estado"] not in ("RECIBIDA", "EN_REVISION", "FALTAN_DATOS", "DESCARTADA") else []
    contactos, _ = parsear(c) if c.get("contactos") else ([], {})
    cfgp = cfg_parseada(c)
    ejemplos = []
    for ct in contactos[:3]:
        txt = DEPS.personalizar((ver or {}).get("mensaje", ""), ct["datos"])
        ejemplos.append({"para": ct["numero"], "texto": txt + (DEPS.LINEA_BAJA if cfgp.get("baja") else "")})
    hay_prueba = c["prueba_hash"] == huella(c) if c["version_actual"] else False
    cfg_app = config.leer()
    d = {k: c[k] for k in ("codigo", "estado", "asunto", "remitente", "correo_texto", "brief", "faltantes", "adjuntos",
                           "version_actual", "version_aprobada", "aprobado_por", "aprobado_en", "rondas_ia", "pausada",
                           "envio_inicio", "envio_fin", "informe", "informe_final", "metricas_manuales", "ultimo_error", "revision_en",
                           "creado", "actualizado")}
    d.update({
        "adjuntos": [{"id": a, "nombre": a.split("_", 1)[-1], "existe": os.path.exists(os.path.join(DEPS.UPLOADS, a))} for a in c.get("adjuntos", [])],
        "contactos": ({k: c["contactos"][k] for k in ("archivo", "columnas", "col_numero", "col_nombre", "col_adjunto", "prefijo")}
                      | {"total": len(c["contactos"]["filas"])}) if c.get("contactos") else None,
        "cfg": cfg_de(c), "cuentas": [{"id": x["id"], "nombre": x["nombre"], "telefono": x.get("telefono", "")} for x in DEPS.leer_cuentas()],
        "version": ver, "versiones": [{k: v[k] for k in ("n", "origen", "nota", "creado")} for v in db.versiones(cod)],
        "checklist": items, "aprobable": validacion.aprobable(items) if items else False,
        "ejemplos": ejemplos, "estimacion": estimacion(c) if c.get("contactos") else None,
        "eventos": db.eventos(cod, 80), "tarea": _tareas.get(cod, ""),
        "prueba_hecha": hay_prueba, "exigir_prueba": bool(cfg_app.get("exigir_prueba")),
        "ronda_restantes": max(0, MAX_RONDAS_IA - c["rondas_ia"]),
        "metricas": metricas(cod) if c["estado"] in ("ENVIANDO", "ENVIADA", "EN_ANALISIS", "CERRADA") or c["envio_inicio"] else None,
        "aprendizajes": db.aprendizajes(codigo=cod), "revision": db.revisiones(cod)[:500],
        "puede": {"aprobar": bool(u and u["solicitante"].puede("campanas.aprobar")),
                  "editar": c["estado"] in EDITABLES and (c["estado"] not in EN_APROBACION or bool(u and u["solicitante"].puede("campanas.aprobar"))),
                  "ia": agente.configurado()},
        "anotaciones": [e for e in db.eventos(cod, 300) if e["tipo"] in TIPOS_ANOTACION],
        "ocupado": DEPS.ocupado(), "envio": DEPS.estado() if DEPS.estado()["campana"] == cod else None,
    })
    return d


@bp.get("/api/campanas/<codigo>")
@exigir("campanas.ver")
def detalle(codigo):
    return jsonify(_detalle(_campana(codigo)))


@bp.post("/api/campanas")
@exigir("campanas.crear")
def nueva():
    """Crea una campana pegando el correo a mano (multipart: asunto, remitente, texto, lista, adjuntos)."""
    f = request.form
    texto = (f.get("texto") or "").strip()
    eml = _leer_eml(request.files.get("correo"))   # opcion 1: el correo completo (.eml), con sus adjuntos
    if eml and not texto:
        texto = (eml["texto"] or "").strip()
    if len(texto) < 10:
        raise Error("Pega el texto del correo o sube el correo completo (.eml)")
    asunto = (f.get("asunto") or "").strip() or (eml or {}).get("asunto", "").strip() or texto.splitlines()[0][:80]
    remitente = (f.get("remitente") or (eml or {}).get("remitente") or usuario_actual()["nombre"]).strip()
    codigo = db.crear_campana(asunto=asunto, remitente=remitente, correo_texto=f"Asunto: {asunto}\nDe: {remitente}\n\n{texto}")
    db.evento(codigo, "recibida", "Registrada a mano (correo pegado)", usuario_actual()["nombre"])
    cfg = dict(CFG_DEFECTO)
    cfg["cuentas"] = [x["id"] for x in DEPS.leer_cuentas()[:1]]
    db.actualizar(codigo, cfg=cfg)
    archivos = [{"nombre": a.filename, "datos": a.read()} for a in request.files.getlist("archivos") if a and a.filename]
    if eml:
        db.evento(codigo, "recibida", f"Correo cargado completo: {len(eml['adjuntos'])} archivo(s) adjunto(s)", usuario_actual()["nombre"])
        archivos = eml["adjuntos"] + archivos
    guardar_adjuntos_correo(codigo, archivos, usuario_actual()["nombre"])
    if f.get("prefijo"):
        c = _campana(codigo)
        if c.get("contactos"):
            c["contactos"]["prefijo"] = re.sub(r"\D", "", f["prefijo"])
            db.actualizar(codigo, contactos=c["contactos"])
    iniciar_revision(codigo)
    return jsonify(ok=True, codigo=codigo)


def _leer_eml(archivo):
    """El correo exportado (.eml) -> {asunto, remitente, texto, adjuntos}. Las firmas con imagenes diminutas no cuentan como adjuntos."""
    if not archivo or not archivo.filename:
        return None
    if not archivo.filename.lower().endswith(".eml"):
        raise Error("El correo debe ser un archivo .eml (en Outlook: arrástralo a una carpeta; en Gmail: ⋮ → Descargar mensaje)")
    try:
        m = correo.parsear(archivo.read(), quitar_citas=False)
    except Exception:
        raise Error("No se pudo leer el archivo .eml")
    adjuntos = [a for a in m["adjuntos"] if not (a["tipo"].startswith("image/") and len(a["datos"]) < 3000)]
    return {"asunto": m["asunto"], "remitente": m["remitente"] or m["nombre"], "texto": m["texto"], "adjuntos": adjuntos}


def _editable(c, estados=None):
    if c["estado"] not in (estados or EDITABLES):
        raise Error(f"No se puede modificar en el estado {c['estado']}", 409)
    if c["estado"] in EN_APROBACION and not usuario_actual()["solicitante"].puede("campanas.aprobar"):
        raise Error("La campaña está con el equipo aprobador. Si hay que cambiar algo, ellos la devuelven al área con anotaciones.", 403)


@bp.post("/api/campanas/<codigo>/respuesta")
@exigir("campanas.crear")
def respuesta(codigo):
    """Una persona pega la respuesta del solicitante (cuando no llega sola por correo)."""
    c = _campana(codigo)
    if c["estado"] not in ("FALTAN_DATOS", "EN_REVISION"):
        raise Error("Esta campaña no está esperando datos", 409)
    texto = (request.form.get("texto") or "").strip()
    archivos = [{"nombre": a.filename, "datos": a.read()} for a in request.files.getlist("archivos") if a and a.filename]
    if not texto and not archivos:
        raise Error("Escribe la respuesta o adjunta algo")
    u = usuario_actual()["nombre"]
    if texto:
        db.actualizar(codigo, correo_texto=c["correo_texto"] + f"\n\n--- Respuesta ({datetime.now():%Y-%m-%d %H:%M}) ---\n{texto}")
    guardar_adjuntos_correo(codigo, archivos, u)
    db.evento(codigo, "respuesta", "Respuesta agregada a mano", u)
    reevaluar(codigo)
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/brief")
@exigir("campanas.crear")
def editar_brief(codigo):
    """Una persona completa o corrige campos del brief (la IA nunca inventa lo que falta)."""
    c = _campana(codigo)
    if c["estado"] not in ("FALTAN_DATOS", "EN_REVISION", "EN_CREACION", "EN_VALIDACION", "REVISION_AREA", "POR_APROBAR", "APROBADA"):
        raise Error("El brief ya no se puede editar", 409)
    d = _json()
    brief = dict(c.get("brief") or {})
    campos = [f[0] for f in validacion.CAMPOS_BRIEF + validacion.CAMPOS_OFERTA] + ["promocion", "condiciones", "tono", "fecha_limite", "resumen"]
    for k in campos:
        if k in d:
            brief[k] = str(d[k]).strip()
    if "hay_oferta" in d:
        brief["hay_oferta"] = bool(d["hay_oferta"])
    u = usuario_actual()["nombre"]
    db.actualizar(codigo, brief=brief)
    db.evento(codigo, "brief", "Brief editado a mano: " + ", ".join(k for k in d if k in campos or k == "hay_oferta"), u)
    if c["estado"] in ("FALTAN_DATOS", "EN_REVISION"):
        faltan = validacion.campos_faltantes(brief, bool(c.get("contactos")))
        db.actualizar(codigo, faltantes=faltan)
        if not faltan:
            if c["estado"] == "FALTAN_DATOS":
                cambiar_estado(codigo, "EN_REVISION", u)
            cambiar_estado(codigo, "EN_CREACION", u)
            en_fondo(codigo, "El agente está redactando la campaña", lambda: _crear(codigo))
    elif c["estado"] in EDITABLES:
        revalidar(codigo, u)
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/contactos")
@exigir("campanas.crear")
def subir_contactos(codigo):
    c = _campana(codigo)
    if c["estado"] not in {"FALTAN_DATOS", "EN_REVISION", "EN_CREACION"} | EDITABLES:
        raise Error("No se pueden cambiar los contactos en este estado", 409)
    a = request.files.get("archivo")
    if not a:
        raise Error("Falta el archivo")
    try:
        datos = armar_contactos(a.filename, a.read(), re.sub(r"\D", "", request.form.get("prefijo", "")))
    except Exception as e:
        raise Error(f"No se pudo leer el archivo: {e}")
    u = usuario_actual()["nombre"]
    db.actualizar(codigo, contactos=datos)
    db.evento(codigo, "contactos", f"Lista cargada: {a.filename} ({len(datos['filas'])} filas)", u)
    if c["estado"] == "FALTAN_DATOS":
        faltan = validacion.campos_faltantes(c.get("brief"), True)
        db.actualizar(codigo, faltantes=faltan)
        if not faltan:
            reevaluar(codigo)
    else:
        revalidar(codigo, u)
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/contactos/columnas")
@exigir("campanas.crear")
def columnas_contactos(codigo):
    c = _campana(codigo)
    d = c.get("contactos")
    if not d:
        raise Error("No hay lista de contactos")
    p = _json()
    for k in ("col_numero", "col_nombre", "col_adjunto"):
        if k in p and (p[k] == "" or p[k] in d["columnas"]):
            d[k] = p[k]
    if "prefijo" in p:
        d["prefijo"] = re.sub(r"\D", "", str(p["prefijo"]))
    if not d["col_numero"]:
        raise Error("Elige la columna del número")
    db.actualizar(codigo, contactos=d)
    revalidar(codigo, usuario_actual()["nombre"])
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/adjuntos")
@exigir("campanas.crear")
def subir_adjuntos(codigo):
    c = _campana(codigo)
    if c["estado"] not in {"FALTAN_DATOS", "EN_REVISION", "EN_CREACION"} | EDITABLES:
        raise Error("No se pueden cambiar los adjuntos en este estado", 409)
    guardar_adjuntos_correo(codigo, [{"nombre": a.filename, "datos": a.read()} for a in request.files.getlist("archivos") if a and a.filename],
                            usuario_actual()["nombre"])
    revalidar(codigo, usuario_actual()["nombre"])
    return jsonify(ok=True)


@bp.delete("/api/campanas/<codigo>/adjuntos/<id_>")
@exigir("campanas.crear")
def quitar_adjunto(codigo, id_):
    c = _campana(codigo)
    _editable(c, EDITABLES | {"EN_CREACION"})
    db.actualizar(codigo, adjuntos=[a for a in c["adjuntos"] if a != id_])
    revalidar(codigo, usuario_actual()["nombre"])
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/revisar")
@exigir("campanas.crear")
def reintentar_revision(codigo):
    c = _campana(codigo)
    if c["estado"] not in ("RECIBIDA", "EN_REVISION", "FALTAN_DATOS"):
        raise Error("La campaña ya pasó la revisión", 409)
    if c["estado"] == "FALTAN_DATOS":
        cambiar_estado(codigo, "EN_REVISION")
    iniciar_revision(codigo)
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/crear")
@exigir("campanas.crear")
def crear(codigo):
    crear_desde_brief(codigo, usuario_actual()["nombre"])
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/cambios")
@exigir("campanas.crear")
def pedir_cambios(codigo):
    """Quien aprueba pide cambios con un comentario: vuelve al agente (maximo 3 rondas)."""
    c = _campana(codigo)
    _editable(c, {"EN_VALIDACION", "REVISION_AREA", "POR_APROBAR", "APROBADA"})
    comentario = (_json().get("comentario") or "").strip()
    if not comentario:
        raise Error("Escribe qué quieres cambiar")
    if c["rondas_ia"] >= MAX_RONDAS_IA:
        raise Error(f"Ya se hicieron {MAX_RONDAS_IA} rondas con la IA: edita el mensaje a mano", 409)
    u = usuario_actual()["nombre"]
    db.actualizar(codigo, rondas_ia=c["rondas_ia"] + 1, version_aprobada=0, hash_aprobado="", aprobado_por="", aprobado_en="")
    db.evento(codigo, "cambios_pedidos", comentario, u)
    cambiar_estado(codigo, "EN_CREACION", u, "Cambios pedidos")

    def trabajo():
        c2 = _campana(codigo)
        ver = db.version(codigo, c2["version_actual"])
        r = agente.corregir(c2["brief"], columnas_de(c2), guia_marca(), ver["mensaje"], comentario, rutas_adjuntos(c2))
        n = db.nueva_version(codigo, r["recomendada"], r["alternativa"], c2.get("adjuntos", []), r["nota"], "ia")
        db.evento(codigo, "version", f"Versión {n} por cambios pedidos")
        _validar_y_avanzar(codigo)
    en_fondo(codigo, "El agente está aplicando tus cambios", trabajo)
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/editar")
@exigir("campanas.crear")
def editar_mensaje(codigo):
    """Edicion manual del mensaje: crea una version nueva, repite la validacion y quita la aprobacion."""
    c = _campana(codigo)
    _editable(c)
    mensaje = (_json().get("mensaje") or "").strip()
    if not mensaje:
        raise Error("El mensaje no puede quedar vacío")
    u = usuario_actual()["nombre"]
    n = db.nueva_version(codigo, mensaje, "", c.get("adjuntos", []), f"Editado a mano por {u}", "manual")
    db.evento(codigo, "edicion_manual", f"Mensaje editado a mano (v{n})", u)
    revalidar(codigo, u)
    return jsonify(ok=True, version=n)


@bp.post("/api/campanas/<codigo>/usar_alternativa")
@exigir("campanas.crear")
def usar_alternativa(codigo):
    c = _campana(codigo)
    _editable(c)
    ver = db.version(codigo, c["version_actual"])
    if not ver or not ver["alternativa"]:
        raise Error("Esta versión no tiene alternativa")
    u = usuario_actual()["nombre"]
    n = db.nueva_version(codigo, ver["alternativa"], ver["mensaje"], c.get("adjuntos", []), f"Alternativa elegida por {u}", "manual")
    db.evento(codigo, "edicion_manual", f"Se eligió la alternativa (v{n})", u)
    revalidar(codigo, u)
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/config")
@exigir("campanas.crear")
def configurar_envio(codigo):
    c = _campana(codigo)
    _editable(c, EDITABLES | {"EN_CREACION"})
    d = _json()
    cfg = cfg_de(c)
    for k in CFG_EDITABLE:
        if k in d and k != "programado":
            cfg[k] = d[k]
    ids = {x["id"] for x in DEPS.leer_cuentas()}
    cfg["cuentas"] = [str(i) for i in cfg.get("cuentas", []) if str(i) in ids] or [x["id"] for x in DEPS.leer_cuentas()[:1]]
    db.actualizar(codigo, cfg=cfg)
    db.evento(codigo, "config", "Ajustes de envío modificados", usuario_actual()["nombre"])
    revalidar(codigo, usuario_actual()["nombre"])
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/validar")
@exigir("campanas.crear")
def validar_ahora(codigo):
    revalidar(codigo, usuario_actual()["nombre"])
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/prueba")
@exigir("campanas.crear")
def prueba(codigo):
    """Paso 5: manda el mensaje (con los datos del primer contacto) al WhatsApp de quien aprueba."""
    c = _campana(codigo)
    _editable(c, {"POR_APROBAR", "EN_VALIDACION", "REVISION_AREA", "APROBADA"})
    if DEPS.ocupado():
        raise Error("Hay un envío en curso; espera a que termine", 409)
    numero = re.sub(r"\D", "", str(_json().get("numero") or ""))
    d = c.get("contactos") or {}
    prefijo = re.sub(r"\D", "", str(d.get("prefijo", "")))
    if prefijo and not numero.startswith(prefijo) and len(numero) <= 10:
        numero = prefijo + numero
    if not 8 <= len(numero) <= 15:
        raise Error("Número de prueba inválido")
    ver = db.version(codigo, c["version_actual"])
    base = (lista_contactos(c) or [{"datos": {}, "adjunto": ""}])[0]
    cfg = cfg_parseada(c, mensaje=ver["mensaje"], campana=codigo)
    cfg["cuentas"] = cfg["cuentas"][:1]
    _pruebas[codigo] = huella(c)
    DEPS.iniciar_trabajo([{"numero": numero, "nombre": base["datos"].get("name", ""), "datos": base["datos"], "adjunto": base["adjunto"]}],
                         cfg, prueba=True)
    db.evento(codigo, "prueba", f"Prueba enviándose a {numero}", usuario_actual()["nombre"])
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/confirmar_area")
@exigir("campanas.crear")
def confirmar_area(codigo):
    """Etapa 1: el area que creo la campana revisa lo que dejo la IA (y lo corrige si hace falta) y la manda a aprobacion."""
    c = _campana(codigo)
    if c["estado"] != "REVISION_AREA":
        raise Error("La campaña no está en revisión del área", 409)
    if not validacion.aprobable(checklist(c)):
        raise Error("Hay reglas en rojo en el checklist: corrígelas antes de enviarla a aprobación", 409)
    nota = (_json().get("nota") or "").strip()
    u = usuario_actual()["nombre"]
    db.evento(codigo, "confirmacion_area", f"Versión {c['version_actual']} revisada y confirmada por el área" + (f". {nota}" if nota else ""), u)
    cambiar_estado(codigo, "POR_APROBAR", u, "Enviada al equipo aprobador")
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/devolver")
@exigir("campanas.aprobar")
def devolver(codigo):
    """Etapa 2: el equipo aprobador la devuelve al area con anotaciones (obligatorias). Quita una aprobacion ya dada."""
    c = _campana(codigo)
    if c["estado"] not in EN_APROBACION:
        raise Error("Solo se puede devolver una campaña que está en aprobación", 409)
    nota = (_json().get("nota") or "").strip()
    if len(nota) < 5:
        raise Error("Escribe qué debe corregir el área (mínimo 5 caracteres)")
    u = usuario_actual()["nombre"]
    if c["estado"] == "APROBADA":
        db.actualizar(codigo, version_aprobada=0, hash_aprobado="", aprobado_por="", aprobado_en="")
        db.evento(codigo, "aprobacion_revocada", "Se devolvió al área: la aprobación ya no vale", u)
    db.evento(codigo, "devolucion", nota, u)
    cambiar_estado(codigo, "REVISION_AREA", u, "Devuelta al área con anotaciones")
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/anotar")
@exigir("campanas.crear")
def anotar(codigo):
    """Una anotacion libre en la campana, visible para todos los que la revisan."""
    c = _campana(codigo)
    texto = (_json().get("texto") or "").strip()
    if len(texto) < 2:
        raise Error("Escribe la anotación")
    if len(texto) > 2000:
        raise Error("La anotación es demasiado larga (máximo 2000 caracteres)")
    db.evento(c["codigo"], "nota", texto, usuario_actual()["nombre"])
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/aprobar")
@exigir("campanas.aprobar")
def aprobar(codigo):
    c = _campana(codigo)
    if c["estado"] != "POR_APROBAR":
        raise Error("La campaña no está lista para aprobar (revisa el checklist)", 409)
    items = checklist(c)
    if not validacion.aprobable(items):
        raise Error("Hay reglas en rojo en el checklist", 409)
    h = huella(c)
    if config.leer().get("exigir_prueba") and c["prueba_hash"] != h:
        raise Error("Antes de aprobar hay que enviar y revisar la prueba de esta versión", 409)
    u = usuario_actual()["nombre"]
    db.actualizar(codigo, version_aprobada=c["version_actual"], hash_aprobado=h, aprobado_por=u, aprobado_en=db.ahora(), pausada=0)
    cambiar_estado(codigo, "APROBADA", u, f"Versión {c['version_actual']} aprobada")
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/rechazar")
@exigir("campanas.aprobar")
def rechazar(codigo):
    c = _campana(codigo)
    if c["estado"] in ("ENVIANDO", "ENVIADA", "EN_ANALISIS", "CERRADA", "CANCELADA", "DESCARTADA"):
        raise Error("Ya no se puede cancelar", 409)
    motivo = (_json().get("motivo") or "").strip()
    cambiar_estado(codigo, "CANCELADA", usuario_actual()["nombre"], motivo)
    DEPS.guardar_cola([], {}, codigo)
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/programar")
@exigir("campanas.aprobar")
def programar(codigo):
    """Despues de aprobar: queda en la cola de envios (una campana a la vez), ahora o en la fecha indicada."""
    c = _campana(codigo)
    if c["estado"] != "APROBADA":
        raise Error("Solo se programa una campaña aprobada", 409)
    if c["hash_aprobado"] != huella(c):
        revalidar(codigo)
        raise Error("Lo aprobado cambió: hay que aprobar de nuevo", 409)
    prog = (_json().get("programado") or "").strip()
    if prog:
        try:
            datetime.fromisoformat(prog)
        except ValueError:
            raise Error("Fecha de programación inválida")
    cfg = cfg_de(c)
    cfg["programado"] = prog
    db.actualizar(codigo, cfg=cfg, proximo_intento=prog, pausada=0, ultimo_error="")
    cambiar_estado(codigo, "PROGRAMADA", usuario_actual()["nombre"], f"Envío {'el ' + prog.replace('T', ' ') if prog else 'lo antes posible'}")
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/desprogramar")
@exigir("campanas.aprobar")
def desprogramar(codigo):
    c = _campana(codigo)
    if c["estado"] != "PROGRAMADA":
        raise Error("La campaña no está programada", 409)
    cambiar_estado(codigo, "APROBADA", usuario_actual()["nombre"], "Se quitó de la cola de envíos")
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/reanudar")
@exigir("campanas.aprobar")
def reanudar(codigo):
    c = _campana(codigo)
    if c["estado"] != "ENVIANDO" or not c["pausada"]:
        raise Error("La campaña no está pausada", 409)
    db.actualizar(codigo, pausada=0, ultimo_error="", proximo_intento="")
    cambiar_estado(codigo, "PROGRAMADA", usuario_actual()["nombre"], "Reanudada tras una pausa")
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/pausar")
@exigir("campanas.aprobar")
def pausar(codigo):
    c = _campana(codigo)
    if c["estado"] != "ENVIANDO":
        raise Error("La campaña no se está enviando", 409)
    if DEPS.estado()["campana"] == codigo and DEPS.ocupado():
        DEPS.detener()
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/resultados")
@exigir("campanas.crear")
def resultados_manuales(codigo):
    """Respuestas, interesados y ventas no se miden en la app: se anotan a mano."""
    c = _campana(codigo)
    d = _json()
    previos = c.get("metricas_manuales") or {}
    for k in ("respuestas", "interesados", "ventas"):
        if k in d:
            try:
                previos[k] = max(0, int(d[k]))
            except (TypeError, ValueError):
                raise Error(f"{k}: debe ser un número")
    if "notas" in d:
        previos["notas"] = str(d["notas"])[:1000]
    db.actualizar(codigo, metricas_manuales=previos)
    db.evento(codigo, "resultados", "Resultados anotados a mano", usuario_actual()["nombre"])
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/analizar")
@exigir("campanas.aprobar")
def analizar_ahora(codigo):
    c = _campana(codigo)
    if c["estado"] not in ("ENVIADA", "EN_ANALISIS"):
        raise Error("La campaña todavía no terminó de enviarse", 409)
    final = bool(_json().get("final"))
    en_fondo(codigo, "Generando el informe", lambda: _analizar(codigo, final))
    return jsonify(ok=True)


@bp.post("/api/campanas/<codigo>/cerrar")
@exigir("campanas.aprobar")
def cerrar(codigo):
    c = _campana(codigo)
    if c["estado"] != "EN_ANALISIS":
        raise Error("Solo se cierra una campaña en análisis", 409)
    for a in db.aprendizajes("pendiente", codigo):
        db.resolver_aprendizaje(a["id"], "descartada")
    cambiar_estado(codigo, "CERRADA", usuario_actual()["nombre"])
    return jsonify(ok=True)


# ================================================================= PASO 6: envio
def iniciar_envio(codigo):
    """Lo llama el planificador: lanza el motor de envio de app.py con lo APROBADO (se verifica la huella)."""
    with _lock_envio:
        c = _campana(codigo)
        if c["estado"] != "PROGRAMADA" or DEPS.ocupado():
            return False
        if not c["hash_aprobado"] or c["hash_aprobado"] != huella(c):
            db.evento(codigo, "error", "Lo aprobado cambió antes del envío: se cancela la programación")
            revalidar(codigo)
            return False
        ver = db.version(codigo, c["version_aprobada"])
        contactos, omitidos = parsear(c, omitir_enviados=True)
        if not contactos:
            cambiar_estado(codigo, "ENVIADA", detalle="No quedaban contactos por enviar")
            db.actualizar(codigo, envio_fin=db.ahora())
            return True
        cfg = cfg_parseada(c, mensaje=ver["mensaje"], campana=codigo, tanda=DEPS.TANDA_INICIAL, programado="")
        db.actualizar(codigo, envio_inicio=c["envio_inicio"] or db.ahora(), proximo_intento="", ultimo_error="")
        cambiar_estado(codigo, "ENVIANDO", detalle=f"{len(contactos)} contactos")
        try:
            DEPS.iniciar_trabajo(contactos, cfg)
        except Exception as e:  # no debe quedar en ENVIANDO sin un envio real (el planificador lo reintentaria sin fin)
            _pausar(codigo, f"No se pudo iniciar el envío: {str(e)[:200]}")
            return False
        return True


def al_terminar_trabajo(campana, prueba, fase, snap):
    """app.py avisa como termino un envio (de prueba o de campana)."""
    if not campana or not db.obtener(campana):
        return
    c = db.obtener(campana)
    if prueba:
        enviado = any(r["estado"] == "ENVIADO" for r in snap["resultados"])
        h = _pruebas.pop(campana, "")
        if enviado and h:
            db.actualizar(campana, prueba_hash=h)
            db.evento(campana, "prueba", "Prueba enviada correctamente")
        else:
            detalle = next((r["detalle"] for r in snap["resultados"] if r["estado"] != "ENVIADO"), snap["error"]) or "sin detalle"
            db.evento(campana, "error", f"La prueba no se pudo enviar: {detalle}")
        return
    if c["estado"] != "ENVIANDO":
        return
    if fase == "finalizado":
        quedan, _ = parsear(c)
        if quedan and any(r["estado"] == "ERROR" for r in snap["resultados"]) and not any(r["estado"] == "ENVIADO" for r in snap["resultados"]):
            _pausar(campana, "Todos los envíos fallaron: " + (snap["error"] or "revisa WhatsApp Web"))
            return
        db.actualizar(campana, envio_fin=db.ahora())
        DEPS.guardar_cola([], {}, campana)
        cambiar_estado(campana, "ENVIADA", detalle=f"{sum(1 for r in snap['resultados'] if r['estado'] == 'ENVIADO')} enviados en esta tanda")
    elif fase == "limite_dia":
        cfg = cfg_de(c)
        hora = cfg["h_ini"] if cfg.get("horario") else "00:05"
        manana = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d") + "T" + hora
        db.actualizar(campana, proximo_intento=manana)
        cambiar_estado(campana, "PROGRAMADA", detalle=f"Límite diario alcanzado: continúa el {manana.replace('T', ' ')}")
    else:  # detenido por una persona, por la pausa de la primera tanda, o error de todas las cuentas
        motivo = snap["error"] or ("Detenida manualmente" if fase == "detenido" else "Error en el envío")
        _pausar(campana, motivo, alerta=snap["pausa_tanda"] or fase == "error")


def _pausar(codigo, motivo, alerta=True):
    db.actualizar(codigo, pausada=1, ultimo_error=motivo)
    db.evento(codigo, "pausa", motivo)
    if alerta:
        c = db.obtener(codigo)
        responsable = config.leer().get("responsable_email") or ""
        if responsable:
            enviar_correo_hilo(c, responsable, f"Campaña pausada: {c['asunto']}", f"La campaña {codigo} se pausó.\n\n{motivo}\n\nEntra a /campanas para reanudarla.")


# ================================================================= PASOS 7 y 8
def metricas(codigo):
    """Lo que la app SI mide, leido del historial de envios (columna Campana)."""
    por_numero = {}
    fechas = []
    cuentas = {}
    for f in DEPS.leer_log():
        if (f.get("Campana") or "") != codigo:
            continue
        n, est = f["NumeroCelular"], f.get("Estado")
        previo = por_numero.get(n)
        if previo != "ENVIADO":  # un numero enviado sigue contando como enviado aunque un reintento falle
            por_numero[n] = est
        if est == "ENVIADO":
            cuentas[f.get("Cuenta") or "1"] = cuentas.get(f.get("Cuenta") or "1", 0) + 1
        try:
            fechas.append(datetime.strptime(f["FechaHora"], "%Y-%m-%d %H:%M:%S"))
        except (ValueError, KeyError):
            pass
    cont = {e: sum(1 for v in por_numero.values() if v == e) for e in ("ENVIADO", "ERROR", "NO_VALIDO", "EXCLUIDO")}
    c = db.obtener(codigo)
    objetivo = len(parsear(c, omitir_enviados=False)[0]) if c and c.get("contactos") else 0
    objetivo = max(objetivo, sum(cont.values()))  # las bajas nuevas salen de la lista y no deben achicar el total
    m = {"destinatarios": objetivo, "enviados": cont["ENVIADO"], "errores": cont["ERROR"],
         "numeros_invalidos": cont["NO_VALIDO"], "bajas_detectadas": cont["EXCLUIDO"],
         "sin_procesar": max(0, objetivo - sum(cont.values())),
         "primer_envio": min(fechas).strftime("%Y-%m-%d %H:%M") if fechas else "",
         "ultimo_envio": max(fechas).strftime("%Y-%m-%d %H:%M") if fechas else "",
         "por_cuenta": cuentas}
    rev = db.revisiones(codigo)
    if rev:  # lectura de los chats (ver revisar_respuestas): entregado/leido salen de los ticks de WhatsApp Web
        m["revision"] = {
            "revisados": len(rev), "ultima_revision": (c or {}).get("revision_en", ""),
            "entregados": sum(r["entrega"] in ("entregado", "leido") for r in rev),
            "leidos": sum(r["entrega"] == "leido" for r in rev),
            "respondieron": sum(bool(r["respondio"]) for r in rev),
            "interesados": sum(bool(r["interesado"]) for r in rev),
            "bajas_en_respuestas": sum(bool(r["baja"]) for r in rev),
            "nota": "Leídos solo cuenta a quienes tienen activadas las confirmaciones de lectura; el resto aparece como entregado.",
        }
    return m


def _linea_revision(m):
    r = m.get("revision")
    if not r:
        return ""
    return (f" Tras revisar {r['revisados']} chats: {r['entregados']} entregados, {r['leidos']} leídos (solo con confirmación de lectura activa), "
            f"{r['respondieron']} respondieron, {r['interesados']} interesados.")


def informe_basico(codigo, m, momento):
    """Informe sin IA (si no hay clave de la API): solo cifras."""
    return (f"## Informe de {codigo} · {momento}\n\n**Qué se envió**\nCampaña a {m['destinatarios']} contactos "
            f"({m['primer_envio'] or '—'} a {m['ultimo_envio'] or '—'}).\n\n**Qué resultó**\n{m['enviados']} enviados, "
            f"{m['bajas_detectadas']} bajas detectadas." + _linea_revision(m) + f"\n\n**Qué falló**\n{m['errores']} con error, {m['numeros_invalidos']} números sin WhatsApp, "
            f"{m['sin_procesar']} sin procesar.\n\n**Qué cambiar**\nSin análisis de IA (configura la clave de la API de Claude). "
            + ("" if m.get("revision") else "Entregados, leídos y respuestas no se han revisado todavía. ") + "Las ventas no se miden en la app.\n")


def _analizar(codigo, final):
    c = _campana(codigo)
    m = metricas(codigo)
    ver = db.version(codigo, c["version_aprobada"] or c["version_actual"]) or {"mensaje": ""}
    momento = "final (48 horas después)" if final else "inicial"
    texto = None
    if agente.configurado():
        try:
            texto = agente.redactar_informe(codigo, c["brief"], ver["mensaje"], m, c.get("metricas_manuales"), momento)
        except agente.AgenteError as e:  # el planificador no debe reintentar sin fin una llamada de pago que falla
            db.evento(codigo, "error", f"La IA no pudo redactar el informe ({e}); se usa el informe básico")
    texto = texto or informe_basico(codigo, m, momento)
    if c["estado"] == "ENVIADA":
        cambiar_estado(codigo, "EN_ANALISIS", detalle="Informe inicial listo")
    db.actualizar(codigo, **({"informe_final": texto} if final else {"informe": texto}))
    db.evento(codigo, "informe", f"Informe {'final' if final else 'inicial'} generado")
    destinos = {c["remitente"], config.leer().get("responsable_email") or ""} - {""}
    for d in destinos:
        enviar_correo_hilo(c, d, f"Informe de campaña: {c['asunto']}", texto)
    if final:
        _proponer_estandar(codigo, m)


def _proponer_estandar(codigo, m):
    """Paso 8: la IA propone, una persona acepta. Nada cambia solo."""
    c = _campana(codigo)
    ver = db.version(codigo, c["version_aprobada"] or c["version_actual"]) or {"mensaje": ""}
    correcciones = [e["detalle"] for e in reversed(db.eventos(codigo, 300)) if e["tipo"] in ("cambios_pedidos", "edicion_manual")]
    if not agente.configurado():
        return
    r = agente.proponer_estandar(c["brief"], ver["mensaje"], m, correcciones)
    funciono = m["enviados"] > 0 and m["errores"] <= max(1, 0.1 * m["destinatarios"])
    if r["plantilla"]["crear"] and funciono and r["plantilla"]["mensaje"].strip():
        db.proponer(codigo, "plantilla", {k: r["plantilla"][k] for k in ("nombre", "tipo", "mensaje")})
    if r["regla"]["crear"] and len(correcciones) >= 2 and r["regla"]["texto"].strip():
        db.proponer(codigo, "regla", {"texto": r["regla"]["texto"]})
    db.evento(codigo, "aprendizaje", "La IA propuso plantilla/regla" if db.aprendizajes("pendiente", codigo) else "Sin propuestas de estandarización")


def _cerrar_si_listo(codigo):
    c = db.obtener(codigo)
    if c and c["estado"] == "EN_ANALISIS" and c["informe_final"] and not db.aprendizajes("pendiente", codigo):
        cambiar_estado(codigo, "CERRADA", detalle="Informe final y propuestas resueltas")


@bp.get("/api/aprendizajes")
@exigir("campanas.ver")
def aprendizajes():
    return jsonify(db.aprendizajes("pendiente"))


@bp.post("/api/aprendizajes/<int:id_>/<accion>")
@exigir("aprendizajes.resolver")
def resolver_aprendizaje(id_, accion):
    if accion not in ("aceptar", "descartar"):
        raise Error("Acción inválida")
    a = next((x for x in db.aprendizajes() if x["id"] == id_), None)
    if not a or a["estado"] != "pendiente":
        raise Error("Propuesta no encontrada", 404)
    if accion == "aceptar":
        if a["tipo"] == "plantilla":
            pl = DEPS.leer_json(DEPS.F_PLANTILLAS, [])
            k = a["contenido"]
            pl = [p for p in pl if p.get("nombre") != k["nombre"]] + [
                {"nombre": k["nombre"], "mensaje": k["mensaje"], "adjuntos": [], "tipo": k["tipo"], "origen": a["codigo"]}]
            DEPS.escribir_json(DEPS.F_PLANTILLAS, sorted(pl, key=lambda p: p["nombre"].lower()))
        else:
            actual = guia_marca()
            if "## Reglas aprendidas" not in actual:
                actual = actual.rstrip() + "\n\n## Reglas aprendidas\n"
            with open(F_GUIA, "w", encoding="utf-8") as f:
                f.write(actual.rstrip() + f"\n- {a['contenido']['texto']} (de {a['codigo']})\n")
    db.resolver_aprendizaje(id_, "aceptada" if accion == "aceptar" else "descartada")
    db.evento(a["codigo"], "aprendizaje", f"{a['tipo'].capitalize()} {'aceptada' if accion == 'aceptar' else 'descartada'}", usuario_actual()["nombre"])
    _cerrar_si_listo(a["codigo"])
    return jsonify(ok=True)


# ================================================================= PASO 7: revision de chats (respuestas y ticks)
RE_INTERES = re.compile(r"\b(s[ií]|me interesa|interesad[oa]|quiero|informaci[oó]n|info|precio|costo|cu[aá]nto|cupo|inscri\w*|detalles|cu[eé]ntame|dime)\b", re.IGNORECASE)


def clasificar_respuestas(textos):
    """(respondio, interesado, baja) a partir de lo que escribio la persona. Todo local: nada sale de esta maquina."""
    baja = any(sender._RE_BAJA.match(t.strip()) for t in textos)
    interesado = (not baja) and any(RE_INTERES.search(t) for t in textos)
    return bool(textos), interesado, baja


def al_revisar_contacto(campana, numero, res):
    """app.py entrega lo leido en el chat de un contacto."""
    textos = res.get("respuestas", [])
    respondio, interesado, baja = clasificar_respuestas(textos)
    db.guardar_revision(campana, numero, res.get("entrega", "desconocido"), respondio, interesado, baja, len(textos),
                        (textos[0] if textos else "")[:500])
    if baja:
        DEPS.excluir_numero(numero)  # pidio BAJA: no se le vuelve a escribir


def al_terminar_revision(campana, fase, snap):
    c = db.obtener(campana)
    if not c:
        return
    db.actualizar(campana, revision_en=db.ahora())
    resumen = f"{snap['hechos']} de {snap['total']} chats revisados"
    db.evento(campana, "revision" if fase == "finalizado" else "error",
              resumen if fase == "finalizado" else f"Revisión de chats {fase}: {snap['error'] or resumen}")
    fin = _fecha(c["envio_fin"])
    toca_final = bool(fin and datetime.now() >= fin + timedelta(hours=HORAS_AVISO))
    if c["estado"] in ("ENVIADA", "EN_ANALISIS") and not c["informe_final"] and not (c["revision_auto"] and toca_final):
        try:  # el informe inicial se rehace con las cifras nuevas (el final lo genera el planificador)
            en_fondo(campana, "Actualizando el informe con la revisión", lambda: _analizar(campana, False))
        except Error:
            pass


def _lanzar_revision(c):
    """Cada contacto se revisa desde la cuenta de WhatsApp que le escribio."""
    ultima = {}
    for f in DEPS.leer_log():
        if (f.get("Campana") or "") == c["codigo"] and f.get("Estado") == "ENVIADO":
            ultima[f["NumeroCelular"]] = f.get("Cuenta") or "1"
    if not ultima:
        raise Error("Esta campaña todavía no tiene mensajes enviados para revisar", 409)
    asignacion = {}
    for numero, cuenta in ultima.items():
        asignacion.setdefault(cuenta, []).append(numero)
    DEPS.iniciar_revision(c["codigo"], asignacion, cfg_de(c).get("navegador", "auto"))
    db.evento(c["codigo"], "revision", f"Revisando {len(ultima)} chats (solo lectura: no se envía nada)")


@bp.post("/api/campanas/<codigo>/revisar_respuestas")
@exigir("campanas.aprobar")
def revisar_respuestas(codigo):
    """Abre los chats de los contactos y lee ticks (entregado/leido) y respuestas. Solo lectura."""
    c = _campana(codigo)
    if c["estado"] not in ("ENVIANDO", "ENVIADA", "EN_ANALISIS", "CERRADA"):
        raise Error("La campaña todavía no se ha enviado", 409)
    if c["estado"] == "ENVIANDO" and not c["pausada"]:
        raise Error("Espera a que termine el envío (o pausa la campaña)", 409)
    if DEPS.ocupado():
        raise Error("Hay otro trabajo en curso en WhatsApp; espera a que termine", 409)
    _lanzar_revision(c)
    return jsonify(ok=True)


# ================================================================= planificador en segundo plano
def tick():
    """Una pasada del planificador: arranca envios debidos, pasa a analisis, recuerda datos pendientes."""
    ahora = datetime.now()
    with _lock_envio:
        if not DEPS.ocupado():
            # La app se reinicio (o el envio murio) con campanas en ENVIANDO: se retoman desde el historial
            for c in db.listar(["ENVIANDO"]):
                if not c["pausada"]:
                    cambiar_estado(c["codigo"], "PROGRAMADA", detalle="Se retoma: no había un envío en marcha")
            debidas = []
            for c in db.listar(["PROGRAMADA"]):
                if c["pausada"]:
                    continue
                # la campana espera a la fecha programada Y al proximo intento (p. ej. manana, tras el limite diario)
                cuando = max((_fecha(x) for x in (c["proximo_intento"], (c.get("cfg") or {}).get("programado", "")) if _fecha(x)), default=None)
                if cuando is None or cuando <= ahora:
                    debidas.append((cuando or datetime.min, c["codigo"]))
            if debidas:
                iniciar_envio(sorted(debidas)[0][1])

    for c in db.listar(["ENVIADA"]):
        if c["codigo"] not in _tareas:
            try:
                en_fondo(c["codigo"], "Generando el informe", lambda cod=c["codigo"]: _analizar(cod, False))
            except Error:
                pass
    for c in db.listar(["EN_ANALISIS"]):
        fin = _fecha(c["envio_fin"]) or ahora
        if not c["informe_final"] and ahora >= fin + timedelta(hours=HORAS_AVISO) and c["codigo"] not in _tareas:
            if config.leer().get("revision_automatica", True) and not c["revision_auto"]:
                if DEPS.ocupado():
                    continue  # espera su turno: la revision necesita el navegador libre
                db.actualizar(c["codigo"], revision_auto=1)  # se intenta una sola vez
                try:
                    _lanzar_revision(c)
                except Exception as e:
                    db.evento(c["codigo"], "error", f"No se pudo revisar los chats: {str(e)[:150]}")
                continue
            if DEPS.ocupado() and DEPS.estado()["campana"] == c["codigo"]:
                continue  # la revision de chats sigue en curso
            try:
                en_fondo(c["codigo"], "Generando el informe final", lambda cod=c["codigo"]: _analizar(cod, True))
            except Error:
                pass
        _cerrar_si_listo(c["codigo"])
    for c in db.listar(["FALTAN_DATOS"]):
        base = _fecha(c["pregunta_enviada_en"]) or _fecha(c["actualizado"])
        if base and not c["aviso_48h"] and ahora >= base + timedelta(hours=HORAS_AVISO):
            db.actualizar(c["codigo"], aviso_48h=1)
            db.evento(c["codigo"], "aviso", f"Pasaron {HORAS_AVISO} horas sin respuesta")
            responsable = config.leer().get("responsable_email") or ""
            if responsable:
                enviar_correo_hilo(c, responsable, f"Sin respuesta: {c['asunto']}",
                                   f"La campaña {c['codigo']} lleva {HORAS_AVISO} horas esperando datos de {c['remitente']}.")


def _fecha(texto):
    try:
        return datetime.fromisoformat(str(texto).strip()) if texto else None
    except ValueError:
        return None


_fondo = {"iniciado": False}


def iniciar_fondo():
    """Arranca el planificador (cada 20 s) y el sondeo del buzon (cada N minutos). Se llama una vez al iniciar la app."""
    if _fondo["iniciado"]:
        return
    _fondo["iniciado"] = True

    def bucle():
        ultimo_correo = 0.0
        while True:
            try:
                tick()
            except Exception:
                traceback.print_exc()
            try:
                intervalo = max(1, int(config.leer()["correo"].get("intervalo_min", 5))) * 60
                if time.time() - ultimo_correo >= intervalo:
                    ultimo_correo = time.time()
                    sondear_correo()
            except Exception as e:
                print("sondeo de correo:", e)
            time.sleep(20)

    threading.Thread(target=bucle, daemon=True, name="campanas").start()
