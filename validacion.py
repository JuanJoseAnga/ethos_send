"""Paso 4 del workflow: validacion automatica con reglas fijas en codigo (sin IA).

Cada regla devuelve un item {id, titulo, ok, bloquea, nivel, detalle}:
  - nivel "texto": se arregla reescribiendo el mensaje (vuelve al agente).
  - nivel "datos": contactos, archivos o plazos (lo corrige una persona).
  - bloquea=False es una advertencia: se muestra pero no impide aprobar.
"""
import json
import math
import re
from datetime import date, datetime, timedelta

RE_VAR = re.compile(r"\{\{\s*([^{}|]+?)\s*(?:\|\s*([^{}]*?)\s*)?\}\}")
RE_SPIN = re.compile(r"\{([^{}|]*(?:\|[^{}|]*)+)\}")
RE_NUM = re.compile(r"\d+")
RE_BAJA = re.compile(r"\bbaja\b", re.IGNORECASE)

# Segundos que tarda el envio de un mensaje en WhatsApp Web (abrir chat, escribir, confirmar)
SEG_ENVIO = 10
MAX_LARGO = 900

CAMPOS_BRIEF = [  # (campo, etiqueta, pregunta)
    ("objetivo", "Objetivo", "¿Cuál es el objetivo de la campaña (vender, invitar, informar...)?"),
    ("producto", "Producto, servicio o evento", "¿Qué producto, servicio o evento se promociona?"),
    ("publico", "Público", "¿A qué público va dirigida?"),
    ("llamado_accion", "Llamado a la acción", "¿Cómo debe responder la persona: respondiendo el mensaje, por un link o llamando?"),
    ("fecha_envio", "Fecha de envío o fecha límite", "¿Qué día se debe enviar (o hasta cuándo tiene que estar enviada)?"),
    ("consentimiento", "Origen del consentimiento", "¿Cómo autorizaron estos contactos que les escribamos (formulario web, evento, clientes...)?"),
]
CAMPOS_OFERTA = [
    ("precio", "Precio", "¿Cuál es el precio y, si hay descuento, el precio promocional?"),
    ("vigencia", "Vigencia de la oferta", "¿Hasta qué fecha es válida la oferta?"),
]


# ----------------------------------------------------------------- brief
def campos_faltantes(brief, tiene_contactos):
    """Lista de {campo, etiqueta, pregunta} de lo obligatorio que no esta en el brief."""
    brief = brief or {}
    faltan = []
    requeridos = list(CAMPOS_BRIEF)
    if brief.get("hay_oferta"):
        requeridos += CAMPOS_OFERTA
    for campo, etiqueta, pregunta in requeridos:
        if not str(brief.get(campo, "") or "").strip():
            faltan.append({"campo": campo, "etiqueta": etiqueta, "pregunta": pregunta})
    if not tiene_contactos:
        faltan.append({"campo": "contactos", "etiqueta": "Lista de contactos",
                       "pregunta": "¿Puedes adjuntar la lista de contactos (CSV o Excel con una columna de número)?"})
    return faltan


def fecha_iso(texto):
    """Interpreta 'YYYY-MM-DD' (con o sin hora). None si no es una fecha valida."""
    try:
        return datetime.fromisoformat(str(texto).strip()[:19]).date() if texto else None
    except ValueError:
        return None


# ----------------------------------------------------------------- duracion estimada
def capacidad_diaria_cuenta(cfg):
    """Mensajes por dia que puede mandar UNA cuenta con estos ajustes (promedio, sin calentamiento)."""
    dmin, dmax = float(cfg.get("dmin", 8)), float(cfg.get("dmax", 20))
    larga_cada = int(cfg.get("larga_cada", 0) or 0)
    larga = (float(cfg.get("larga_min", 60)) + float(cfg.get("larga_max", 120))) / 2
    seg_msg = (dmin + dmax) / 2 + SEG_ENVIO + (larga / larga_cada if larga_cada else 0)

    horas = 24.0
    if cfg.get("horario"):
        try:
            ini = datetime.strptime(cfg.get("h_ini", "08:00"), "%H:%M")
            fin = datetime.strptime(cfg.get("h_fin", "20:00"), "%H:%M")
            horas = ((fin - ini).total_seconds() / 3600) % 24 or 24.0
        except ValueError:
            pass
    topes = [horas * 3600 / seg_msg]
    if cfg.get("lim_dia"):
        topes.append(int(cfg["lim_dia"]))
    if cfg.get("lim_hora"):
        topes.append(int(cfg["lim_hora"]) * horas)
    return max(1, int(min(topes)))


def estimar_duracion(n_contactos, cfg, n_cuentas, calentamiento_tope=None):
    """Dias de calendario que tardara el envio. Con calentamiento (cuenta nueva) usa la tabla 20,40,60..."""
    n_cuentas = max(1, n_cuentas)
    cap = capacidad_diaria_cuenta(cfg)
    restantes, dias = n_contactos, 0
    tabla = list(calentamiento_tope or []) if cfg.get("calent") else []
    while restantes > 0 and dias < 3650:
        tope = min(cap, tabla[dias]) if dias < len(tabla) else cap
        restantes -= tope * n_cuentas
        dias += 1
    return max(dias, 1) if n_contactos else 0


def fecha_fin_estimada(inicio, dias):
    return inicio + timedelta(days=max(dias - 1, 0))


# ----------------------------------------------------------------- reglas
def _item(id_, titulo, ok, detalle="", nivel="datos", bloquea=True):
    return {"id": id_, "titulo": titulo, "ok": bool(ok), "detalle": detalle, "nivel": nivel, "bloquea": bloquea}


def variables_del_mensaje(mensaje):
    return [(m.group(1).strip(), (m.group(2) or "").strip()) for m in RE_VAR.finditer(mensaje or "")]


def numeros_permitidos(*textos):
    """Todos los enteros que aparecen en esos textos (el brief y el correo): la lista blanca de cifras."""
    permitidos = set()
    for t in textos:
        for tok in RE_NUM.findall(str(t or "")):
            permitidos.add(int(tok))
    return permitidos


def cifras_inventadas(mensaje, permitidos):
    """Cifras del mensaje que no estan en el brief ni en el correo (se ignora lo que va dentro de {{ }})."""
    limpio = RE_VAR.sub("", mensaje or "")
    return sorted({int(t) for t in RE_NUM.findall(limpio)} - permitidos)


def validar(ctx):
    """ctx: mensaje, brief, correo_texto, cfg, contactos (dict o None), adjuntos, n_cuentas, ahora,
    calentamiento (tabla), existe_adjunto(id), resolver_adjuntos(valor), parsear(contactos, cfg)->(lista, omitidos)."""
    mensaje = (ctx.get("mensaje") or "").strip()
    brief = ctx.get("brief") or {}
    cfg = ctx.get("cfg") or {}
    datos = ctx.get("contactos")
    ahora = ctx.get("ahora") or datetime.now()
    items = []

    # --- texto
    items.append(_item("mensaje", "Hay un mensaje con longitud razonable", 0 < len(mensaje) <= MAX_LARGO,
                       f"{len(mensaje)} caracteres" + (f" (máximo {MAX_LARGO})" if len(mensaje) > MAX_LARGO else ""), "texto"))

    # variables
    columnas = {c.lower() for c in (datos or {}).get("columnas", [])}
    if (datos or {}).get("col_nombre"):
        columnas.add("name")
    sin_valor = sorted({v for v, defecto in variables_del_mensaje(mensaje) if v.lower() not in columnas and not defecto})
    resto = RE_SPIN.sub("", RE_VAR.sub("", mensaje))
    llaves = "{" in resto or "}" in resto
    detalle = []
    if sin_valor:
        detalle.append("Sin columna ni valor por defecto: " + ", ".join("{{%s}}" % v for v in sin_valor))
    if llaves:
        detalle.append("Hay llaves { } sin cerrar o mal escritas")
    items.append(_item("variables", "Cada {{variable}} existe en el archivo o tiene valor por defecto",
                       not sin_valor and not llaves, "; ".join(detalle), "texto"))

    # linea BAJA
    items.append(_item("baja", 'Incluye la línea "responde BAJA"', bool(RE_BAJA.search(mensaje)) or bool(cfg.get("baja")),
                       "Se agrega automáticamente al enviar" if cfg.get("baja") and not RE_BAJA.search(mensaje) else "", "texto"))

    # fidelidad de cifras
    permitidos = numeros_permitidos(json.dumps(brief, ensure_ascii=False), ctx.get("correo_texto"))
    raras = cifras_inventadas(mensaje, permitidos)
    items.append(_item("fidelidad", "Las cifras del mensaje están en el brief o en el correo", not raras,
                       ("Cifras que no aparecen en el brief ni en el correo: " + ", ".join(map(str, raras))) if raras else "", "texto"))

    # --- datos
    tiene = bool(datos and datos.get("filas"))
    contactos, omitidos = ([], {})
    if tiene:
        contactos, omitidos = ctx["parsear"](datos, cfg)
    n = len(contactos)
    quitados = [f"{v} {k.replace('_', ' ')}" for k, v in (omitidos or {}).items() if v]
    items.append(_item("numeros", "Números válidos, sin duplicados ni excluidos", n > 0,
                       (f"{n} contactos por enviar" + (f" (se omiten: {', '.join(quitados)})" if quitados else ""))
                       if tiene else "No hay lista de contactos"))

    faltan_adj = [a for a in ctx.get("adjuntos", []) if not ctx["existe_adjunto"](a)]
    por_contacto = set()
    if tiene and datos.get("col_adjunto"):
        for c in contactos:
            _, faltantes = ctx["resolver_adjuntos"](c.get("adjunto", ""))
            por_contacto.update(faltantes)
    problemas = []
    if faltan_adj:
        problemas.append("Archivos que ya no existen: " + ", ".join(faltan_adj))
    if por_contacto:
        problemas.append("Adjuntos de contactos sin subir: " + ", ".join(sorted(por_contacto)[:8]))
    items.append(_item("adjuntos", "Los adjuntos existen, incluidos los de cada contacto", not problemas, "; ".join(problemas)))

    if not (ctx.get("adjuntos") or (tiene and datos.get("col_adjunto"))) and not mensaje:
        items.append(_item("contenido", "Hay algo que enviar", False, "Sin mensaje ni adjuntos"))

    items.append(_item("cuentas", "Hay al menos una cuenta de WhatsApp elegida", ctx.get("n_cuentas", 0) > 0,
                       f"{ctx.get('n_cuentas', 0)} cuenta(s)"))

    # --- plazos
    fecha_envio = fecha_iso(brief.get("fecha_envio"))
    inicio = fecha_iso(cfg.get("programado")) or max(fecha_envio or ahora.date(), ahora.date())
    items.append(_item("fecha_pasada", "La fecha de envío no está en el pasado",
                       not (fecha_envio and fecha_envio < ahora.date() and not cfg.get("programado")),
                       f"La fecha pedida ({fecha_envio}) ya pasó" if fecha_envio and fecha_envio < ahora.date() else "", bloquea=False))

    dias = estimar_duracion(n, cfg, ctx.get("n_cuentas", 1), ctx.get("calentamiento")) if n else 0
    fin = fecha_fin_estimada(inicio, dias) if dias else None
    capacidad = capacidad_diaria_cuenta(cfg) * max(1, ctx.get("n_cuentas", 1))
    detalle_plazo = f"{n} contactos a ~{capacidad}/día = {dias} día(s); termina hacia el {fin}" if dias else ""
    vence = fecha_iso(brief.get("vigencia")) if brief.get("hay_oferta") else None
    limite = fecha_iso(brief.get("fecha_limite"))
    ok_vence = not (vence and fin and fin > vence)
    items.append(_item("vigencia", "La oferta no habrá vencido cuando termine el envío", ok_vence,
                       f"El envío terminaría el {fin} y la oferta vence el {vence}" if not ok_vence else
                       (f"Vigencia: {vence}" if vence else "No hay oferta con vigencia")))
    ok_cabe = not (limite and fin and fin > limite)
    items.append(_item("plazo", "El envío cabe en el plazo según cuentas y límites", ok_cabe,
                       f"{detalle_plazo}. Fecha límite: {limite}" if not ok_cabe else detalle_plazo))

    return items


def aprobable(items):
    """Se puede aprobar si ninguna regla que bloquea esta en rojo."""
    return all(i["ok"] for i in items if i["bloquea"])


def fallos_de_texto(items):
    return [i for i in items if not i["ok"] and i["nivel"] == "texto"]
