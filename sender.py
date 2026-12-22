"""Logica de envio por WhatsApp Web (Selenium). Usada por app.py."""
import os
import time
from urllib.parse import quote

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

# Selectores basados en atributos (WhatsApp puede cambiarlos; ajustar aqui si fallan)
XPATH_CAJA_MENSAJE = '//footer//div[@contenteditable="true"][@role="textbox"]'
XPATH_POPUP = '//div[@data-animate-modal-popup="true"] | //div[@role="dialog"]'
XPATH_PENDIENTE = '//span[@data-icon="msg-time"]'  # reloj: mensaje aun sin enviar
XPATH_LISTA_CHATS = '//div[@id="pane-side"]'
XPATH_ADJUNTAR = (
    '//footer//*[@data-icon="plus-rounded" or @data-icon="plus" or @data-icon="clip" '
    'or @data-icon="attach-menu-plus"]/ancestor::*[self::button or @role="button"][1]'
)
XPATH_INPUT_MEDIA = '//input[@type="file"][contains(@accept,"image")]'
XPATH_INPUT_DOC = '//input[@type="file"][not(contains(@accept,"image"))]'
XPATH_ENVIAR_ADJUNTO = (
    '//*[@data-icon="wds-ic-send-filled" or @data-icon="send"]'
    '/ancestor::*[self::button or @role="button"][1]'
)

DEBUG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "debug")
EXT_MEDIA = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".mp4", ".mov", ".3gp"}


def esperar_sesion(driver, timeout=300):
    """Abre WhatsApp Web y espera a que la sesion este lista (QR escaneado)."""
    driver.get("https://web.whatsapp.com/")
    WebDriverWait(driver, timeout).until(
        EC.presence_of_element_located((By.XPATH, XPATH_LISTA_CHATS))
    )


def _esperar_sin_pendientes(driver, timeout=90):
    time.sleep(1.5)  # el reloj tarda un instante en aparecer
    WebDriverWait(driver, timeout).until(
        lambda d: not d.find_elements(By.XPATH, XPATH_PENDIENTE)
    )


import re as _re0

# Cuadro temporal mientras WhatsApp abre el chat ("Iniciando chat ... Cancelar"): NO es un error, hay que seguir esperando
_RE_CARGANDO = _re0.compile(r"iniciando chat|starting chat|abriendo chat|opening chat|cargando|loading", _re0.IGNORECASE)


def es_dialogo_de_carga(texto):
    return bool(_RE_CARGANDO.search(texto or ""))


# Unico aviso que significa "ese numero no tiene WhatsApp": "El numero de telefono compartido a traves de la direccion URL
# no es valido" / "Phone number shared via url is invalid". Cualquier otro cuadro (novedades como "Ahora puedes hacer
# llamadas...", avisos de la app) NO dice nada del numero: se cierra y se sigue esperando el chat.
_RE_NUMERO_INVALIDO = _re0.compile(r"no es v[aá]lido|inv[aá]lid|is invalid|not on whatsapp|no est[aá] en whatsapp|n[aã]o est[aá] no whatsapp",
                                   _re0.IGNORECASE)
_RE_BOTON_CERRAR = _re0.compile(r"^(ok|aceptar|entendido|continuar|cerrar|close|got it|continue|ahora no|not now|usar aqu[ií]|use here)$",
                                _re0.IGNORECASE)


# WhatsApp limito la cuenta (antispam): "Tu cuenta esta restringida en los dispositivos vinculados. No puedes iniciar
# nuevos chats en este momento." No es culpa del contacto: hay que dejar de usar esa cuenta.
_RE_RESTRINGIDA = _re0.compile(r"cuenta est[aá] restringida|no puedes iniciar nuevos chats|account is restricted|"
                               r"can.t start new chats|conta est[aá] restrita", _re0.IGNORECASE)
JS_TEXTO_CHAT = "const m=document.querySelector('#main'); return m ? m.innerText.slice(-2000) : '';"


class CuentaRestringida(RuntimeError):
    """WhatsApp no deja iniciar chats nuevos desde esta cuenta."""


def es_cuenta_restringida(texto):
    return bool(_RE_RESTRINGIDA.search(texto or ""))


def _aviso_restriccion(driver):
    try:
        return es_cuenta_restringida(driver.execute_script(JS_TEXTO_CHAT) or "")
    except Exception:
        return False


def es_numero_invalido(texto):
    return bool(_RE_NUMERO_INVALIDO.search(texto or ""))


def _cerrar_aviso(driver, popup):
    """Intenta cerrar un cuadro informativo de WhatsApp Web (boton OK/Entendido/Cerrar..., o Escape)."""
    try:
        for b in popup.find_elements(By.XPATH, './/button | .//*[@role="button"]'):
            if _RE_BOTON_CERRAR.match((b.text or "").strip()):
                _click_js(driver, b)
                return
    except Exception:
        pass
    try:
        driver.switch_to.active_element.send_keys(Keys.ESCAPE)
    except Exception:
        pass


def abrir_chat(driver, numero, texto="", timeout=60):
    """Abre el chat (con texto prellenado). Retorna (estado, detalle, caja)."""
    url = f"https://web.whatsapp.com/send?phone={numero}"
    if texto:
        url += f"&text={quote(texto)}"
    driver.get(url)

    aviso = {"texto": ""}  # ultimo cuadro desconocido que se vio (si el chat nunca carga, se informa como ERROR)

    def caja_o_popup(d):
        cajas = d.find_elements(By.XPATH, XPATH_CAJA_MENSAJE)
        if cajas:
            return ("caja", cajas[0])
        for popup in d.find_elements(By.XPATH, XPATH_POPUP):
            txt = (popup.text or "").strip()
            if not txt or es_dialogo_de_carga(txt):
                continue
            if es_cuenta_restringida(txt):
                return ("restringida", popup)
            if es_numero_invalido(txt):
                return ("popup", popup)
            aviso["texto"] = txt  # aviso informativo: no dice nada del numero
            _cerrar_aviso(d, popup)
        if _aviso_restriccion(d):  # la franja va donde iria la caja de texto, no en un cuadro
            return ("restringida", None)
        return False

    try:
        tipo, elemento = WebDriverWait(driver, timeout).until(caja_o_popup)
    except TimeoutException:
        if aviso["texto"]:
            return "ERROR", "No cargo el chat; aviso de WhatsApp: " + aviso["texto"].replace("\n", " ")[:120], None
        return "ERROR", "No cargo el chat (timeout)", None

    if tipo == "restringida":
        raise CuentaRestringida("WhatsApp restringió esta cuenta: no puede iniciar chats nuevos desde WhatsApp Web. "
                                "Deja de usarla unos días (revisa 'Mostrar detalles' en el teléfono)")
    if tipo == "popup":
        return "NO_VALIDO", elemento.text.strip().replace("\n", " ")[:150], None
    return "OK", "", elemento


def enviar_texto(driver, caja):
    """Envia el texto prellenado en la caja y confirma el envio."""
    try:
        WebDriverWait(driver, 10).until(lambda d: caja.text.strip() != "")
    except TimeoutException:
        raise RuntimeError("El mensaje no se cargo en la caja de texto")
    caja.send_keys(Keys.ENTER)
    try:
        WebDriverWait(driver, 60).until(lambda d: caja.text.strip() == "")
        _esperar_sin_pendientes(driver)
    except TimeoutException:
        raise RuntimeError("No se pudo confirmar el envio del texto (timeout)")


def _click_js(driver, elemento):
    """Click por JavaScript sobre el elemento clickeable mas cercano (boton)."""
    driver.execute_script(
        "const e=arguments[0]; (e.closest('button,[role=button]')||e).click();", elemento
    )


def _volcar_debug(driver, paso):
    """Guarda captura y los iconos visibles para diagnosticar cambios de WhatsApp Web."""
    try:
        os.makedirs(DEBUG_DIR, exist_ok=True)
        marca = time.strftime("%Y%m%d_%H%M%S")
        base = os.path.join(DEBUG_DIR, f"{marca}_{paso}")
        driver.save_screenshot(base + ".png")
        info = driver.execute_script(
            "return {icons:[...document.querySelectorAll('[data-icon]')].map(e=>e.getAttribute('data-icon')),"
            "inputs:[...document.querySelectorAll('input[type=file]')].map(e=>e.getAttribute('accept')),"
            "labels:[...document.querySelectorAll('[aria-label]')].map(e=>e.getAttribute('aria-label')).slice(0,80)}"
        )
        with open(base + ".txt", "w", encoding="utf-8") as f:
            f.write(str(info))
        return os.path.basename(base)
    except Exception:
        return ""


def _abrir_menu_adjuntar(driver):
    """Abre el menu del clip. Prueba varios selectores. Retorna True si encontro el boton."""
    candidatos = [
        XPATH_ADJUNTAR,
        '//footer//*[contains(@data-icon,"plus") or contains(@data-icon,"clip") or contains(@data-icon,"attach")]',
        '//*[@aria-label="Adjuntar" or @aria-label="Attach" or @title="Adjuntar" or @title="Attach"]',
    ]
    fin = time.time() + 20
    while time.time() < fin:
        for xp in candidatos:
            for el in driver.find_elements(By.XPATH, xp):
                try:
                    _click_js(driver, el)
                    return True
                except Exception:
                    continue
        time.sleep(0.5)
    return False


# Intercepta input.click() de los <input type=file>: evita que se abra el dialogo nativo
# (Selenium no puede manejarlo) y deja el input marcado y accesible para send_keys.
JS_INTERCEPTAR = """
if (!window.__waBot) {
  window.__waBot = true;
  const orig = HTMLInputElement.prototype.click;
  HTMLInputElement.prototype.click = function () {
    if (this.type === 'file') {
      this.setAttribute('data-wa-bot', '1');
      if (!this.isConnected) { this.style.display = 'none'; document.body.appendChild(this); }
      return;
    }
    return orig.apply(this, arguments);
  };
}
document.querySelectorAll('input[data-wa-bot]').forEach(i => i.removeAttribute('data-wa-bot'));
"""

TEXTOS_OPCION = {
    True: ["Fotos y videos", "Photos & videos", "Photos and videos"],
    False: ["Documento", "Document"],
}


def _subir_archivo(driver, es_media, ruta, timeout=15):
    """Pulsa la opcion del menu (Fotos y videos / Documento) y entrega el archivo al input."""
    driver.execute_script(JS_INTERCEPTAR)

    # Pulsar la opcion del menu por su texto o aria-label
    condiciones = " or ".join(
        f'@aria-label="{t}" or normalize-space(.)="{t}"' for t in TEXTOS_OPCION[es_media]
    )
    opcion = WebDriverWait(driver, timeout).until(
        lambda d: next((e for e in d.find_elements(By.XPATH, f"//li//*[{condiciones}] | //*[@role='menuitem'][{condiciones}] | //button[{condiciones}]")), False)
    )
    _click_js(driver, opcion)

    def input_listo(d):
        marcados = d.find_elements(By.XPATH, '//input[@type="file"][@data-wa-bot]')
        if marcados:
            return marcados[-1]
        # Respaldo: input ya presente en la pagina (nunca el de sticker: solo image/*)
        for i in d.find_elements(By.XPATH, '//input[@type="file"]'):
            acc = (i.get_attribute("accept") or "").lower()
            if es_media and "video" in acc:
                return i
            if not es_media and "image" not in acc and "video" not in acc:
                return i
        return False

    WebDriverWait(driver, timeout).until(input_listo).send_keys(ruta)


def _clic_enviar(driver, timeout=30):
    """Pulsa el boton enviar de la vista previa; si no lo encuentra, usa ENTER."""
    xp = (
        '//*[contains(@data-icon,"send")]'
        ' | //*[@aria-label="Enviar" or @aria-label="Send"]'
    )

    def hay(d):
        visibles = [e for e in d.find_elements(By.XPATH, xp) if e.is_displayed()]
        return visibles[-1] if visibles else False

    try:
        _click_js(driver, WebDriverWait(driver, timeout).until(hay))
    except TimeoutException:
        driver.switch_to.active_element.send_keys(Keys.ENTER)


def _escribir_pie(driver, texto, timeout=15):
    """Escribe el pie de foto en el campo de la vista previa (soporta emojis y saltos de linea)."""
    def buscar(d):
        cajas = [e for e in d.find_elements(By.XPATH, '//div[@contenteditable="true"][@role="textbox"]') if e.is_displayed()]
        # el campo del pie esta en la vista previa, no dentro del <footer> del chat
        previas = [e for e in cajas if not e.find_elements(By.XPATH, "ancestor::footer")]
        return (previas or cajas or [False])[-1]

    caja = WebDriverWait(driver, timeout).until(buscar)
    lineas = texto.split("\n")
    # WhatsApp pasa al pie el BORRADOR que tuviera el chat (p. ej. el texto de una campana que no llego a salir):
    # se selecciona todo y se reemplaza, para que el pie sea exactamente `texto`.
    driver.execute_script(
        "const el=arguments[0], ls=arguments[1]; el.focus();"
        "document.execCommand('selectAll'); document.execCommand('delete');"
        "ls.forEach((l,i)=>{ if(i>0) document.execCommand('insertLineBreak');"
        " if(l) document.execCommand('insertText', false, l); });",
        caja, lineas,
    )
    if not (caja.text or "").strip():  # respaldo si execCommand no funciono
        caja.click()
        for i, linea in enumerate(lineas):
            caja.send_keys(linea)
            if i < len(lineas) - 1:
                caja.send_keys(Keys.SHIFT + Keys.ENTER)


def enviar_adjunto(driver, ruta, pie=""):
    """Adjunta y envia un archivo (imagen/video como media, el resto como documento).
    Si se indica `pie`, va como texto del propio adjunto."""
    ruta = os.path.abspath(ruta)
    nombre = os.path.basename(ruta)
    es_media = os.path.splitext(ruta)[1].lower() in EXT_MEDIA

    paso = "abrir_menu"
    try:
        if not _abrir_menu_adjuntar(driver):
            raise TimeoutException()
        paso = "buscar_input"
        _subir_archivo(driver, es_media, ruta)
        paso = "vista_previa_enviar"
        time.sleep(1.5)  # deja cargar la vista previa
        if pie:
            paso = "escribir_pie"
            _escribir_pie(driver, pie)
            paso = "vista_previa_enviar"
        _clic_enviar(driver)
        paso = "confirmar_envio"
        _esperar_sin_pendientes(driver, timeout=180)
    except TimeoutException:
        capt = _volcar_debug(driver, paso)
        raise RuntimeError(
            f"Adjunto '{nombre}': fallo en el paso '{paso}' (timeout)" + (f" - ver debug/{capt}" if capt else "")
        )


import re as _re

_RE_BAJA = _re.compile(
    r"^\W*(baja|stop|parar|cancelar|no m[aá]s|no me (escribas|escriban|molestes|molesten)|"
    r"unsubscribe|desuscribir\w*|darme de baja)\W*$",
    _re.IGNORECASE,
)


def _pidio_baja(driver):
    """True si el ultimo mensaje RECIBIDO en el chat pide no recibir mas mensajes."""
    try:
        time.sleep(1.0)  # deja cargar el historial
        entrantes = driver.find_elements(By.XPATH, '//div[contains(@class,"message-in")]')
        if not entrantes:
            return False
        texto = (entrantes[-1].text or "").strip().split("\n")[0]
        return len(texto) <= 40 and bool(_RE_BAJA.match(texto))
    except Exception:
        return False


def _limpiar_caja(caja):
    try:
        caja.send_keys(Keys.CONTROL + "a")
        caja.send_keys(Keys.COMMAND + "a")
        caja.send_keys(Keys.DELETE)
    except Exception:
        pass


def _texto_cargado(driver, caja, timeout=10):
    """Lo que tiene la caja una vez que WhatsApp termino de prellenarla (tarda un instante)."""
    try:
        WebDriverWait(driver, timeout).until(lambda d: (caja.text or "").strip() != "")
    except TimeoutException:
        pass
    return caja.text or ""


def textos_iguales(a, b):
    """Compara lo que hay en la caja con lo que queremos enviar, ignorando espacios, saltos de linea y emojis
    (WhatsApp pinta los emojis como imagenes y el texto de la caja no los trae)."""
    def base(t):
        return "".join(ch for ch in (t or "").lower() if ch.isalnum())
    return base(a) == base(b)


def _vaciar_caja(driver, caja):
    """Borra lo que haya en la caja de texto del chat (incluido un borrador viejo)."""
    try:
        driver.execute_script(
            "const el=arguments[0]; el.focus(); document.execCommand('selectAll'); document.execCommand('delete');", caja)
    except Exception:
        pass
    if (getattr(caja, "text", "") or "").strip():
        _limpiar_caja(caja)


def enviar_contacto(driver, numero, mensaje, rutas_adjuntos, pie_de_foto=True, detectar_baja=True):
    """Envia texto y adjuntos a un numero. Retorna (estado, detalle).

    Si pie_de_foto y hay adjuntos, el texto va como pie del primer adjunto (un solo mensaje).
    """
    usar_pie = bool(pie_de_foto and rutas_adjuntos and mensaje)
    estado, detalle, caja = abrir_chat(driver, numero, "" if usar_pie else mensaje)
    if estado != "OK":
        return estado, detalle

    if detectar_baja and _pidio_baja(driver):
        _limpiar_caja(caja)
        return "EXCLUIDO", "Respondio pidiendo no recibir mas mensajes"

    # WhatsApp guarda un borrador por chat: lo que quedo escrito antes (otro envio que no salio) se mezclaria con este.
    if usar_pie or not mensaje:
        _vaciar_caja(driver, caja)  # el texto va en el pie (o no hay texto): la caja del chat debe quedar vacia
    elif not textos_iguales(_texto_cargado(driver, caja), mensaje):
        _vaciar_caja(driver, caja)  # habia borrador: se borra y se vuelve a cargar el chat solo con nuestro texto
        estado, detalle, caja = abrir_chat(driver, numero, mensaje)
        if estado != "OK":
            return estado, detalle
        if not textos_iguales(_texto_cargado(driver, caja), mensaje):
            _vaciar_caja(driver, caja)
            return "ERROR", "El chat tenia un borrador que no se pudo limpiar; no se envio para no mezclar textos"

    if mensaje and not usar_pie:
        enviar_texto(driver, caja)
    for i, ruta in enumerate(rutas_adjuntos):
        enviar_adjunto(driver, ruta, pie=mensaje if (usar_pie and i == 0) else "")
    return "ENVIADO", ""


# ----------------------------------------------------------------- revision de chats (paso 7)
# Lee el chat ya abierto: estado del ULTIMO mensaje que enviamos (ticks) y lo que la persona respondio despues.
JS_REVISAR = """
const filas = [...document.querySelectorAll('div[class*="message-in"], div[class*="message-out"]')];
let ult = -1;
filas.forEach((f, i) => { if (f.className.includes('message-out')) ult = i; });
if (ult < 0) return {sin_mensaje: true, respuestas: []};
const sal = filas[ult];
const iconos = [...sal.querySelectorAll('[data-icon^="msg-"]')];
const ic = iconos.length ? iconos[iconos.length - 1] : null;
const marca = ic ? ic.closest('[aria-label]') : null;
const resp = filas.slice(ult + 1).filter(f => f.className.includes('message-in')).map(f => (f.innerText || '').trim());
return {icono: ic ? ic.getAttribute('data-icon') : '', aria: marca ? (marca.getAttribute('aria-label') || '') : '', respuestas: resp};
"""

_RE_HORA = _re.compile(r"^\d{1,2}:\d{2}(\s?[ap]\.?\s?m\.?)?$", _re.IGNORECASE)
_RE_HORA_FINAL = _re.compile(r"\s*\d{1,2}:\d{2}(\s?[ap]\.?\s?m\.?)?\s*$", _re.IGNORECASE)
_RE_LEIDO = _re.compile(r"le[ií]d|read|visto|seen", _re.IGNORECASE)
_RE_ENTREGADO = _re.compile(r"entregad|deliver", _re.IGNORECASE)


def estado_entrega(icono, aria):
    """Traduce el icono/etiqueta de ticks de WhatsApp a pendiente | enviado | entregado | leido | desconocido."""
    icono, aria = (icono or "").lower(), aria or ""
    if "dblcheck" in icono:
        return "leido" if ("ack" in icono or _RE_LEIDO.search(aria)) else "entregado"
    if icono == "msg-check":
        return "enviado"
    if icono == "msg-time":
        return "pendiente"
    if _RE_LEIDO.search(aria):
        return "leido"
    if _RE_ENTREGADO.search(aria):
        return "entregado"
    return "desconocido"


def limpiar_respuesta(texto):
    """Quita la hora que WhatsApp pega al final del mensaje (ultima linea)."""
    lineas = [l for l in (texto or "").strip().splitlines() if l.strip()]
    while lineas and _RE_HORA.match(lineas[-1].strip()):
        lineas.pop()
    if lineas:  # a veces la hora queda pegada al final del texto, sin salto de linea
        lineas[-1] = _RE_HORA_FINAL.sub("", lineas[-1]).rstrip()
    return "\n".join(lineas).strip()


def revisar_chat(driver, numero):
    """Abre el chat y devuelve {entrega, respuestas[]}. entrega: sin_mensaje | pendiente | enviado | entregado | leido | desconocido
    | no_valido | error. No escribe nada en el chat."""
    try:
        estado, detalle, _ = abrir_chat(driver, numero, "")
    except CuentaRestringida:  # no puede escribir, pero el chat (ticks y respuestas) se sigue viendo
        estado, detalle = "OK", ""
    if estado == "NO_VALIDO":
        return {"entrega": "no_valido", "respuestas": [], "detalle": detalle}
    if estado != "OK":
        return {"entrega": "error", "respuestas": [], "detalle": detalle}
    try:  # el historial tarda un instante en pintarse
        WebDriverWait(driver, 8).until(lambda d: d.find_elements(
            By.XPATH, '//div[contains(@class,"message-in") or contains(@class,"message-out")]'))
    except TimeoutException:
        return {"entrega": "sin_mensaje", "respuestas": []}
    time.sleep(0.5)
    datos = driver.execute_script(JS_REVISAR) or {}
    if datos.get("sin_mensaje"):
        return {"entrega": "sin_mensaje", "respuestas": []}
    respuestas = [r for r in (limpiar_respuesta(t) for t in datos.get("respuestas", [])) if r]
    return {"entrega": estado_entrega(datos.get("icono"), datos.get("aria")), "respuestas": respuestas,
            "icono": datos.get("icono", ""), "aria": datos.get("aria", "")}


# ----------------------------------------------------------------- sesion de la cuenta (numero vinculado y estado)
JS_SESION = """
const wid = localStorage.getItem('last-wid-md') || localStorage.getItem('last-wid') || '';
return {wid: wid,
        lista: !!document.querySelector('#pane-side'),
        qr: !!document.querySelector('canvas[aria-label], [data-ref], [data-testid="qrcode"]')};
"""
_RE_WID = _re.compile(r"(\d{6,15})(?::\d+)?@")


def telefono_de_wid(wid):
    """'"593999111222:12@c.us"' (lo que guarda WhatsApp Web en localStorage) -> '593999111222'."""
    m = _RE_WID.search(wid or "")
    return m.group(1) if m else ""


def leer_sesion(driver):
    """Mira la pestana de WhatsApp Web de este navegador (sin abrir ni cerrar nada).
    estado: sin_whatsapp | esperando_qr | cargando | vinculada. telefono: el numero vinculado, si se pudo leer."""
    import navegador
    if not navegador.buscar_pestana_whatsapp(driver):
        return {"estado": "sin_whatsapp", "telefono": ""}
    datos = driver.execute_script(JS_SESION) or {}
    telefono = telefono_de_wid(datos.get("wid", ""))
    if datos.get("qr") and not datos.get("lista"):
        return {"estado": "esperando_qr", "telefono": ""}
    if datos.get("lista"):
        return {"estado": "vinculada", "telefono": telefono}
    return {"estado": "cargando", "telefono": telefono}
