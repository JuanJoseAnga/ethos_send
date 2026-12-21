"""Proveedor Groq (openai/gpt-oss-20b): mismas respuestas estructuradas que con Claude, sin red."""
import json

import pytest

import agente
from conftest import ClienteGroqFalso

IMG = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"}}


@pytest.fixture
def groq(entorno, monkeypatch):
    entorno.config.guardar({"proveedor": "groq"})

    def usar(cliente):
        monkeypatch.setattr(agente, "CLIENTE", cliente)
        return cliente
    return usar


def test_extraer_brief_y_crear_con_groq(entorno, groq):
    c = groq(ClienteGroqFalso())
    brief = agente.extraer_brief("Curso de IA a $60", None, ["numero", "name"], True)
    assert brief["producto"] == "Curso de IA"
    r = agente.crear_campana(brief, ["numero", "name"], "", [], [])
    assert "BAJA" in r["recomendada"]
    primera = c.llamadas[0]
    assert primera["model"] == "openai/gpt-oss-20b"
    assert primera["response_format"]["type"] == "json_schema" and primera["response_format"]["json_schema"]["strict"] is True
    assert primera["messages"][0]["role"] == "system" and primera["messages"][1]["role"] == "user"
    assert primera["reasoning_effort"] == "medium" and "max_completion_tokens" in primera


def test_groq_respaldo_json_object(entorno, groq):
    c = groq(ClienteGroqFalso(rechaza_schema=True))
    brief = agente.extraer_brief("Curso de IA", None, [], False)
    assert brief["es_campana"] is True
    assert [x["response_format"]["type"] for x in c.llamadas] == ["json_schema", "json_object"]
    assert "esquema" in c.llamadas[1]["messages"][0]["content"]


def test_groq_no_ve_imagenes_y_lo_avisa(entorno, groq):
    c = groq(ClienteGroqFalso())
    agente.llamar("sistema", [IMG, {"type": "text", "text": "hola"}], agente.ESQ_BRIEF)
    usuario = c.llamadas[0]["messages"][1]["content"]
    assert "hola" in usuario and "1 adjunto" in usuario and "NO puedes ver" in usuario


def test_groq_respuesta_incompleta_o_cortada(entorno, groq):
    groq(ClienteGroqFalso(contenido=json.dumps({"es_campana": True})))
    with pytest.raises(agente.AgenteError, match="incompleta"):
        agente.extraer_brief("x", None, [], False)
    groq(ClienteGroqFalso(contenido="no es json"))
    with pytest.raises(agente.AgenteError, match="JSON"):
        agente.extraer_brief("x", None, [], False)
    groq(ClienteGroqFalso(finish="length"))
    with pytest.raises(agente.AgenteError, match="cortó"):
        agente.extraer_brief("x", None, [], False)


def test_sin_clave_dice_cual_falta(entorno, monkeypatch):
    monkeypatch.setattr(agente, "CLIENTE", None)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    entorno.config.guardar({"proveedor": "groq"})
    assert not agente.configurado()
    with pytest.raises(agente.AgenteError, match="Groq"):
        agente.cliente()
    entorno.config.guardar({"groq_api_key": "gsk_x"})
    assert agente.configurado()
    entorno.config.guardar({"proveedor": "anthropic"})
    assert not agente.configurado()          # la clave de Groq no sirve para Claude


def test_workflow_completo_con_groq(entorno, monkeypatch):
    """Todo el flujo (brief -> mensaje -> checklist) funciona igual con Groq como proveedor."""
    from test_workflow import login, nueva, estado
    entorno.config.guardar({"proveedor": "groq"})
    cliente = ClienteGroqFalso()
    monkeypatch.setattr(agente, "CLIENTE", cliente)
    login(entorno)
    codigo = nueva(entorno)
    assert estado(entorno, codigo)["estado"] == "POR_APROBAR"
    assert all("response_format" in x for x in cliente.llamadas)


def test_config_guarda_proveedor_sin_exponer_clave(entorno):
    from test_workflow import login, post
    login(entorno)
    assert post(entorno, "/api/config", {"proveedor": "groq", "groq_api_key": "gsk_secreta"}).status_code == 200
    r = entorno.http.get("/api/config").get_json()
    assert r["proveedor"] == "groq" and r["config"]["groq_api_key"] is True and "gsk_secreta" not in json.dumps(r)
    assert post(entorno, "/api/config", {"proveedor": "otro"}).status_code == 400


def test_groq_es_el_proveedor_por_defecto(tmp_path, monkeypatch):
    import config
    monkeypatch.setattr(config, "RUTA", str(tmp_path / "config.json"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert agente.proveedor() == "groq"
