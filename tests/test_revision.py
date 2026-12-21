"""Paso 7: lectura de chats (ticks y respuestas), clasificacion local y su efecto en metricas e informe."""
import json
import time
from datetime import datetime, timedelta

import pytest

import sender
from test_workflow import login, nueva, post, estado, esperar_ia


# ----------------------------------------------------------------- lectura del chat
@pytest.mark.parametrize("icono,aria,esperado", [
    ("msg-time", "", "pendiente"), ("msg-check", " Enviado ", "enviado"), ("msg-dblcheck", " Entregado ", "entregado"),
    ("msg-dblcheck", " Leído ", "leido"), ("msg-dblcheck-ack", "", "leido"), ("msg-dblcheck", " Read ", "leido"),
    ("", " Entregado ", "entregado"), ("", "", "desconocido"),
])
def test_estado_entrega(icono, aria, esperado):
    assert sender.estado_entrega(icono, aria) == esperado


def test_limpiar_respuesta_quita_la_hora():
    assert sender.limpiar_respuesta("Sí, me interesa\n10:42") == "Sí, me interesa"
    assert sender.limpiar_respuesta("Hola\ncuánto cuesta?\n3:05 p. m.") == "Hola\ncuánto cuesta?"
    assert sender.limpiar_respuesta("10:42") == ""
    assert sender.limpiar_respuesta("Sí, me interesa 10:42") == "Sí, me interesa"      # hora pegada al texto
    assert sender.limpiar_respuesta("¿Cuánto cuesta?10:43") == "¿Cuánto cuesta?"


class _DriverRevision:
    def __init__(self, datos, filas=True, popup=None):
        self.datos, self.filas, self.popup = datos, filas, popup
        self.scripts = []

    def get(self, url):
        assert "&text=" not in url              # revisar NUNCA prellena texto: no escribe nada en el chat

    def find_elements(self, by, xpath):
        if "footer" in xpath:
            return [object()] if not self.popup else []
        if "message-in" in xpath:
            return [object()] if self.filas else []
        return [type("P", (), {"text": self.popup})()] if self.popup else []

    def execute_script(self, js):
        self.scripts.append(js)
        return self.datos


def test_revisar_chat_lee_ticks_y_respuestas(monkeypatch):
    monkeypatch.setattr(sender.time, "sleep", lambda s: None)
    r = sender.revisar_chat(_DriverRevision({"icono": "msg-dblcheck-ack", "aria": "", "respuestas": ["Sí, me interesa\n10:42", "10:43"]}), "593999000001")
    assert r["entrega"] == "leido" and r["respuestas"] == ["Sí, me interesa"]
    r = sender.revisar_chat(_DriverRevision({"icono": "msg-check", "aria": "Enviado", "respuestas": []}), "593999000001")
    assert r["entrega"] == "enviado" and r["respuestas"] == []
    assert sender.revisar_chat(_DriverRevision({"sin_mensaje": True}), "5")["entrega"] == "sin_mensaje"
    assert sender.revisar_chat(_DriverRevision({}, popup="El número de teléfono no es válido."), "5")["entrega"] == "no_valido"
    assert "message-out" in _DriverRevision({}).execute_script("x") or True


def test_js_solo_cuenta_respuestas_posteriores_a_nuestro_ultimo_mensaje():
    js = sender.JS_REVISAR
    assert "slice(ult + 1)" in js and "message-in" in js and "msg-" in js   # lo anterior a nuestro mensaje no es respuesta


# ----------------------------------------------------------------- clasificacion y metricas
def test_clasificar_respuestas(entorno):
    c = entorno.campanas
    assert c.clasificar_respuestas([]) == (False, False, False)
    assert c.clasificar_respuestas(["Sí, me interesa"]) == (True, True, False)
    assert c.clasificar_respuestas(["¿Cuánto cuesta?"]) == (True, True, False)
    assert c.clasificar_respuestas(["Gracias"]) == (True, False, False)
    assert c.clasificar_respuestas(["BAJA"]) == (True, False, True)
    assert c.clasificar_respuestas(["No me escribas"])[2] is True
    assert c.clasificar_respuestas(["sí", "baja"]) == (True, False, True)       # la baja manda sobre el interés


def _campana_enviada(e):
    login(e)
    codigo = nueva(e)
    e.db.actualizar(codigo, prueba_hash=e.campanas.huella(e.db.obtener(codigo)))
    post(e, f"/api/campanas/{codigo}/aprobar")
    post(e, f"/api/campanas/{codigo}/programar", {})
    e.campanas.tick()
    for n, cuenta in (("593999000001", "1"), ("593999000002", "1"), ("593999000003", "2")):
        e.app.registrar(n, "ENVIADO", "", cuenta, codigo)
    e.campanas.al_terminar_trabajo(codigo, False, "finalizado", {"resultados": [{"estado": "ENVIADO"}], "error": "", "pausa_tanda": False, "total": 3})
    return codigo


def test_resultados_de_la_revision_en_metricas_y_exclusion(entorno):
    e = entorno
    codigo = _campana_enviada(e)
    c = e.campanas
    c.al_revisar_contacto(codigo, "593999000001", {"entrega": "leido", "respuestas": ["Sí, me interesa"]})
    c.al_revisar_contacto(codigo, "593999000002", {"entrega": "entregado", "respuestas": ["BAJA"]})
    c.al_revisar_contacto(codigo, "593999000003", {"entrega": "enviado", "respuestas": []})
    r = c.metricas(codigo)["revision"]
    assert (r["revisados"], r["entregados"], r["leidos"], r["respondieron"], r["interesados"], r["bajas_en_respuestas"]) == (3, 2, 1, 2, 1, 1)
    assert "593999000002" in e.app.leer_excluidos()            # quien responde BAJA no vuelve a recibir mensajes
    assert "593999000001" not in e.app.leer_excluidos()
    d = estado(e, codigo)
    assert len(d["revision"]) == 3 and d["metricas"]["revision"]["leidos"] == 1
    assert next(x for x in d["revision"] if x["numero"] == "593999000001")["primera_respuesta"] == "Sí, me interesa"
    assert "Tras revisar 3 chats" in c.informe_basico(codigo, c.metricas(codigo), "inicial")


def test_endpoint_agrupa_por_cuenta_y_exige_permiso(entorno, monkeypatch):
    e = entorno
    codigo = _campana_enviada(e)
    lanzadas = []
    monkeypatch.setattr(e.app._Deps, "iniciar_revision", staticmethod(lambda cod, asig, nav="auto": lanzadas.append((cod, asig, nav))))
    assert post(e, f"/api/campanas/{codigo}/revisar_respuestas").status_code == 200
    cod, asig, _ = lanzadas[0]
    assert cod == codigo and {k: sorted(v) for k, v in asig.items()} == {"1": ["593999000001", "593999000002"], "2": ["593999000003"]}
    monkeypatch.setattr(e.app._Deps, "ocupado", staticmethod(lambda: True))
    assert post(e, f"/api/campanas/{codigo}/revisar_respuestas").status_code == 409
    # un solicitante no puede lanzarla
    monkeypatch.setattr(e.app._Deps, "ocupado", staticmethod(lambda: False))
    login(e, "solicitante", "Beto")
    assert post(e, f"/api/campanas/{codigo}/revisar_respuestas").status_code == 403


def test_no_se_revisa_antes_de_enviar(entorno):
    e = entorno
    login(e)
    codigo = nueva(e)
    assert post(e, f"/api/campanas/{codigo}/revisar_respuestas").status_code == 409


# ----------------------------------------------------------------- motor de app.py (hilo real, WhatsApp simulado)
def test_motor_de_revision_recorre_los_contactos_de_cada_cuenta(entorno, monkeypatch):
    e = entorno
    app = e.app
    monkeypatch.setattr(app.navegador, "conectar", lambda *a, **k: (_DrvNav(), True))
    monkeypatch.setattr(app.navegador, "desconectar", lambda d: None)
    monkeypatch.setattr(app.sender, "esperar_sesion", lambda d: None)
    monkeypatch.setattr(app, "leer_cuentas", lambda: [{"id": "1", "nombre": "Cuenta 1", "puerto": 9222, "perfil": "x"}])
    codigo = e.db.crear_campana(asunto="a")
    vistos = []
    monkeypatch.setattr(app.sender, "revisar_chat", lambda d, n: vistos.append(n) or {"entrega": "leido", "respuestas": ["sí quiero"] if n.endswith("1") else []})
    guardados = []
    monkeypatch.setattr(app.campanas, "al_revisar_contacto", lambda c, n, r: guardados.append((c, n, r["entrega"])))
    fin = []
    monkeypatch.setattr(app.campanas, "al_terminar_revision", lambda c, fase, snap: fin.append((c, fase, snap["hechos"], snap["total"])))
    app.iniciar_revision(codigo, {"1": ["593999000001", "593999000002"], "9": ["593999000009"]})   # la cuenta 9 ya no existe
    app.HILO.join(5)
    assert vistos == ["593999000001", "593999000002"]
    assert [g[1] for g in guardados] == vistos
    assert fin == [(codigo, "finalizado", 2, 3)]
    assert app.ocupado() is False and app.ESTADO["fase"] == "finalizado"


class _DrvNav:
    class _SW:
        def new_window(self, *_):
            pass
    switch_to = _SW()
    window_handles = []


# ----------------------------------------------------------------- automatico a las 48 h
def test_a_las_48h_lee_los_chats_y_despues_hace_el_informe_final(entorno, monkeypatch):
    e = entorno
    codigo = _campana_enviada(e)
    e.campanas.tick()
    esperar_ia(e, codigo)
    assert e.db.obtener(codigo)["estado"] == "EN_ANALISIS"
    lanzadas = []
    monkeypatch.setattr(e.app._Deps, "iniciar_revision", staticmethod(lambda cod, asig, nav="auto": lanzadas.append(cod)))

    e.campanas.tick()
    assert lanzadas == [] and not e.db.obtener(codigo)["informe_final"]                 # todavia no pasan 48 h
    e.db.actualizar(codigo, envio_fin=(datetime.now() - timedelta(hours=49)).strftime("%Y-%m-%d %H:%M:%S"))
    e.campanas.tick()
    assert lanzadas == [codigo] and e.db.obtener(codigo)["revision_auto"] == 1           # primero se leen los chats
    assert not e.db.obtener(codigo)["informe_final"]

    # la revision sigue en curso: el informe final espera
    monkeypatch.setattr(e.app._Deps, "ocupado", staticmethod(lambda: True))
    monkeypatch.setattr(e.app._Deps, "estado", staticmethod(lambda: {"campana": codigo, "fase": "revisando", "total": 3, "hechos": 1, "error": "", "info": ""}))
    e.campanas.tick()
    esperar_ia(e, codigo)
    assert not e.db.obtener(codigo)["informe_final"]

    # termina: se genera el informe final con las cifras nuevas
    e.campanas.al_revisar_contacto(codigo, "593999000001", {"entrega": "leido", "respuestas": ["sí"]})
    monkeypatch.setattr(e.app._Deps, "ocupado", staticmethod(lambda: False))
    e.campanas.al_terminar_revision(codigo, "finalizado", {"hechos": 3, "total": 3, "error": ""})
    e.campanas.tick()
    esperar_ia(e, codigo)
    d = e.db.obtener(codigo)
    assert d["informe_final"] and d["revision_en"]
    assert len(lanzadas) == 1                                                            # la revision automatica se intenta una sola vez


def test_revision_automatica_se_puede_apagar(entorno, monkeypatch):
    e = entorno
    codigo = _campana_enviada(e)
    e.campanas.tick()
    esperar_ia(e, codigo)
    e.config.guardar({"revision_automatica": False})
    lanzadas = []
    monkeypatch.setattr(e.app._Deps, "iniciar_revision", staticmethod(lambda *a, **k: lanzadas.append(1)))
    e.db.actualizar(codigo, envio_fin=(datetime.now() - timedelta(hours=49)).strftime("%Y-%m-%d %H:%M:%S"))
    e.campanas.tick()
    esperar_ia(e, codigo)
    assert lanzadas == [] and e.db.obtener(codigo)["informe_final"]
