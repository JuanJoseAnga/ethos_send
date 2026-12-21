"""Almacen SQLite del workflow de campanas (un solo archivo: datos/campanas.db).

Guarda usuarios, campanas, versiones del mensaje, eventos (auditoria), correos ya procesados
y las propuestas de aprendizaje (plantillas / reglas) pendientes de aceptar.
"""
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
RUTA = os.path.join(BASE, "datos", "campanas.db")

_lock = threading.RLock()

ESQUEMA = """
CREATE TABLE IF NOT EXISTS usuarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL UNIQUE,
    rol TEXT NOT NULL,                -- admin | aprobador | solicitante
    clave_hash TEXT NOT NULL,
    activo INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS campanas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    codigo TEXT NOT NULL UNIQUE,
    estado TEXT NOT NULL,
    asunto TEXT NOT NULL DEFAULT '',
    remitente TEXT NOT NULL DEFAULT '',
    correo_texto TEXT NOT NULL DEFAULT '',
    brief TEXT NOT NULL DEFAULT '{}',
    faltantes TEXT NOT NULL DEFAULT '[]',
    contactos TEXT NOT NULL DEFAULT '',          -- JSON {columnas, filas, col_numero, col_nombre, col_adjunto, prefijo}
    adjuntos TEXT NOT NULL DEFAULT '[]',         -- ids de archivos en uploads/
    cfg TEXT NOT NULL DEFAULT '{}',              -- limites, cuentas, programado...
    version_actual INTEGER NOT NULL DEFAULT 0,
    version_aprobada INTEGER NOT NULL DEFAULT 0,
    hash_aprobado TEXT NOT NULL DEFAULT '',
    aprobado_por TEXT NOT NULL DEFAULT '',
    aprobado_en TEXT NOT NULL DEFAULT '',
    rondas_ia INTEGER NOT NULL DEFAULT 0,
    pausada INTEGER NOT NULL DEFAULT 0,
    proximo_intento TEXT NOT NULL DEFAULT '',
    envio_inicio TEXT NOT NULL DEFAULT '',
    envio_fin TEXT NOT NULL DEFAULT '',
    pregunta_enviada_en TEXT NOT NULL DEFAULT '',
    aviso_48h INTEGER NOT NULL DEFAULT 0,
    informe TEXT NOT NULL DEFAULT '',
    informe_final TEXT NOT NULL DEFAULT '',
    metricas_manuales TEXT NOT NULL DEFAULT '{}',
    ultimo_error TEXT NOT NULL DEFAULT '',
    prueba_hash TEXT NOT NULL DEFAULT '',
    creado TEXT NOT NULL,
    actualizado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS versiones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    campana_id INTEGER NOT NULL,
    n INTEGER NOT NULL,
    mensaje TEXT NOT NULL,
    alternativa TEXT NOT NULL DEFAULT '',
    adjuntos TEXT NOT NULL DEFAULT '[]',
    nota TEXT NOT NULL DEFAULT '',
    origen TEXT NOT NULL DEFAULT 'ia',           -- ia | manual | plantilla
    creado TEXT NOT NULL,
    UNIQUE (campana_id, n)
);
CREATE TABLE IF NOT EXISTS eventos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    campana_id INTEGER NOT NULL,
    ts TEXT NOT NULL,
    usuario TEXT NOT NULL DEFAULT '',
    tipo TEXT NOT NULL,
    detalle TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS correos (
    msgid TEXT PRIMARY KEY,
    campana_id INTEGER,
    resultado TEXT NOT NULL DEFAULT '',          -- nueva | respuesta | apartado | descartado
    remitente TEXT NOT NULL DEFAULT '',
    asunto TEXT NOT NULL DEFAULT '',
    ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS aprendizaje (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    campana_id INTEGER NOT NULL,
    tipo TEXT NOT NULL,                          -- plantilla | regla
    contenido TEXT NOT NULL,                     -- JSON
    estado TEXT NOT NULL DEFAULT 'pendiente',    -- pendiente | aceptada | descartada
    creado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS revision_chats (
    campana_id INTEGER NOT NULL,
    numero TEXT NOT NULL,
    entrega TEXT NOT NULL DEFAULT '',            -- pendiente | enviado | entregado | leido | sin_mensaje | no_valido | error | desconocido
    respondio INTEGER NOT NULL DEFAULT 0,
    interesado INTEGER NOT NULL DEFAULT 0,
    baja INTEGER NOT NULL DEFAULT 0,
    n_respuestas INTEGER NOT NULL DEFAULT 0,
    primera_respuesta TEXT NOT NULL DEFAULT '',
    revisado_en TEXT NOT NULL,
    PRIMARY KEY (campana_id, numero)
);
"""

NUEVAS_COLUMNAS = {  # bases creadas antes de esta version
    "campanas": [("revision_en", "TEXT NOT NULL DEFAULT ''"), ("revision_auto", "INTEGER NOT NULL DEFAULT 0")],
}

CAMPOS_JSON = {"brief", "faltantes", "contactos", "adjuntos", "cfg", "metricas_manuales"}
_listo = set()


def ahora():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ruta_db():
    return RUTA


def _conectar():
    os.makedirs(os.path.dirname(RUTA), exist_ok=True)
    con = sqlite3.connect(RUTA, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    if RUTA not in _listo:
        con.executescript(ESQUEMA)
        for tabla, cols in NUEVAS_COLUMNAS.items():
            existentes = {r["name"] for r in con.execute(f"PRAGMA table_info({tabla})")}
            for nombre, definicion in cols:
                if nombre not in existentes:
                    con.execute(f"ALTER TABLE {tabla} ADD COLUMN {nombre} {definicion}")
        con.commit()
        _listo.add(RUTA)
    return con


@contextmanager
def conexion():
    """Una conexion por operacion (SQLite + hilos); las escrituras se serializan con un lock."""
    with _lock:
        con = _conectar()
        try:
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()


def fila(r):
    """sqlite3.Row -> dict, decodificando los campos JSON."""
    if r is None:
        return None
    d = dict(r)
    for k in CAMPOS_JSON & set(d):
        valor = d[k]
        if isinstance(valor, str):
            if valor == "":
                d[k] = None if k == "contactos" else {}
            else:
                try:
                    d[k] = json.loads(valor)
                except ValueError:
                    d[k] = None if k == "contactos" else {}
    return d


# ----------------------------------------------------------------- campanas
def siguiente_codigo():
    anio = datetime.now().year
    with conexion() as con:
        r = con.execute("SELECT codigo FROM campanas WHERE codigo LIKE ? ORDER BY id DESC LIMIT 1",
                        (f"CAMP-{anio}-%",)).fetchone()
        n = int(r["codigo"].rsplit("-", 1)[1]) + 1 if r else 1
    return f"CAMP-{anio}-{n:03d}"


def crear_campana(**campos):
    """Inserta una campana RECIBIDA. Reintenta si el codigo choca (dos correos a la vez)."""
    for _ in range(5):
        codigo = siguiente_codigo()
        try:
            with conexion() as con:
                t = ahora()
                con.execute(
                    "INSERT INTO campanas (codigo, estado, asunto, remitente, correo_texto, creado, actualizado) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (codigo, "RECIBIDA", campos.get("asunto", ""), campos.get("remitente", ""),
                     campos.get("correo_texto", ""), t, t))
            return codigo
        except sqlite3.IntegrityError:
            continue
    raise RuntimeError("No se pudo generar el codigo de campana")


def obtener(codigo):
    with conexion() as con:
        return fila(con.execute("SELECT * FROM campanas WHERE codigo=?", (codigo,)).fetchone())


def listar(estados=None):
    with conexion() as con:
        if estados:
            q = ",".join("?" * len(estados))
            rows = con.execute(f"SELECT * FROM campanas WHERE estado IN ({q}) ORDER BY id DESC", list(estados)).fetchall()
        else:
            rows = con.execute("SELECT * FROM campanas ORDER BY id DESC").fetchall()
        return [fila(r) for r in rows]


def actualizar(codigo, **campos):
    if not campos:
        return
    cols, vals = [], []
    for k, v in campos.items():
        if k in CAMPOS_JSON:
            v = json.dumps(v, ensure_ascii=False)
        cols.append(f"{k}=?")
        vals.append(v)
    cols.append("actualizado=?")
    vals.append(ahora())
    vals.append(codigo)
    with conexion() as con:
        con.execute(f"UPDATE campanas SET {', '.join(cols)} WHERE codigo=?", vals)


def evento(codigo, tipo, detalle="", usuario=""):
    with conexion() as con:
        r = con.execute("SELECT id FROM campanas WHERE codigo=?", (codigo,)).fetchone()
        if r:
            con.execute("INSERT INTO eventos (campana_id, ts, usuario, tipo, detalle) VALUES (?,?,?,?,?)",
                        (r["id"], ahora(), usuario, tipo, detalle))


def eventos(codigo, limite=200):
    with conexion() as con:
        rows = con.execute(
            "SELECT e.* FROM eventos e JOIN campanas c ON c.id=e.campana_id WHERE c.codigo=? ORDER BY e.id DESC LIMIT ?",
            (codigo, limite)).fetchall()
        return [dict(r) for r in rows]


# ----------------------------------------------------------------- versiones
def nueva_version(codigo, mensaje, alternativa="", adjuntos=None, nota="", origen="ia"):
    with conexion() as con:
        c = con.execute("SELECT id, version_actual FROM campanas WHERE codigo=?", (codigo,)).fetchone()
        n = (c["version_actual"] or 0) + 1
        con.execute(
            "INSERT INTO versiones (campana_id, n, mensaje, alternativa, adjuntos, nota, origen, creado) VALUES (?,?,?,?,?,?,?,?)",
            (c["id"], n, mensaje, alternativa, json.dumps(adjuntos or [], ensure_ascii=False), nota, origen, ahora()))
        con.execute("UPDATE campanas SET version_actual=?, actualizado=? WHERE id=?", (n, ahora(), c["id"]))
    return n


def versiones(codigo):
    with conexion() as con:
        rows = con.execute(
            "SELECT v.* FROM versiones v JOIN campanas c ON c.id=v.campana_id WHERE c.codigo=? ORDER BY v.n", (codigo,)).fetchall()
    salida = []
    for r in rows:
        d = dict(r)
        d["adjuntos"] = json.loads(d["adjuntos"] or "[]")
        salida.append(d)
    return salida


def version(codigo, n):
    return next((v for v in versiones(codigo) if v["n"] == n), None)


# ----------------------------------------------------------------- correos
def correo_visto(msgid):
    with conexion() as con:
        return con.execute("SELECT 1 FROM correos WHERE msgid=?", (msgid,)).fetchone() is not None


def registrar_correo(msgid, campana_codigo, resultado, remitente="", asunto=""):
    with conexion() as con:
        c = con.execute("SELECT id FROM campanas WHERE codigo=?", (campana_codigo,)).fetchone() if campana_codigo else None
        con.execute("INSERT OR REPLACE INTO correos (msgid, campana_id, resultado, remitente, asunto, ts) VALUES (?,?,?,?,?,?)",
                    (msgid, c["id"] if c else None, resultado, remitente, asunto, ahora()))


def campana_de_msgids(msgids):
    """Codigo de la campana a la que pertenece alguno de estos Message-ID (hilo de correo)."""
    ids = [m for m in msgids if m]
    if not ids:
        return None
    with conexion() as con:
        q = ",".join("?" * len(ids))
        r = con.execute(f"SELECT c.codigo FROM correos k JOIN campanas c ON c.id=k.campana_id WHERE k.msgid IN ({q}) LIMIT 1", ids).fetchone()
        return r["codigo"] if r else None


def correos_apartados():
    with conexion() as con:
        return [dict(r) for r in con.execute("SELECT * FROM correos WHERE resultado='apartado' ORDER BY ts DESC LIMIT 100")]


# ----------------------------------------------------------------- aprendizaje
def proponer(codigo, tipo, contenido):
    with conexion() as con:
        c = con.execute("SELECT id FROM campanas WHERE codigo=?", (codigo,)).fetchone()
        con.execute("INSERT INTO aprendizaje (campana_id, tipo, contenido, creado) VALUES (?,?,?,?)",
                    (c["id"], tipo, json.dumps(contenido, ensure_ascii=False), ahora()))


def aprendizajes(estado=None, codigo=None):
    sql = ("SELECT a.*, c.codigo FROM aprendizaje a JOIN campanas c ON c.id=a.campana_id WHERE 1=1")
    args = []
    if estado:
        sql += " AND a.estado=?"
        args.append(estado)
    if codigo:
        sql += " AND c.codigo=?"
        args.append(codigo)
    with conexion() as con:
        rows = con.execute(sql + " ORDER BY a.id DESC", args).fetchall()
    salida = []
    for r in rows:
        d = dict(r)
        d["contenido"] = json.loads(d["contenido"])
        salida.append(d)
    return salida


def resolver_aprendizaje(id_, estado):
    with conexion() as con:
        con.execute("UPDATE aprendizaje SET estado=? WHERE id=?", (estado, id_))


# ----------------------------------------------------------------- usuarios
def crear_usuario(nombre, rol, clave_hash):
    with conexion() as con:
        con.execute("INSERT INTO usuarios (nombre, rol, clave_hash) VALUES (?,?,?)", (nombre, rol, clave_hash))


def usuario(nombre):
    with conexion() as con:
        r = con.execute("SELECT * FROM usuarios WHERE nombre=? COLLATE NOCASE", (nombre,)).fetchone()
        return dict(r) if r else None


def usuarios():
    with conexion() as con:
        return [dict(r) for r in con.execute("SELECT id, nombre, rol, activo FROM usuarios ORDER BY nombre")]


def actualizar_usuario(id_, **campos):
    cols = ", ".join(f"{k}=?" for k in campos)
    with conexion() as con:
        con.execute(f"UPDATE usuarios SET {cols} WHERE id=?", list(campos.values()) + [id_])


# ----------------------------------------------------------------- revision de chats (paso 7)
def guardar_revision(codigo, numero, entrega, respondio, interesado, baja, n_respuestas, primera):
    with conexion() as con:
        c = con.execute("SELECT id FROM campanas WHERE codigo=?", (codigo,)).fetchone()
        if c:
            con.execute(
                "INSERT OR REPLACE INTO revision_chats (campana_id, numero, entrega, respondio, interesado, baja, n_respuestas, primera_respuesta, revisado_en)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (c["id"], numero, entrega, int(respondio), int(interesado), int(baja), n_respuestas, primera, ahora()))


def revisiones(codigo):
    with conexion() as con:
        rows = con.execute("SELECT r.* FROM revision_chats r JOIN campanas c ON c.id=r.campana_id WHERE c.codigo=? ORDER BY r.respondio DESC, r.numero",
                           (codigo,)).fetchall()
        return [dict(r) for r in rows]


def borrar_revisiones(codigo):
    with conexion() as con:
        con.execute("DELETE FROM revision_chats WHERE campana_id=(SELECT id FROM campanas WHERE codigo=?)", (codigo,))
