"""Atajo de terminal para crear usuarios que solo envían (./servicio.sh operador)."""
import pytest

from identidad import cli, control
from identidad import servicio as id_servicio

CLAVE = "clave-del-operador-1"


def _miembros():
    ficha = control.obtener().ficha_por_slug("ethk")
    return {m["email"]: m for m in id_servicio.listar_miembros(ficha.id)}


def _teclado(monkeypatch, respuestas):
    entradas = iter(respuestas)
    monkeypatch.setattr("builtins.input", lambda _texto="": next(entradas))
    monkeypatch.setattr(cli.getpass, "getpass", lambda _texto="": CLAVE)   # sin eco: nunca pasa por input()


def test_crea_operador_preguntando_lo_que_falta(entorno, monkeypatch, capsys):
    _teclado(monkeypatch, ["Doris@Local.com", "Doris Paz"])
    cli.main(["crear-operador"])
    m = _miembros()["doris@local.com"]
    assert m["rol"] == "operador" and m["nombre"] == "Doris Paz"
    salida = capsys.readouterr().out
    assert "Enviar mensajes" in salida and CLAVE not in salida
    r = entorno.http.post("/api/v1/auth/login", json={"email": "doris@local.com", "password": CLAVE, "empresa": "ethk"})
    assert r.status_code == 200


def test_no_baja_de_rol_a_alguien_que_ya_existe(entorno, monkeypatch):
    ficha = control.obtener().ficha_por_slug("ethk")
    id_servicio.crear_usuario_con_membresia(ficha.id, "ana@local.com", "Ana", "admin", CLAVE)
    _teclado(monkeypatch, [])
    with pytest.raises(SystemExit) as fin:
        cli.main(["crear-operador", "--email", "ana@local.com", "--nombre", "Ana"])
    assert "admin" in str(fin.value)
    assert _miembros()["ana@local.com"]["rol"] == "admin"
