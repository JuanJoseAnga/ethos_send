"""Paso 1: buzon de campanas. Lee correos por IMAP (Gmail con clave de aplicacion, o cualquier otro) y
responde por SMTP. La app consulta el buzon desde esta maquina: no hay que exponerla a internet.

Solo se aceptan remitentes autorizados Y verificados (SPF/DKIM/DMARC en las cabeceras del servidor).
"""
import email
import html
import imaplib
import re
import smtplib
from email import policy
from email.message import EmailMessage
from email.utils import make_msgid, parseaddr

RE_CODIGO = re.compile(r"CAMP-\d{4}-\d{3}")
RE_ETIQ = re.compile(r"<[^>]+>")
RE_CITA = re.compile(r"^(on .+ wrote:|el .+ escribi[oó]:|-{2,}\s*(original message|mensaje original)|de:\s.+|from:\s.+)$", re.IGNORECASE)


def _ids(valor):
    return re.findall(r"<[^<>\s]+>", valor or "")


def sin_citas(texto):
    """Quita el historial citado (lineas con > y el 'El lun ... escribio:')."""
    salida = []
    for linea in (texto or "").splitlines():
        s = linea.strip()
        if RE_CITA.match(s) and salida:
            break
        if s.startswith(">"):
            continue
        salida.append(linea)
    return "\n".join(salida).strip()


def _a_texto(parte):
    contenido = parte.get_content()
    if parte.get_content_type() == "text/html":
        contenido = re.sub(r"(?is)<(script|style).*?</\1>", "", contenido)
        contenido = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", contenido)
        contenido = html.unescape(RE_ETIQ.sub("", contenido))
    return contenido


def parsear(raw, quitar_citas=True):
    """bytes de un correo -> dict con remitente, asunto, texto, adjuntos y los Message-ID del hilo.
    `quitar_citas=False` conserva el historial citado (un correo reenviado trae lo importante tras «De:»)."""
    msg = email.message_from_bytes(raw, policy=policy.default)
    nombre, direccion = parseaddr(str(msg.get("From", "")))
    texto, html_txt, adjuntos = "", "", []
    for parte in msg.walk():
        if parte.is_multipart():
            continue
        archivo = parte.get_filename()
        tipo = parte.get_content_type()
        if archivo:
            datos = parte.get_payload(decode=True) or b""
            adjuntos.append({"nombre": archivo, "tipo": tipo, "datos": datos})
        elif tipo == "text/plain" and not texto:
            texto = _a_texto(parte)
        elif tipo == "text/html" and not html_txt:
            html_txt = _a_texto(parte)
    cuerpo = sin_citas(texto or html_txt) if quitar_citas else (texto or html_txt).strip()
    return {
        "msgid": (_ids(str(msg.get("Message-ID", ""))) or [""])[0],
        "en_respuesta_a": _ids(str(msg.get("In-Reply-To", ""))),
        "referencias": _ids(str(msg.get("References", ""))),
        "remitente": direccion.lower(), "nombre": nombre,
        "asunto": str(msg.get("Subject", "")),
        "texto": cuerpo, "adjuntos": adjuntos,
        "autenticacion": " ".join(str(h) for h in msg.get_all("Authentication-Results", [])),
    }


def codigo_en_asunto(asunto):
    m = RE_CODIGO.search(asunto or "")
    return m.group(0) if m else None


def _dominio(d):
    return d.rsplit("@", 1)[-1].lower().strip()


def _alineado(dominio_firma, dominio_from):
    d, f = dominio_firma.lower().strip("; "), dominio_from.lower()
    return d == f or d.endswith("." + f) or f.endswith("." + d)


def verificado(info):
    """True si el servidor de correo confirma que el remitente es quien dice (DMARC, o DKIM/SPF alineados)."""
    res = (info.get("autenticacion") or "").lower()
    if not res:
        return False
    dom = _dominio(info["remitente"])
    if re.search(r"dmarc=pass", res):
        return True
    for m in re.finditer(r"dkim=pass[^;]*?header\.(?:d|i)=@?([^\s;]+)", res):
        if _alineado(m.group(1), dom):
            return True
    for m in re.finditer(r"spf=pass[^;]*?smtp\.mailfrom=([^\s;]+)", res):
        if _alineado(_dominio(m.group(1)), dom):
            return True
    return False


def autorizado(info, cfg_correo):
    """(ok, motivo). Remitente en la lista autorizada y, si se exige, verificado."""
    lista = {a.strip().lower() for a in cfg_correo.get("remitentes_autorizados", []) if a.strip()}
    rem = info.get("remitente", "")
    permitido = rem in lista or any(a.startswith("@") and rem.endswith(a) for a in lista)
    if not permitido:
        return False, "Remitente no autorizado"
    if cfg_correo.get("exigir_autenticacion", True) and not verificado(info):
        return False, "No se pudo verificar el remitente (SPF/DKIM/DMARC)"
    return True, ""


# ----------------------------------------------------------------- IMAP
def sondear(cfg_correo, manejar):
    """Lee los correos no leidos y llama manejar(info) por cada uno. Si manejar no falla, lo marca leido.
    Retorna cuantos proceso. Lanza imaplib.IMAP4.error / OSError si no puede conectar."""
    procesados = 0
    M = imaplib.IMAP4_SSL(cfg_correo["imap_host"], int(cfg_correo.get("imap_port", 993)))
    try:
        M.login(cfg_correo["usuario"], cfg_correo["clave"])
        M.select(cfg_correo.get("carpeta") or "INBOX")
        _, datos = M.search(None, "UNSEEN")
        for num in (datos[0] or b"").split():
            _, partes = M.fetch(num, "(BODY.PEEK[])")
            raw = next((p[1] for p in partes if isinstance(p, tuple)), None)
            if not raw:
                continue
            info = parsear(raw)
            try:
                manejar(info)
            except Exception:
                continue  # se reintenta en el siguiente sondeo
            M.store(num, "+FLAGS", "\\Seen")
            procesados += 1
    finally:
        try:
            M.logout()
        except Exception:
            pass
    return procesados


# ----------------------------------------------------------------- SMTP
def enviar(cfg_correo, destino, asunto, cuerpo, en_respuesta_a=None, referencias=None):
    """Envia un correo de texto. Retorna su Message-ID (para reconocer las respuestas en el mismo hilo)."""
    msg = EmailMessage()
    msg["From"] = cfg_correo["usuario"]
    msg["To"] = destino
    msg["Subject"] = asunto
    msgid = make_msgid(domain=_dominio(cfg_correo["usuario"]) or None)
    msg["Message-ID"] = msgid
    if en_respuesta_a:
        msg["In-Reply-To"] = en_respuesta_a
    if referencias:
        msg["References"] = " ".join(referencias)
    msg.set_content(cuerpo)
    puerto = int(cfg_correo.get("smtp_port", 465))
    if puerto == 465:
        with smtplib.SMTP_SSL(cfg_correo["smtp_host"], puerto, timeout=30) as s:
            s.login(cfg_correo["usuario"], cfg_correo["clave"])
            s.send_message(msg)
    else:
        with smtplib.SMTP(cfg_correo["smtp_host"], puerto, timeout=30) as s:
            s.starttls()
            s.login(cfg_correo["usuario"], cfg_correo["clave"])
            s.send_message(msg)
    return msgid
