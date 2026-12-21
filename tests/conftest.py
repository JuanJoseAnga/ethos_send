"""Fixtures: todo corre sobre una carpeta temporal (nunca toca datos/, uploads/ ni el historial reales)."""
import json
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class Bloque:
    def __init__(self, texto):
        self.type, self.text = "text", texto


class Resp:
    def __init__(self, datos):
        self.content = [Bloque(json.dumps(datos, ensure_ascii=False))]
        self.stop_reason = "end_turn"


class ClienteFalso:
    """Imita anthropic.Anthropic: responde segun el esquema pedido. Guarda las llamadas para revisarlas."""

    def __init__(self):
        self.llamadas = []
        self.brief = {
            "es_campana": True, "resumen": "Curso de IA", "objetivo": "vender", "producto": "Curso de IA",
            "publico": "Interesados de la web", "llamado_accion": "responder al mensaje", "fecha_envio": "2999-12-28",
            "fecha_limite": "", "hay_oferta": True, "precio": "$80, promo $60", "promocion": "$60 hasta el 5 de enero",
            "vigencia": "2999-12-30", "condiciones": "", "consentimiento": "pidieron información en la web",
            "tono": "", "preguntas": [],
        }
        self.mensaje = ("{Hola|Buenas} {{name|cliente}} 👋\nEl 15 de enero empieza nuestro curso de IA. "
                        "Hasta el 5 de enero pagas *$60* en lugar de $80.\n¿Te guardo un cupo? Responde SÍ.\n\n"
                        "Si no deseas recibir más mensajes, responde BAJA.")
        self.finales = []   # respuestas sucesivas para "recomendada" (si queda vacia, usa self.mensaje)
        self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(create=self._crear))
        self.messages = types.SimpleNamespace(create=self._crear)

    def _crear(self, **kw):
        self.llamadas.append(kw)
        return Resp(self.responder(kw["output_config"]["format"]["schema"]["properties"]))

    def responder(self, props):
        if "es_campana" in props:
            return self.brief
        if "propuestas" in props:
            return {"propuestas": [{"enfoque": "directo", "mensaje": self.mensaje}]}
        if "revisiones" in props:
            return {"revisiones": [{"indice": 0, "puntajes": dict(fidelidad=5, claridad=5, marca=5, formato=5, imagen=5), "problemas": []}]}
        if "recomendada" in props:
            return self.finales.pop(0) if self.finales else {"recomendada": self.mensaje, "alternativa": "Alternativa " + self.mensaje, "nota": "Se priorizó el descuento."}
        if "que_se_envio" in props:
            return {"que_se_envio": "Se envió el curso.", "que_resulto": "Todo bien.", "que_fallo": "Nada.", "que_cambiar": "Probar otra hora."}
        if "plantilla" in props:
            return {"plantilla": {"crear": True, "nombre": "Curso con descuento", "tipo": "promocion", "mensaje": "Hola {{name|cliente}}, [PRECIO]"},
                    "regla": {"crear": True, "texto": "Siempre mencionar el cupo limitado."}}
        raise AssertionError("esquema desconocido")


class ClienteGroqFalso(ClienteFalso):
    """Imita groq.Groq: chat.completions.create(...). Puede rechazar el json_schema como un modelo que no lo soporta."""

    def __init__(self, rechaza_schema=False, contenido=None, finish="stop"):
        super().__init__()
        self.rechaza_schema, self.contenido, self.finish = rechaza_schema, contenido, finish
        self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=self._groq))

    def _groq(self, **kw):
        self.llamadas.append(kw)
        formato = kw["response_format"]
        if formato["type"] == "json_schema":
            if self.rechaza_schema:
                class BadRequestError(Exception):
                    pass
                raise BadRequestError("json_schema no soportado")
            props = formato["json_schema"]["schema"]["properties"]
        else:  # json_object: el esquema viene en el prompt
            marca = kw["messages"][0]["content"]
            props = json.loads(marca[marca.index("{", marca.index("esquema:")):])["properties"]
        texto = self.contenido if self.contenido is not None else json.dumps(self.responder(props), ensure_ascii=False)
        msg = types.SimpleNamespace(content=texto)
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg, finish_reason=self.finish)])


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    import agente
    import app as app_mod
    import campanas
    import config
    import db

    datos = tmp_path / "datos"
    uploads = tmp_path / "uploads"
    (datos / "colas").mkdir(parents=True)
    uploads.mkdir()
    monkeypatch.setattr(db, "RUTA", str(datos / "campanas.db"))
    monkeypatch.setattr(config, "RUTA", str(datos / "config.json"))
    monkeypatch.setattr(campanas, "F_GUIA", str(datos / "guia_marca.md"))
    for nombre, valor in {"UPLOADS": str(uploads), "DATOS": str(datos), "D_COLAS": str(datos / "colas"),
                          "F_COLA": str(datos / "cola.json"), "F_PLANTILLAS": str(datos / "plantillas.json"),
                          "F_OPTOUT": str(datos / "excluidos.txt"), "F_CUENTAS": str(datos / "cuentas.json"),
                          "LOG": str(tmp_path / "resultados.csv"), "REPORTES": str(tmp_path / "reportes")}.items():
        monkeypatch.setattr(app_mod, nombre, valor)
    monkeypatch.setattr(app_mod._Deps, "UPLOADS", str(uploads))
    monkeypatch.setattr(app_mod._Deps, "REPORTES", str(tmp_path / "reportes"))
    monkeypatch.setattr(app_mod._Deps, "F_PLANTILLAS", str(datos / "plantillas.json"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    config.guardar({"proveedor": "anthropic"})  # los tests base usan el cliente falso tipo Claude
    cliente = ClienteFalso()
    monkeypatch.setattr(agente, "CLIENTE", cliente)
    # el envio real (Selenium) se reemplaza por un registro de llamadas
    lanzados = []
    monkeypatch.setattr(app_mod._Deps, "iniciar_trabajo", staticmethod(lambda c, cfg, prueba=False: lanzados.append((c, cfg, prueba))))
    monkeypatch.setattr(app_mod._Deps, "ocupado", staticmethod(lambda: False))
    # identidad: base de control y claves en la carpeta temporal, argon2 barato
    from identidad import config as id_config, control as id_control, servicio as id_servicio
    ajustes = id_config.Ajustes(ruta_control=datos / "control.db", ruta_claves=datos / "jwt", ruta_db_defecto=datos / "campanas.db",
                                argon2_time_cost=1, argon2_memory_cost=64, argon2_parallelism=1)
    id_config.fijar(ajustes)
    id_control._instancias.clear()
    id_servicio._senuelo.clear()
    id_servicio.preparar(ajustes)
    app_mod.app.config["TESTING"] = True
    http = app_mod.app.test_client()
    yield types.SimpleNamespace(app=app_mod, campanas=campanas, db=db, config=config, cliente=cliente, http=http,
                                lanzados=lanzados, tmp=tmp_path, uploads=uploads, identidad=id_servicio)
    id_config.fijar(None)
    id_control._instancias.clear()
