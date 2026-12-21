"""Abre (o reutiliza) un navegador Chrome/Edge con depuracion remota y se conecta a el con Selenium.

Ventajas frente a lanzar un Chrome nuevo cada vez:
- Funciona con Edge (no hace falta tener Chrome instalado).
- Si el navegador ya esta abierto con el puerto de depuracion, se reutiliza tal cual:
  la sesion de WhatsApp Web ya esta iniciada y no se vuelve a escanear el QR.
- El navegador no se cierra al terminar el envio.
"""
import json
import os
import subprocess
import sys
import time
from urllib.request import urlopen

from selenium import webdriver

PUERTO = 9222

RUTAS = {
    "chrome": {
        "darwin": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "win32": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        "linux": ["/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"],
    },
    "edge": {
        "darwin": "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "win32": r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        "linux": "/usr/bin/microsoft-edge",
    },
}


# En el contenedor: ETHOS_NAVEGADOR=/usr/bin/chromium y ETHOS_CHROME_FLAGS="--no-sandbox --disable-dev-shm-usage"
NAVEGADOR_FORZADO = os.environ.get("ETHOS_NAVEGADOR", "")
FLAGS_EXTRA = os.environ.get("ETHOS_CHROME_FLAGS", "").split()


def _ruta(nombre):
    if NAVEGADOR_FORZADO and nombre == "chrome":
        return NAVEGADOR_FORZADO if os.path.exists(NAVEGADOR_FORZADO) else None
    plataforma = "darwin" if sys.platform == "darwin" else "win32" if sys.platform.startswith("win") else "linux"
    rutas = RUTAS[nombre][plataforma]
    for ruta in (rutas if isinstance(rutas, list) else [rutas]):
        if os.path.exists(ruta):
            return ruta
    return None


def puerto_activo(puerto=PUERTO):
    try:
        with urlopen(f"http://127.0.0.1:{puerto}/json/version", timeout=1) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def _elegir(preferido):
    """Devuelve (nombre, ruta) del navegador a usar."""
    orden = [preferido] if preferido in RUTAS else (["chrome"] if NAVEGADOR_FORZADO else ["edge", "chrome"])
    for n in orden:
        if _ruta(n):
            return n, _ruta(n)
    raise RuntimeError("No se encontro Chrome ni Edge instalados")


def _lanzar(nombre, ruta, perfil, puerto):
    """Abre un navegador con depuracion remota en `puerto` y su propio perfil (una cuenta de WhatsApp)."""
    subprocess.Popen(
        [ruta, f"--remote-debugging-port={puerto}", f"--user-data-dir={perfil}",
         "--no-first-run", "--no-default-browser-check",
         # varias ventanas a la vez: que el navegador no las "duerma" si quedan tapadas
         "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows",
         "--disable-renderer-backgrounding", *FLAGS_EXTRA, "https://web.whatsapp.com/"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    for _ in range(40):
        if puerto_activo(puerto):
            return
        time.sleep(0.5)
    raise RuntimeError("El navegador no abrio el puerto de depuracion (cierra el que abrio la app e intenta de nuevo)")


def abrir(perfil, preferido="auto", puerto=PUERTO):
    """Abre el navegador de una cuenta (para escanear el QR). Retorna False si ya estaba abierto."""
    if puerto_activo(puerto):
        return False
    nombre, ruta = _elegir(preferido)
    _lanzar(nombre, ruta, perfil, puerto)
    return True


def conectar(perfil, preferido="auto", puerto=PUERTO):
    """Retorna (driver, ya_abierto). `perfil` es la carpeta de datos dedicada (guarda la sesion)."""
    info = puerto_activo(puerto)
    if info:  # ya hay un navegador con depuracion remota: lo reutilizamos
        nombre = "edge" if "Edg/" in info.get("Browser", "") + info.get("User-Agent", "") else "chrome"
        ya_abierto = True
    else:
        nombre, ruta = _elegir(preferido)
        _lanzar(nombre, ruta, perfil, puerto)
        ya_abierto = False

    if nombre == "edge":
        opciones = webdriver.EdgeOptions()
    else:
        opciones = webdriver.ChromeOptions()
    opciones.debugger_address = f"127.0.0.1:{puerto}"
    opciones.set_capability("unhandledPromptBehavior", "accept")
    # Selenium Manager descarga el driver correcto automaticamente; en el contenedor se usa el del sistema (CHROMEDRIVER)
    if nombre == "edge":
        driver = webdriver.Edge(options=opciones)
    elif os.environ.get("CHROMEDRIVER"):
        from selenium.webdriver.chrome.service import Service
        driver = webdriver.Chrome(options=opciones, service=Service(os.environ["CHROMEDRIVER"]))
    else:
        driver = webdriver.Chrome(options=opciones)
    return driver, ya_abierto


def pestana_unica(driver):
    """Deja UNA sola pestana de WhatsApp Web y se pone en ella.

    WhatsApp Web solo funciona en una pestana a la vez: si hay otra abierta, la nueva muestra "WhatsApp esta abierto en otra
    ventana" y las viejas quedan con error. Por eso se reutiliza la que ya existe y se cierran las duplicadas.
    Si no hay ninguna, abre una nueva (una sola vez)."""
    whatsapp = []
    for h in list(driver.window_handles):
        try:
            driver.switch_to.window(h)
            if driver.current_url.startswith("https://web.whatsapp.com"):
                whatsapp.append(h)
        except Exception:
            continue  # pestana caida o cerrada: se ignora
    if not whatsapp:
        driver.switch_to.new_window("tab")
        return
    for h in whatsapp[1:]:
        try:
            driver.switch_to.window(h)
            driver.close()
        except Exception:
            pass
    driver.switch_to.window(whatsapp[0])


def buscar_pestana_whatsapp(driver):
    """Se pone en la primera pestana de WhatsApp Web (no cierra ni abre nada). Devuelve su identificador o None."""
    for h in list(driver.window_handles):
        try:
            driver.switch_to.window(h)
            if driver.current_url.startswith("https://web.whatsapp.com"):
                return h
        except Exception:
            continue
    return None


def asegurar_whatsapp(driver):
    """Si el navegador ya estaba abierto pero sin WhatsApp Web, abre una pestana con WhatsApp (una sola)."""
    if buscar_pestana_whatsapp(driver):
        return False
    driver.switch_to.new_window("tab")
    driver.get("https://web.whatsapp.com/")
    return True


def desconectar(driver):
    """Detiene el driver SIN cerrar el navegador (para conservar la sesion abierta)."""
    try:
        driver.service.stop()
    except Exception:
        pass
