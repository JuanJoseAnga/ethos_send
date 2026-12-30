"""Configuracion local (datos/config.json): correo, clave de la API de Claude, aprobacion.

Las claves tambien se pueden dar por variable de entorno (ANTHROPIC_API_KEY, GROQ_API_KEY, CORREO_CLAVE), que tiene prioridad.
El archivo se guarda con permisos 600 (solo tu usuario).
"""
import json
import os
import threading

BASE = os.path.dirname(os.path.abspath(__file__))
RUTA = os.path.join(BASE, "datos", "config.json")
_lock = threading.Lock()

DEFECTO = {
    "proveedor": "groq",              # groq | anthropic (solo por config.json)
    "anthropic_api_key": "",
    "groq_api_key": "",
    "groq_modelo": "openai/gpt-oss-20b",
    "exigir_prueba": True,            # no se puede aprobar sin haber recibido la prueba de esa version
    "bloquear_envio_manual": False,   # True: el envio libre de la pantalla antigua queda deshabilitado
    "revision_automatica": True,      # a las 48 h, antes del informe final, se leen los chats (respuestas y ticks)
    "responsable_email": "",          # recibe los avisos (faltan datos 48 h, informes)
    # Pausas y limites del envio manual de quien NO gestiona el envio (rol operador). El servidor los impone:
    # lo que mande su navegador en estos campos se ignora. Se cambian aqui (datos/config.json), como admin.
    "envio_operador": {
        "delay_min": 8, "delay_max": 20, "larga_cada": 10, "larga_min": 60, "larga_max": 120,
        "lim_hora": 30, "lim_dia": 200, "calentamiento": False, "horario": False, "h_ini": "08:00", "h_fin": "20:00",
    },
    "correo": {
        "activo": False,
        "imap_host": "imap.gmail.com", "imap_port": 993,
        "smtp_host": "smtp.gmail.com", "smtp_port": 465,
        "usuario": "", "clave": "", "carpeta": "INBOX",
        "remitentes_autorizados": [],
        "exigir_autenticacion": True,  # SPF/DKIM/DMARC del correo deben pasar
        "intervalo_min": 5,
    },
}


def _mezclar(base, nuevo):
    salida = dict(base)
    for k, v in (nuevo or {}).items():
        salida[k] = _mezclar(base[k], v) if isinstance(base.get(k), dict) and isinstance(v, dict) else v
    return salida


def leer():
    try:
        with open(RUTA, encoding="utf-8") as f:
            guardado = json.load(f)
    except (OSError, ValueError):
        guardado = {}
    cfg = _mezclar(DEFECTO, guardado)
    if os.environ.get("ANTHROPIC_API_KEY"):
        cfg["anthropic_api_key"] = os.environ["ANTHROPIC_API_KEY"]
    if os.environ.get("GROQ_API_KEY"):
        cfg["groq_api_key"] = os.environ["GROQ_API_KEY"]
    if os.environ.get("CORREO_CLAVE"):
        cfg["correo"]["clave"] = os.environ["CORREO_CLAVE"]
    return cfg


def guardar(cambios):
    """Mezcla `cambios` con lo guardado. Una clave vacia no borra la que ya existe."""
    with _lock:
        try:
            with open(RUTA, encoding="utf-8") as f:
                actual = json.load(f)
        except (OSError, ValueError):
            actual = {}
        cambios = json.loads(json.dumps(cambios))
        for k in ("anthropic_api_key", "groq_api_key"):
            if not cambios.get(k):
                cambios.pop(k, None)
        if isinstance(cambios.get("correo"), dict) and not cambios["correo"].get("clave"):
            cambios["correo"].pop("clave", None)
        nuevo = _mezclar(_mezclar(DEFECTO, actual), cambios)
        os.makedirs(os.path.dirname(RUTA), exist_ok=True)
        with open(RUTA, "w", encoding="utf-8") as f:
            json.dump(nuevo, f, ensure_ascii=False, indent=2)
        try:
            os.chmod(RUTA, 0o600)
        except OSError:
            pass
    return nuevo


def publica():
    """Configuracion para el front: sin claves (solo si estan puestas o no)."""
    c = leer()
    c["anthropic_api_key"] = bool(c["anthropic_api_key"])
    c["groq_api_key"] = bool(c["groq_api_key"])
    c["correo"]["clave"] = bool(c["correo"]["clave"])
    return c
