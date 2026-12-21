"""Cuentas de WhatsApp: numero detectado desde la sesion, estado y administracion."""
import sender
from test_workflow import login, post


def test_telefono_de_wid():
    assert sender.telefono_de_wid('"593985032227:12@c.us"') == "593985032227"
    assert sender.telefono_de_wid("593985032227@c.us") == "593985032227"
    assert sender.telefono_de_wid("") == "" and sender.telefono_de_wid('"abc"') == ""


class _Drv:
    def __init__(self, urls, datos):
        self.urls, self.datos, self.actual = dict(urls), datos, None
        self.switch_to, self.window_handles = self, list(urls)

    def window(self, h):
        self.actual = h

    def new_window(self, _):
        self.actual = "nueva"
        self.urls["nueva"] = ""
        self.window_handles.append("nueva")

    def get(self, url):
        self.urls[self.actual] = url

    @property
    def current_url(self):
        return self.urls[self.actual]

    def execute_script(self, js):
        return self.datos


def test_leer_sesion_estados():
    wa = {"a": "https://web.whatsapp.com/"}
    assert sender.leer_sesion(_Drv({"a": "https://google.com/"}, {})) == {"estado": "sin_whatsapp", "telefono": ""}
    assert sender.leer_sesion(_Drv(wa, {"wid": "", "lista": False, "qr": True})) == {"estado": "esperando_qr", "telefono": ""}
    assert sender.leer_sesion(_Drv(wa, {"wid": '"593999111222:5@c.us"', "lista": True, "qr": False})) == {"estado": "vinculada", "telefono": "593999111222"}
    assert sender.leer_sesion(_Drv(wa, {"wid": "", "lista": False, "qr": False}))["estado"] == "cargando"


def test_asegurar_whatsapp_abre_una_sola_pestana():
    import navegador
    d = _Drv({"a": "https://google.com/"}, {})
    assert navegador.asegurar_whatsapp(d) is True and d.urls["nueva"].startswith("https://web.whatsapp.com")
    assert navegador.asegurar_whatsapp(d) is False                      # ya hay una: no abre otra


def test_api_agregar_renombrar_y_anotar_numero(entorno):
    e = entorno
    login(e)
    c = e.http
    r = c.post("/api/cuentas", json={"nombre": "Ventas 2", "telefono": "+593 99 911-1222"})
    assert r.status_code == 200
    cuentas = c.get("/api/cuentas").get_json()
    nueva = next(x for x in cuentas if x["nombre"] == "Ventas 2")
    assert nueva["telefono"] == "593999111222" and "telefono" in cuentas[0]
    assert c.post(f"/api/cuentas/{nueva['id']}", json={"nombre": "Soporte"}).status_code == 200
    assert c.post(f"/api/cuentas/{nueva['id']}", json={"nombre": "Cuenta 1"}).status_code == 400     # nombre repetido
    assert c.post(f"/api/cuentas/{nueva['id']}", json={"nombre": "  "}).status_code == 400
    assert c.post(f"/api/cuentas/{nueva['id']}", json={"telefono": "593 98 000 1111"}).status_code == 200
    ok = next(x for x in c.get("/api/cuentas").get_json() if x["id"] == nueva["id"])
    assert ok["nombre"] == "Soporte" and ok["telefono"] == "593980001111"
    assert c.post("/api/cuentas/99", json={"nombre": "x"}).status_code == 404


def _preparar_verificacion(e, monkeypatch, datos, abierto=True):
    nav = e.app.navegador
    monkeypatch.setattr(nav, "puerto_activo", lambda puerto=9222: {"Browser": "x"} if abierto else None)
    monkeypatch.setattr(nav, "conectar", lambda *a, **k: (_Drv({"a": "https://web.whatsapp.com/"}, datos), True))
    monkeypatch.setattr(nav, "desconectar", lambda d: None)


def test_verificar_guarda_el_numero_detectado(entorno, monkeypatch):
    e = entorno
    login(e)
    _preparar_verificacion(e, monkeypatch, {"wid": '"593985032227:7@c.us"', "lista": True, "qr": False})
    r = e.http.post("/api/cuentas/1/verificar", json={}).get_json()
    assert r == {"estado": "vinculada", "telefono": "593985032227"}
    assert next(c for c in e.http.get("/api/cuentas").get_json() if c["id"] == "1")["telefono"] == "593985032227"


def test_verificar_esperando_qr_no_guarda_nada(entorno, monkeypatch):
    e = entorno
    login(e)
    _preparar_verificacion(e, monkeypatch, {"wid": "", "lista": False, "qr": True})
    assert e.http.post("/api/cuentas/1/verificar", json={}).get_json()["estado"] == "esperando_qr"
    assert next(c for c in e.http.get("/api/cuentas").get_json() if c["id"] == "1")["telefono"] == ""


def test_verificar_navegador_cerrado_ocupado_y_error(entorno, monkeypatch):
    e = entorno
    login(e)
    _preparar_verificacion(e, monkeypatch, {}, abierto=False)
    assert e.http.post("/api/cuentas/1/verificar", json={}).get_json()["estado"] == "cerrada"
    _preparar_verificacion(e, monkeypatch, {})
    monkeypatch.setattr(e.app, "ocupado", lambda: True)                 # no se toca el navegador durante un envio
    assert e.http.post("/api/cuentas/1/verificar", json={}).status_code == 409
    monkeypatch.setattr(e.app, "ocupado", lambda: False)

    def falla(*a, **k):
        raise RuntimeError("chromedriver no arranca")
    monkeypatch.setattr(e.app.navegador, "conectar", falla)
    r = e.http.post("/api/cuentas/1/verificar", json={}).get_json()
    assert r["estado"] == "error" and "chromedriver" in r["detalle"]
    assert e.app.lock_verificar.acquire(blocking=False)                 # el candado se libera siempre
    e.app.lock_verificar.release()
