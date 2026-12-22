"""Identidad: login, refresco con rotación, bloqueo, puerta global y permisos.

Autónomo: monta una app Flask mínima con el blueprint de identidad sobre una
carpeta temporal y argon2 barato (los parámetros reales se prueban en producción).
"""
import os
import sys
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from flask import Flask, jsonify

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from identidad import config, control, rutas, seguridad, servicio, testigos  # noqa: E402
from identidad.errores import SolicitudInvalida  # noqa: E402

CLAVE = "una-frase-bastante-larga"


@pytest.fixture
def idn(tmp_path):
    a = config.Ajustes(
        ruta_control=tmp_path / "control.db", ruta_claves=tmp_path / "jwt", ruta_db_defecto=tmp_path / "e.db",
        argon2_time_cost=1, argon2_memory_cost=64, argon2_parallelism=1,
    )
    config.fijar(a)
    control._instancias.clear()
    servicio._senuelo.clear()
    servicio.preparar(a)
    ficha = control.obtener(a).ficha_por_slug("ethk")

    app = Flask(__name__)
    app.register_blueprint(rutas.bp)
    seguridad.instalar(app)

    @app.get("/api/privado")
    def privado():
        return jsonify(ok=True)

    @app.get("/api/aprobar")
    @seguridad.exigir("campanas.aprobar")
    def aprobar():
        return jsonify(ok=True)

    yield type("I", (), {"a": a, "ficha": ficha, "http": app.test_client(), "tmp": tmp_path})
    config.fijar(None)
    control._instancias.clear()


def usuario(idn, email="ana@local.com", rol="admin", clave=CLAVE, empresa=None):
    return servicio.crear_usuario_con_membresia(empresa or idn.ficha.id, email, "Ana", rol, clave)


def entrar(idn, email="ana@local.com", clave=CLAVE):
    return idn.http.post("/api/v1/auth/login", json={"email": email, "password": clave})


def bearer(r):
    return {"Authorization": "Bearer " + r.get_json()["access_token"]}


def test_login_perfil_y_permisos(idn):
    usuario(idn, rol="aprobador")
    r = entrar(idn)
    assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"
    d = r.get_json()
    assert d["token_type"] == "Bearer" and d["expira_en"] == 900 and d["empresa"]["slug"] == "ethk"
    claims = jwt.decode(d["access_token"], options={"verify_signature": False})
    assert claims["rol"] == "aprobador" and claims["tenant_slug"] == "ethk" and "permisos" not in claims
    yo = idn.http.get("/api/v1/auth/yo", headers=bearer(r)).get_json()
    assert yo["email"] == "ana@local.com" and "campanas.aprobar" in yo["permisos"] and "usuarios.gestionar" not in yo["permisos"]


def test_mismo_error_para_todos_los_fallos(idn):
    usuario(idn)
    cuerpos = [
        entrar(idn, email="nadie@local.com"),
        entrar(idn, clave="incorrecta-incorrecta"),
    ]
    assert {r.status_code for r in cuerpos} == {401}
    assert len({r.get_data() for r in cuerpos}) == 1


def test_senuelo_es_un_hash_valido(idn):
    entrar(idn, email="nadie@local.com")
    (hash_falso,) = servicio._senuelo.values()
    assert hash_falso.startswith("$argon2id$")


def test_bloqueo_por_intentos_se_conserva(idn):
    usuario(idn)
    for _ in range(5):
        assert entrar(idn, clave="mala-mala-mala-mala").status_code == 401
    r = entrar(idn)           # ya con la contraseña correcta
    assert r.status_code == 423
    assert servicio.desbloquear_usuario("ana@local.com")
    assert entrar(idn).status_code == 200


def test_refresco_rota_y_el_reuso_revoca_la_familia(idn):
    usuario(idn)
    s1 = entrar(idn).get_json()
    r2 = idn.http.post("/api/v1/auth/refresh", json={"refresh_token": s1["refresh_token"]})
    assert r2.status_code == 200
    s2 = r2.get_json()
    assert s2["refresh_token"] != s1["refresh_token"]
    # el viejo vuelve a presentarse: reúso -> cae toda la familia, también el nuevo
    assert idn.http.post("/api/v1/auth/refresh", json={"refresh_token": s1["refresh_token"]}).status_code == 401
    assert idn.http.post("/api/v1/auth/refresh", json={"refresh_token": s2["refresh_token"]}).status_code == 401


def test_logout_cierra_la_familia(idn):
    usuario(idn)
    s = entrar(idn).get_json()
    assert idn.http.post("/api/v1/auth/logout", json={"refresh_token": s["refresh_token"]}).status_code == 204
    assert idn.http.post("/api/v1/auth/refresh", json={"refresh_token": s["refresh_token"]}).status_code == 401


def test_puerta_global(idn):
    usuario(idn, rol="solicitante")
    assert idn.http.get("/api/privado").status_code == 401
    assert idn.http.get("/api/privado", headers={"Authorization": "Bearer basura"}).status_code == 401
    r = entrar(idn)
    assert idn.http.get("/api/privado", headers=bearer(r)).status_code == 200
    assert idn.http.get("/api/aprobar", headers=bearer(r)).status_code == 403     # solicitante no aprueba
    assert idn.http.get("/api/v1/publico/marca?empresa=ethk").status_code == 200   # público
    assert idn.http.get("/api/health/live").status_code == 200


def test_testigos_ajenos_o_vencidos_no_pasan(idn):
    usuario(idn)
    a = idn.a
    quien = testigos.verificar(entrar(idn).get_json()["access_token"], a)
    base = {"iss": a.jwt_issuer, "aud": a.jwt_audience, "sub": quien.usuario_id, "tenant_id": quien.empresa_id,
            "tenant_slug": "ethk", "rol": "admin", "habilitacion": "interno"}
    ahora = datetime.now(timezone.utc)
    vencido = jwt.encode({**base, "iat": ahora - timedelta(hours=1), "exp": ahora - timedelta(minutes=1)}, config.claves(a)[0], algorithm="RS256")
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    otra = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    ajeno = jwt.encode({**base, "iat": ahora, "exp": ahora + timedelta(minutes=5)}, otra, algorithm="RS256")
    sin_firma = jwt.encode({**base, "iat": ahora, "exp": ahora + timedelta(minutes=5)}, None, algorithm="none")
    for t in (vencido, ajeno, sin_firma):
        assert idn.http.get("/api/privado", headers={"Authorization": "Bearer " + t}).status_code == 401


def test_politica_de_contrasena_y_correo(idn):
    with pytest.raises(SolicitudInvalida):
        usuario(idn, clave="corta")
    with pytest.raises(SolicitudInvalida):
        usuario(idn, email="no-es-correo")
    with pytest.raises(SolicitudInvalida):
        usuario(idn, rol="superman")


def test_una_sola_empresa_ignora_campo_subdominio_y_cambio(idn):
    uid, _ = usuario(idn)
    otra_id, _ = servicio.crear_empresa("otra", "Otra", str(idn.tmp / "o.db"))
    servicio.crear_usuario_con_membresia(otra_id, "ana@local.com", "Ana", "solicitante", "otra-clave-distinta-1")
    # ni el campo `empresa` ni el subdominio eligen empresa: siempre la única (ethk)
    r = idn.http.post("/api/v1/auth/login", json={"email": "ana@local.com", "password": CLAVE, "empresa": "otra"},
                      headers={"Host": "otra.ethk.ec"})
    s = r.get_json()
    assert r.status_code == 200 and s["empresa"]["slug"] == "ethk" and s["rol"] == "admin"
    # el refresh tampoco cambia de empresa
    cambio = idn.http.post("/api/v1/auth/refresh", json={"refresh_token": s["refresh_token"], "empresa_id": otra_id}).get_json()
    assert cambio["empresa"]["slug"] == "ethk" and cambio["rol"] == "admin"
    assert idn.http.get("/api/v1/publico/marca?empresa=otra").get_json()["empresa"] == "ethk"


def test_administrar_miembros(idn):
    admin, _ = usuario(idn)
    beto, _ = usuario(idn, email="beto@local.com", rol="solicitante")
    with pytest.raises(SolicitudInvalida):   # nadie se quita su propio admin
        servicio.actualizar_miembro(idn.ficha.id, admin, rol="solicitante", actor_id=admin)
    with pytest.raises(SolicitudInvalida):   # ni queda la empresa sin admin
        servicio.actualizar_miembro(idn.ficha.id, admin, activo=False, actor_id=beto)
    s = entrar(idn, email="beto@local.com").get_json()
    servicio.actualizar_miembro(idn.ficha.id, beto, activo=False)    # suspender cierra sus sesiones
    assert idn.http.post("/api/v1/auth/refresh", json={"refresh_token": s["refresh_token"]}).status_code == 401
    assert entrar(idn, email="beto@local.com").status_code == 401
    servicio.actualizar_miembro(idn.ficha.id, beto, activo=True, contrasena="clave-nueva-larga-1")
    assert entrar(idn, email="beto@local.com", clave="clave-nueva-larga-1").status_code == 200


def test_hash_se_endurece_al_entrar(idn):
    usuario(idn)
    fuerte = idn.a.con(argon2_time_cost=2)
    config.fijar(fuerte)
    with control.obtener(fuerte).conexion() as con:
        antes = con.execute("SELECT password_hash FROM usuarios").fetchone()[0]
    assert entrar(idn).status_code == 200
    with control.obtener(fuerte).conexion() as con:
        assert con.execute("SELECT password_hash FROM usuarios").fetchone()[0] != antes


def test_entradas_invalidas_y_host(idn):
    assert idn.http.post("/api/v1/auth/login", data="no json").status_code == 400
    assert idn.http.post("/api/v1/auth/login", json={"email": "a@b.c"}).status_code == 400
    host = seguridad.empresa_del_host
    assert host("acme.ethk.ec") == "acme" and host("localhost:5055") is None and host("3.87.142.201") is None
    assert host("rag.ethk.ec") is None and host("x.trycloudflare.com") is None and host(None) is None
    assert host("ethosend.ethonik.com") is None   # dominio del producto, no de un cliente


def test_sin_empresa_se_usa_la_de_defecto(idn):
    usuario(idn)
    r = idn.http.post("/api/v1/auth/login", json={"email": "ana@local.com", "password": CLAVE})
    assert r.status_code == 200 and r.get_json()["empresa"]["slug"] == "ethk"
    assert idn.http.post("/api/v1/auth/login", json={"email": "ana@local.com", "password": "x"}).status_code == 401
    assert idn.http.get("/api/v1/publico/marca").get_json()["empresa"] == "ethk"


def test_jwks_verifica_los_testigos(idn):
    usuario(idn)
    token = entrar(idn).get_json()["access_token"]
    clave = idn.http.get("/.well-known/jwks.json").get_json()["keys"][0]
    pub = jwt.PyJWK(clave).key
    assert jwt.decode(token, pub, algorithms=["RS256"], audience=idn.a.jwt_audience)["tenant_slug"] == "ethk"
