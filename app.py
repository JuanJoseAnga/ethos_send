"""Front + API local para el envio masivo por WhatsApp Web.

Uso:  python app.py   (abre http://localhost:5055)
"""
import csv
import io
import json
import os
import random
import re
import threading
import time
import uuid
import webbrowser
from collections import deque
from datetime import datetime, timedelta

from flask import Flask, jsonify, request, send_from_directory
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from selenium.common.exceptions import TimeoutException
from werkzeug.utils import secure_filename

import campanas
import config
import navegador
import sender
from identidad import rutas as rutas_identidad, seguridad, servicio as identidad
from identidad.seguridad import exigir, solicitante_actual

BASE = os.path.dirname(os.path.abspath(__file__))
UPLOADS = os.path.join(BASE, "uploads")
REPORTES = os.path.join(BASE, "reportes")
DATOS = os.path.join(BASE, "datos")
LOG = os.environ.get("ETHOS_LOG", os.path.join(BASE, "resultados_envio.csv"))
# Carpeta de la sesion de WhatsApp de la cuenta 1 (las demas: _2, _3...). En el contenedor va al volumen persistente.
PERFIL = os.environ.get("ETHOS_PERFIL", os.path.join(BASE, "whatsapp_user_data"))
F_COLA = os.path.join(DATOS, "cola.json")          # legado (un solo envio)
D_COLAS = os.path.join(DATOS, "colas")             # un archivo por campana: pendientes que sobreviven a reinicios
F_PLANTILLAS = os.path.join(DATOS, "plantillas.json")
F_OPTOUT = os.path.join(DATOS, "excluidos.txt")
F_CUENTAS = os.path.join(DATOS, "cuentas.json")
CAMPOS_LOG = ["NumeroCelular", "Estado", "Detalle", "FechaHora", "Cuenta", "Campana"]
for d_ in (UPLOADS, DATOS, D_COLAS):
    os.makedirs(d_, exist_ok=True)

app = Flask(__name__, static_folder=os.path.join(BASE, "static"), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024  # 200 MB

# ----------------------------------------------------------------- estado global
lock = threading.Lock()
lock_log = threading.Lock()        # escritura del historial (varias cuentas escriben a la vez)
lock_excl = threading.Lock()       # lista de exclusion
lock_conexion = threading.Lock()   # abrir/conectar navegadores de a uno (evita descargas de driver en paralelo)
ESTADO = {"fase": "inactivo", "total": 0, "hechos": 0, "resultados": [], "error": "", "espera": 0,
          "reporte": "", "info": "", "cuentas": {}, "campana": "", "pausa_tanda": False}
DETENER = threading.Event()
HILO = None
ULTIMA = {"cfg": None, "contactos": {}}  # para "Reintentar errores"

# Tope diario del calentamiento segun el dia desde el primer envio
CALENTAMIENTO = [20, 40, 60, 80, 120, 160]

# Errores seguidos (de envio, no de numero) tras los cuales una cuenta se aparta y el resto sigue
MAX_ERRORES_SEGUIDOS = 5

# Envio por tandas: la primera tanda es chica; si fallan mas del 10% se pausa y se avisa
TANDA_INICIAL = 20
TANDA_MAX_ERRORES = 0.10

LINEA_BAJA = "\n\nSi no deseas recibir mas mensajes, responde BAJA."


# ----------------------------------------------------------------- utilidades de texto
def normalizar_numero(numero, prefijo=""):
    digitos = re.sub(r"\D", "", str(numero or ""))
    if prefijo and digitos and not digitos.startswith(prefijo) and len(digitos) <= 10:
        digitos = prefijo + digitos
    return digitos


def numero_valido(numero):
    return 8 <= len(numero) <= 15


RE_VAR = re.compile(r"\{\{\s*([^{}|]+?)\s*(?:\|\s*([^{}]*?)\s*)?\}\}")
RE_SPIN = re.compile(r"\{([^{}|]*(?:\|[^{}|]*)+)\}")


def personalizar(plantilla, datos):
    """1) {{variable}} o {{variable|valor por defecto}}  2) {opcion A|opcion B} al azar."""
    datos_min = {k.lower(): str(v).strip() for k, v in datos.items()}

    def var(m):
        valor = datos_min.get(m.group(1).lower(), "")
        return valor if valor else (m.group(2) or "")

    texto = RE_VAR.sub(var, plantilla)
    return RE_SPIN.sub(lambda m: random.choice(m.group(1).split("|")).strip(), texto)


# ----------------------------------------------------------------- log, exclusiones, cola
def leer_log():
    if not os.path.exists(LOG):
        return []
    with open(LOG, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter=";"))


def cargar_enviados(campana=""):
    """Numeros ya procesados DENTRO de una campana (el historial de otras campanas no cuenta).
    Sin `campana` (envio manual) solo cuenta el historial manual, no el de las campanas del workflow.
    Una campana da por hecho: ENVIADO, NO_VALIDO, EXCLUIDO, y los que ya fallaron 2 veces."""
    hechos, fallos = set(), {}
    for f in leer_log():
        if (f.get("Campana") or "") != campana:
            continue
        n, est = f["NumeroCelular"], f.get("Estado")
        if est == "ENVIADO" or (campana and est in ("NO_VALIDO", "EXCLUIDO")):
            hechos.add(n)
        elif est == "ERROR" and campana:
            fallos[n] = fallos.get(n, 0) + 1
    return hechos | {n for n, k in fallos.items() if k >= 2}


def fechas_enviados(cuenta=None):
    """Fechas de los envios correctos. Con `cuenta`, solo los de esa cuenta."""
    fechas = []
    for f in leer_log():
        if cuenta is not None and (f.get("Cuenta") or "1") != cuenta:
            continue
        if f.get("Estado") == "ENVIADO":
            try:
                fechas.append(datetime.strptime(f["FechaHora"], "%Y-%m-%d %H:%M:%S"))
            except (ValueError, KeyError):
                pass
    return fechas


def migrar_log():
    """El historial antiguo no tenia columna Cuenta ni Campana: se agregan (Cuenta=1, Campana vacia = envio manual)."""
    with lock_log:
        if not os.path.exists(LOG) or os.path.getsize(LOG) == 0:
            return
        with open(LOG, newline="", encoding="utf-8") as f:
            lector = csv.DictReader(f, delimiter=";")
            if set(CAMPOS_LOG) <= set(lector.fieldnames or []):
                return
            filas = list(lector)
        for fila in filas:
            fila.setdefault("Cuenta", "1")
            fila["Cuenta"] = fila.get("Cuenta") or "1"
            fila["Campana"] = fila.get("Campana") or ""
        with open(LOG, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=CAMPOS_LOG, delimiter=";")
            w.writeheader()
            w.writerows(filas)


def registrar(numero, estado, detalle, cuenta="1", campana=""):
    with lock_log:
        nuevo = not os.path.exists(LOG) or os.path.getsize(LOG) == 0
        with open(LOG, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=CAMPOS_LOG, delimiter=";")
            if nuevo:
                w.writeheader()
            w.writerow({
                "NumeroCelular": numero, "Estado": estado, "Detalle": detalle,
                "FechaHora": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "Cuenta": cuenta, "Campana": campana,
            })


def leer_excluidos():
    if not os.path.exists(F_OPTOUT):
        return set()
    with open(F_OPTOUT, encoding="utf-8") as f:
        return {re.sub(r"\D", "", l) for l in f if re.sub(r"\D", "", l)}


def guardar_excluidos(numeros):
    with lock_excl:
        with open(F_OPTOUT, "w", encoding="utf-8") as f:
            f.write("\n".join(sorted(numeros)) + ("\n" if numeros else ""))


def leer_json(ruta, defecto):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


def escribir_json(ruta, datos):
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False)


def _f_cola(campana=""):
    return os.path.join(D_COLAS, f"{re.sub(r'[^A-Za-z0-9_-]', '', campana)}.json") if campana else F_COLA


def guardar_cola(pendientes, cfg, campana=""):
    """Pendientes de un envio. Cada campana tiene su propia cola: iniciar una no descarta las demas."""
    ruta = _f_cola(campana)
    if pendientes:
        escribir_json(ruta, {"contactos": pendientes, "cfg": cfg, "campana": campana})
    elif os.path.exists(ruta):
        os.remove(ruta)


def colas_pendientes():
    """[{campana, pendientes}] de todas las colas guardadas (manual + campanas)."""
    salida = []
    rutas = [F_COLA] + [os.path.join(D_COLAS, n) for n in sorted(os.listdir(D_COLAS)) if n.endswith(".json")]
    for ruta in rutas:
        cola = leer_json(ruta, None)
        if cola and cola.get("contactos"):
            salida.append({"campana": cola.get("campana", ""), "pendientes": len(cola["contactos"])})
    return salida


def cfg_reanudar(cfg):
    """Al reanudar tras un reinicio se respeta la fecha programada si todavia no llega (antes salia de inmediato)."""
    prog = cfg.get("programado") or ""
    try:
        futuro = bool(prog) and datetime.fromisoformat(prog) > datetime.now()
    except ValueError:
        futuro = False
    return dict(cfg, programado=prog if futuro else "")


# ----------------------------------------------------------------- cuentas (un perfil de navegador por numero)
def leer_cuentas():
    """Lista de cuentas [{id, nombre, puerto, perfil}]. Siempre hay al menos la cuenta 1 (la de antes)."""
    cuentas = leer_json(F_CUENTAS, None)
    if not cuentas:
        cuentas = [{"id": "1", "nombre": "Cuenta 1", "puerto": navegador.PUERTO}]
        escribir_json(F_CUENTAS, cuentas)
    for c in cuentas:
        c["perfil"] = PERFIL if c["id"] == "1" else f"{PERFIL}_{c['id']}"
    return cuentas


def guardar_cuentas(cuentas):
    escribir_json(F_CUENTAS, [{k: c.get(k, "") for k in ("id", "nombre", "puerto", "telefono")} for c in cuentas])


def cuentas_de_cfg(cfg):
    """Cuentas elegidas para un envio, en el orden de la lista. Si no hay ninguna valida, la cuenta 1."""
    todas = leer_cuentas()
    ids = {str(i) for i in (cfg.get("cuentas") or [])}
    elegidas = [c for c in todas if c["id"] in ids]
    return elegidas or todas[:1]


# ----------------------------------------------------------------- archivos de entrada
def leer_tabla(nombre, contenido):
    """Lee CSV o Excel y devuelve (columnas, filas[dict])."""
    ext = os.path.splitext(nombre)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        wb = load_workbook(io.BytesIO(contenido), read_only=True, data_only=True)
        filas_raw = [list(r) for r in wb.active.iter_rows(values_only=True)]
    elif ext in (".csv", ".txt"):
        try:
            texto = contenido.decode("utf-8-sig")
        except UnicodeDecodeError:
            texto = contenido.decode("latin-1")
        try:
            dialecto = csv.Sniffer().sniff(texto[:4096], delimiters=";,\t")
        except csv.Error:
            dialecto = csv.excel
        filas_raw = list(csv.reader(io.StringIO(texto), dialecto))
    else:
        raise ValueError("Formato no soportado. Usa .csv o .xlsx")

    filas_raw = [r for r in filas_raw if any(c not in (None, "") for c in r)]
    if not filas_raw:
        raise ValueError("El archivo esta vacio")

    def celda(v):
        if v is None:
            return ""
        if isinstance(v, float) and v.is_integer():
            return str(int(v))
        return str(v).strip()

    columnas = [celda(c) or f"columna_{i + 1}" for i, c in enumerate(filas_raw[0])]
    filas = []
    for r in filas_raw[1:]:
        r = list(r) + [""] * (len(columnas) - len(r))
        filas.append({columnas[i]: celda(r[i]) for i in range(len(columnas))})
    return columnas, filas


def detectar(columnas, claves):
    for c in columnas:
        if any(k in c.lower() for k in claves):
            return c
    return ""


def resolver_adjuntos_contacto(valor):
    """Traduce nombres de archivo del CSV (separados por ; o |) a rutas dentro de uploads/.
    Retorna (rutas, faltantes)."""
    rutas, faltantes = [], []
    subidos = os.listdir(UPLOADS)
    for nombre in re.split(r"[;|]", valor or ""):
        nombre = nombre.strip()
        if not nombre:
            continue
        objetivo = secure_filename(nombre).lower()
        coincide = next((f for f in subidos if f.split("_", 1)[-1].lower() == objetivo), None)
        if coincide:
            rutas.append(os.path.join(UPLOADS, coincide))
        else:
            faltantes.append(nombre)
    return rutas, faltantes


# ----------------------------------------------------------------- limites y horarios
def dentro_horario(ahora, h_ini, h_fin):
    ini = datetime.strptime(h_ini, "%H:%M").time()
    fin = datetime.strptime(h_fin, "%H:%M").time()
    t = ahora.time()
    return ini <= t <= fin if ini <= fin else (t >= ini or t <= fin)


def limite_dia_efectivo(cfg, fechas):
    """Menor entre el limite diario configurado y el del calentamiento (0 = sin limite)."""
    limites = []
    if cfg.get("lim_dia"):
        limites.append(cfg["lim_dia"])
    if cfg.get("calent"):
        dia = (datetime.now().date() - min(fechas).date()).days + 1 if fechas else 1
        if dia <= len(CALENTAMIENTO):
            limites.append(CALENTAMIENTO[dia - 1])
    return min(limites) if limites else 0


def set_estado(**kw):
    with lock:
        ESTADO.update(kw)


def set_cuenta(cid, **kw):
    """Actualiza el estado de una cuenta y deriva de ahi la fase global que ve el front."""
    with lock:
        ESTADO["cuentas"][cid].update(kw)
        cs = list(ESTADO["cuentas"].values())
        for fase in ("enviando", "revisando", "limite_hora", "fuera_horario", "esperando_login", "iniciando"):
            c = next((c for c in cs if c["fase"] == fase), None)
            if c:
                ESTADO["fase"] = fase
                ESTADO["info"] = c["info"] if fase in ("limite_hora", "fuera_horario") else ""
                break
        ESTADO["espera"] = min([c["espera"] for c in cs if c["espera"]], default=0)


def esperar(segundos, cid=None):
    """Espera en tramos cortos para poder detener y mostrar la cuenta regresiva."""
    def marcar(valor):
        set_cuenta(cid, espera=valor) if cid else set_estado(espera=valor)

    fin = time.time() + segundos
    while time.time() < fin and not DETENER.is_set():
        marcar(round(fin - time.time()))
        time.sleep(0.5)
    marcar(0)


def esperar_permiso(cfg, cta):
    """Respeta horario permitido y limites por hora/dia DE ESTA CUENTA.
    Retorna 'ok', 'limite_dia' o 'detenido'."""
    cid, nombre = cta["id"], cta["nombre"]
    while True:
        if DETENER.is_set():
            return "detenido"
        ahora = datetime.now()
        if cfg.get("horario") and not dentro_horario(ahora, cfg["h_ini"], cfg["h_fin"]):
            set_cuenta(cid, fase="fuera_horario", info=f"{nombre}: horario permitido {cfg['h_ini']}-{cfg['h_fin']}")
            esperar(15, cid)
            continue

        fechas = fechas_enviados(cid)
        lim_dia = limite_dia_efectivo(cfg, fechas)
        hoy = sum(1 for f in fechas if f.date() == ahora.date())
        if lim_dia and hoy >= lim_dia:
            set_cuenta(cid, info=f"{nombre}: limite diario alcanzado ({hoy}/{lim_dia})")
            return "limite_dia"

        if cfg.get("lim_hora"):
            ultima_hora = sorted(f for f in fechas if f >= ahora - timedelta(hours=1))
            if len(ultima_hora) >= cfg["lim_hora"]:
                libera = ultima_hora[0] + timedelta(hours=1)
                faltan = max(1, int((libera - ahora).total_seconds()))
                set_cuenta(cid, fase="limite_hora", info=f"{nombre}: limite por hora ({cfg['lim_hora']}) alcanzado")
                esperar(min(faltan, 30), cid)
                continue
        set_cuenta(cid, fase="enviando", info="")
        return "ok"


# ----------------------------------------------------------------- reporte Excel
def generar_reporte(contactos, inicio, campana=""):
    """Crea un Excel con resumen y detalle de la ejecucion. Retorna el nombre del archivo."""
    with lock:
        resultados = list(ESTADO["resultados"])
        nombres_cuentas = [c["nombre"] for c in ESTADO["cuentas"].values()]
    hechos = {r["numero"] for r in resultados}
    filas = [(r["hora"], r.get("cuenta", ""), r["numero"], r["nombre"], r["estado"], r["detalle"]) for r in resultados]
    filas += [("", "", c["numero"], c["nombre"], "PENDIENTE", "No se proceso") for c in contactos if c["numero"] not in hechos]

    estados = ("ENVIADO", "NO_VALIDO", "ERROR", "PENDIENTE", "EXCLUIDO")
    conteo = {e: sum(1 for f in filas if f[4] == e) for e in estados}
    colores = {"ENVIADO": "C6EFCE", "NO_VALIDO": "FFC7CE", "ERROR": "FFC7CE", "PENDIENTE": "FFEB9C", "EXCLUIDO": "D9D9D9"}
    negrita = Font(bold=True)

    wb = Workbook()
    ws = wb.active
    ws.title = "Resumen"
    datos = ([("Campaña", campana)] if campana else []) + [
        ("Inicio", inicio.strftime("%Y-%m-%d %H:%M:%S")),
        ("Fin", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        ("Total de contactos", len(contactos)),
        ("Enviados correctamente", conteo["ENVIADO"]),
        ("Numero sin WhatsApp / invalido", conteo["NO_VALIDO"]),
        ("Con error", conteo["ERROR"]),
        ("Pendientes (no procesados)", conteo["PENDIENTE"]),
        ("Excluidos (baja)", conteo["EXCLUIDO"]),
    ]
    if len(nombres_cuentas) > 1:
        datos += [(f"Enviados por {n}", sum(1 for f in filas if f[1] == n and f[4] == "ENVIADO")) for n in nombres_cuentas]
    for fila in datos:
        ws.append(fila)
        ws.cell(ws.max_row, 1).font = negrita
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 22

    det = wb.create_sheet("Detalle")
    det.append(["Hora", "Cuenta", "Numero", "Nombre", "Estado", "Detalle"])
    for c in det[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="128C5A")
    for f in filas:
        det.append(list(f))
        det.cell(det.max_row, 5).fill = PatternFill("solid", fgColor=colores[f[4]])
        det.cell(det.max_row, 3).number_format = "@"
    for col, ancho in zip("ABCDEF", (10, 16, 18, 28, 14, 60)):
        det.column_dimensions[col].width = ancho
    det.freeze_panes = "A2"
    det.auto_filter.ref = det.dimensions

    os.makedirs(REPORTES, exist_ok=True)
    nombre = f"reporte_{(campana + '_') if campana else ''}{inicio.strftime('%Y%m%d_%H%M%S')}.xlsx"
    wb.save(os.path.join(REPORTES, nombre))
    return nombre


# ----------------------------------------------------------------- worker
def construir_texto(c, cfg):
    texto = personalizar(cfg["mensaje"], c["datos"]) if cfg["mensaje"] else ""
    if texto and cfg.get("baja"):
        texto += LINEA_BAJA
    return texto


def trabajo_cuenta(cta, idx, ctx, cfg, prueba):
    """Hilo de UNA cuenta: abre su navegador, espera su sesion y va tomando contactos de la cola
    compartida, respetando sus propios limites y pausas."""
    cid, nombre = cta["id"], cta["nombre"]
    driver = None
    try:
        set_cuenta(cid, fase="iniciando", info="")
        with lock_conexion:
            driver, _ = navegador.conectar(cta["perfil"], cfg.get("navegador", "auto"), cta["puerto"])
        navegador.pestana_unica(driver)  # reutiliza la pestana de WhatsApp (no abre una nueva en cada envio)

        set_cuenta(cid, fase="esperando_login")
        try:
            sender.esperar_sesion(driver)
        except TimeoutException:
            raise RuntimeError("No inicio sesion en WhatsApp Web (QR sin escanear)")

        if idx and not prueba:  # cuentas desfasadas: que no arranquen todas al mismo segundo
            esperar(random.uniform(0, cfg["dmax"]), cid)

        enviados_run = errores_seguidos = 0
        while True:
            if DETENER.is_set():
                set_cuenta(cid, fase="detenido", info="")
                return
            with lock:
                if not ctx["cola"]:
                    break
            if not prueba:
                permiso = esperar_permiso(cfg, cta)
                if permiso == "detenido":
                    set_cuenta(cid, fase="detenido", info="")
                    return
                if permiso == "limite_dia":
                    set_cuenta(cid, fase="limite_dia")
                    return
            with lock:
                if not ctx["cola"]:  # otra cuenta tomo el ultimo mientras esperabamos
                    break
                c = ctx["cola"].popleft()
                ctx["en_curso"][c["numero"]] = c
            set_cuenta(cid, fase="enviando", info="")

            uso_sender = False
            if c["numero"] in ctx["excluidos"] and not prueba:
                estado, detalle = "EXCLUIDO", "En la lista de exclusion"
            else:
                texto = construir_texto(c, cfg)
                rutas = [os.path.join(UPLOADS, a) for a in cfg["adjuntos"]]
                extra, faltantes = resolver_adjuntos_contacto(c.get("adjunto", ""))
                rutas += extra
                if faltantes:
                    estado, detalle = "ERROR", "Adjunto no subido: " + ", ".join(faltantes)
                elif not texto and not rutas:
                    estado, detalle = "ERROR", "Sin mensaje ni adjuntos para este contacto"
                else:
                    uso_sender = True
                    try:
                        estado, detalle = sender.enviar_contacto(
                            driver, c["numero"], texto, rutas,
                            pie_de_foto=cfg.get("pie", True), detectar_baja=not prueba,
                        )
                    except sender.CuentaRestringida:
                        with lock:  # el contacto no tuvo la culpa: vuelve a la cola (otra cuenta o un reanudar lo toma)
                            ctx["en_curso"].pop(c["numero"], None)
                            ctx["cola"].appendleft(c)
                        raise
                    except Exception as e:  # un fallo no detiene el resto
                        estado, detalle = "ERROR", str(e).splitlines()[0][:200]

            if estado == "EXCLUIDO" and not prueba:
                with lock:
                    ctx["excluidos"].add(c["numero"])
                    snapshot = set(ctx["excluidos"])
                guardar_excluidos(snapshot)

            if not prueba:
                registrar(c["numero"], estado, detalle, cid, cfg.get("campana", ""))
            with lock:
                ctx["en_curso"].pop(c["numero"], None)
                ESTADO["resultados"].append({
                    "numero": c["numero"], "nombre": c["nombre"], "estado": estado, "detalle": detalle,
                    "hora": datetime.now().strftime("%H:%M:%S"), "cuenta": nombre,
                })
                ESTADO["hechos"] = len(ESTADO["resultados"])
                cuenta_est = ESTADO["cuentas"][cid]
                cuenta_est["enviados"] += estado == "ENVIADO"
                cuenta_est["errores"] += estado == "ERROR"
                if not prueba:  # lo que sigue en cola + lo que otras cuentas tienen en vuelo
                    guardar_cola(list(ctx["en_curso"].values()) + list(ctx["cola"]), cfg, cfg.get("campana", ""))
                    # Primera tanda chica: si fallan demasiados, se pausa todo y se avisa
                    tanda = cfg.get("tanda") or 0
                    if tanda and ESTADO["hechos"] == tanda:
                        errores = sum(1 for r in ESTADO["resultados"] if r["estado"] == "ERROR")
                        if errores / tanda > TANDA_MAX_ERRORES:
                            ESTADO["pausa_tanda"] = True
                            ESTADO["error"] = (f"Pausa automática: {errores} de los primeros {tanda} envíos fallaron "
                                               f"(más del {int(TANDA_MAX_ERRORES * 100)}%). Revisa WhatsApp Web y reanuda.")
                            DETENER.set()

            if estado == "ENVIADO":
                enviados_run += 1
            if uso_sender:
                errores_seguidos = errores_seguidos + 1 if estado == "ERROR" else 0
                if errores_seguidos >= MAX_ERRORES_SEGUIDOS:
                    msg = f"{nombre}: {errores_seguidos} errores seguidos, se aparta; el resto de cuentas sigue"
                    set_cuenta(cid, fase="error", info=msg)
                    with lock:
                        ESTADO["error"] = ESTADO["error"] or msg
                    return

            with lock:
                quedan = bool(ctx["cola"])
            if quedan and not DETENER.is_set() and not prueba and estado != "EXCLUIDO":
                larga = cfg.get("larga_cada") and enviados_run and enviados_run % cfg["larga_cada"] == 0
                if larga:
                    set_cuenta(cid, info="Pausa larga")
                    esperar(random.uniform(cfg["larga_min"], max(cfg["larga_min"], cfg["larga_max"])), cid)
                    set_cuenta(cid, info="")
                else:
                    esperar(random.uniform(cfg["dmin"], cfg["dmax"]), cid)
        set_cuenta(cid, fase="finalizado", info="")
    except Exception as e:
        msg = f"{nombre}: {str(e).splitlines()[0][:250]}"
        set_cuenta(cid, fase="error", info=msg)
        with lock:
            ESTADO["error"] = ESTADO["error"] or msg
    finally:
        set_cuenta(cid, espera=0)
        if driver:
            navegador.desconectar(driver)  # el navegador queda abierto con la sesion


def trabajo(contactos, cfg, prueba=False):
    inicio = datetime.now()
    fase_final = "error"
    cuentas = cuentas_de_cfg(cfg)
    if prueba:
        cuentas = cuentas[:1]
    ctx = {"cola": deque(contactos), "en_curso": {}, "excluidos": leer_excluidos()}
    try:
        # Inicio programado
        prog = cfg.get("programado")
        if prog and not prueba:
            try:
                objetivo = datetime.fromisoformat(prog)
            except ValueError:
                objetivo = None
            while objetivo and datetime.now() < objetivo and not DETENER.is_set():
                set_estado(fase="programado", info=f"Inicia el {objetivo:%Y-%m-%d %H:%M}")
                esperar(min(30, max(1, (objetivo - datetime.now()).total_seconds())))
            if DETENER.is_set():
                fase_final = "detenido"
                return

        set_estado(fase="iniciando", info="")
        hilos = [threading.Thread(target=trabajo_cuenta, args=(cta, i, ctx, cfg, prueba), daemon=True)
                 for i, cta in enumerate(cuentas)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()

        with lock:
            quedan = len(ctx["cola"]) + len(ctx["en_curso"])
            fases = [c["fase"] for c in ESTADO["cuentas"].values()]
            infos = [c["info"] for c in ESTADO["cuentas"].values() if c["fase"] == "limite_dia" and c["info"]]
        if DETENER.is_set():
            fase_final = "detenido"
        elif not quedan:
            fase_final = "finalizado"
        elif "limite_dia" in fases:
            fase_final = "limite_dia"
            set_estado(info=" | ".join(infos))
        # si no: todas las cuentas fallaron -> "error" (el motivo queda en ESTADO["error"])
    except Exception as e:
        set_estado(error=str(e).splitlines()[0][:300])
    finally:
        if not prueba:
            try:
                set_estado(reporte=generar_reporte(contactos, inicio, cfg.get("campana", "")))
            except Exception as e:
                set_estado(error=ESTADO["error"] or f"No se pudo generar el reporte: {e}")
        set_estado(fase=fase_final, espera=0)  # ultimo, para que el front vea el reporte listo
        try:  # el workflow de campanas se entera de como termino (prueba, envio, pausa, limite del dia)
            with lock:
                instantanea = {"resultados": list(ESTADO["resultados"]), "reporte": ESTADO["reporte"],
                               "error": ESTADO["error"], "pausa_tanda": ESTADO["pausa_tanda"], "total": ESTADO["total"]}
            campanas.al_terminar_trabajo(cfg.get("campana", ""), prueba, fase_final, instantanea)
        except Exception as e:
            print("campanas.al_terminar_trabajo:", e)


def iniciar_trabajo(contactos, cfg, prueba=False):
    """cfg["campana"] (codigo CAMP-...) vincula el envio al workflow; vacio = envio manual."""
    global HILO
    DETENER.clear()
    migrar_log()
    cuentas = cuentas_de_cfg(cfg)[:1] if prueba else cuentas_de_cfg(cfg)
    with lock:
        ESTADO.update(fase="iniciando", total=len(contactos), hechos=0, resultados=[], error="",
                      espera=0, reporte="", info="", campana=cfg.get("campana", ""), pausa_tanda=False,
                      cuentas={c["id"]: {"nombre": c["nombre"], "fase": "pendiente", "info": "",
                                         "enviados": 0, "errores": 0, "espera": 0} for c in cuentas})
    if not prueba:
        ULTIMA["cfg"] = cfg
        ULTIMA["contactos"] = {c["numero"]: c for c in contactos}
        guardar_cola(contactos, cfg, cfg.get("campana", ""))
    HILO = threading.Thread(target=trabajo, args=(contactos, cfg, prueba), daemon=True)
    HILO.start()


def ocupado():
    return HILO is not None and HILO.is_alive()


def excluir_numero(numero):
    """Agrega un numero a la lista de exclusion (alguien respondio BAJA)."""
    with lock_excl:
        actual = leer_excluidos()
        if numero in actual:
            return
        actual.add(numero)
        with open(F_OPTOUT, "w", encoding="utf-8") as f:
            f.write("\n".join(sorted(actual)) + "\n")


# ----------------------------------------------------------------- revision de chats (paso 7 del workflow)
def trabajo_revision_cuenta(cta, numeros, campana, navegador_pref):
    """Hilo de UNA cuenta: abre sus chats y lee ticks y respuestas. No escribe nada en WhatsApp."""
    cid, nombre = cta["id"], cta["nombre"]
    driver = None
    try:
        set_cuenta(cid, fase="iniciando", info="")
        with lock_conexion:
            driver, _ = navegador.conectar(cta["perfil"], navegador_pref, cta["puerto"])
        navegador.pestana_unica(driver)
        set_cuenta(cid, fase="esperando_login")
        try:
            sender.esperar_sesion(driver)
        except TimeoutException:
            raise RuntimeError("No inicio sesion en WhatsApp Web (QR sin escanear)")
        set_cuenta(cid, fase="revisando", info="")
        for numero in numeros:
            if DETENER.is_set():
                set_cuenta(cid, fase="detenido")
                return
            try:
                res = sender.revisar_chat(driver, numero)
            except Exception as e:
                res = {"entrega": "error", "respuestas": [], "detalle": str(e).splitlines()[0][:150]}
            campanas.al_revisar_contacto(campana, numero, res)
            with lock:
                ESTADO["hechos"] += 1
                ESTADO["cuentas"][cid]["enviados"] += res["entrega"] not in ("error", "no_valido")
                ESTADO["cuentas"][cid]["errores"] += res["entrega"] == "error"
        set_cuenta(cid, fase="finalizado", info="")
    except Exception as e:
        msg = f"{nombre}: {str(e).splitlines()[0][:250]}"
        set_cuenta(cid, fase="error", info=msg)
        with lock:
            ESTADO["error"] = ESTADO["error"] or msg
    finally:
        if driver:
            navegador.desconectar(driver)


def trabajo_revision(campana, asignacion, navegador_pref):
    fase_final = "error"
    try:
        por_id = {c["id"]: c for c in leer_cuentas()}
        hilos = [threading.Thread(target=trabajo_revision_cuenta, args=(por_id[cid], nums, campana, navegador_pref), daemon=True)
                 for cid, nums in asignacion.items() if cid in por_id]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()
        with lock:
            fases = [c["fase"] for c in ESTADO["cuentas"].values()]
        fase_final = "detenido" if DETENER.is_set() else ("finalizado" if "finalizado" in fases else "error")
    except Exception as e:
        set_estado(error=str(e).splitlines()[0][:300])
    finally:
        set_estado(fase=fase_final, espera=0)
        try:
            with lock:
                instantanea = {"error": ESTADO["error"], "hechos": ESTADO["hechos"], "total": ESTADO["total"]}
            campanas.al_terminar_revision(campana, fase_final, instantanea)
        except Exception as e:
            print("campanas.al_terminar_revision:", e)


def iniciar_revision(campana, asignacion, navegador_pref="auto"):
    """asignacion: {id_cuenta: [numeros]} (cada contacto se revisa desde la cuenta que le escribio)."""
    global HILO
    DETENER.clear()
    cuentas = [c for c in leer_cuentas() if c["id"] in asignacion]
    with lock:
        ESTADO.update(fase="iniciando", total=sum(len(v) for v in asignacion.values()), hechos=0, resultados=[], error="",
                      espera=0, reporte="", info="", campana=campana, pausa_tanda=False,
                      cuentas={c["id"]: {"nombre": c["nombre"], "fase": "pendiente", "info": "", "enviados": 0, "errores": 0, "espera": 0}
                               for c in cuentas})
    HILO = threading.Thread(target=trabajo_revision, args=(campana, asignacion, navegador_pref), daemon=True)
    HILO.start()


# ----------------------------------------------------------------- parseo de peticiones
def _num(d, clave, defecto, minimo=0.0):
    try:
        return max(minimo, float(d.get(clave, defecto)))
    except (TypeError, ValueError):
        return defecto


def modo_rapido(cfg):
    """Pruebas: sin pausas entre mensajes, sin pausa larga, sin horario ni tope por hora ni calentamiento.
    (Se mantiene el tope diario.)"""
    cfg.update(dmin=0.0, dmax=0.0, larga_cada=0, lim_hora=0, horario=False, calent=False)
    return cfg


def parsear_cfg(d):
    adjuntos = [secure_filename(a) for a in d.get("adjuntos", [])]
    adjuntos = [a for a in adjuntos if os.path.exists(os.path.join(UPLOADS, a))]
    dmin = max(1.0, _num(d, "delay_min", 8))
    larga_min = max(1.0, _num(d, "larga_min", 60))
    todas = [c["id"] for c in leer_cuentas()]
    pedidas = d.get("cuentas")
    cuentas = todas[:1] if pedidas is None else [i for i in todas if i in {str(x) for x in pedidas}]
    cfg = {
        "cuentas": cuentas,
        "mensaje": (d.get("mensaje") or "").strip(),
        "adjuntos": adjuntos,
        "dmin": dmin, "dmax": max(dmin, _num(d, "delay_max", 20)),
        "navegador": d.get("navegador", "auto"),
        "pie": bool(d.get("pie", True)),
        "baja": bool(d.get("baja", False)),
        "larga_cada": int(_num(d, "larga_cada", 10)),
        "larga_min": larga_min, "larga_max": max(larga_min, _num(d, "larga_max", 120)),
        "lim_hora": int(_num(d, "lim_hora", 0)),
        "lim_dia": int(_num(d, "lim_dia", 0)),
        "horario": bool(d.get("horario", False)),
        "h_ini": d.get("h_ini") or "08:00", "h_fin": d.get("h_fin") or "20:00",
        "calent": bool(d.get("calentamiento", False)),
        "programado": d.get("programado") or "",
        "campana": d.get("campana") or "",
        "tanda": int(_num(d, "tanda", 0)),
        "rapido": bool(d.get("rapido", False)),
    }
    return modo_rapido(cfg) if cfg["rapido"] else cfg


def parsear_contactos(d, prefijo, omitir_enviados, campana=""):
    enviados = cargar_enviados(campana) if omitir_enviados else set()
    excluidos = leer_excluidos()
    contactos, vistos = [], set()
    omitidos = {"invalidos": 0, "duplicados": 0, "ya_enviados": 0, "excluidos": 0}
    for c in d.get("contactos", []):
        numero = normalizar_numero(c.get("numero"), prefijo)
        if not numero_valido(numero):
            omitidos["invalidos"] += 1
        elif numero in vistos:
            omitidos["duplicados"] += 1
        elif numero in enviados:
            omitidos["ya_enviados"] += 1
        elif numero in excluidos:
            omitidos["excluidos"] += 1
        else:
            vistos.add(numero)
            datos = dict(c.get("datos", {}))
            contactos.append({"numero": numero, "nombre": datos.get("name", ""),
                              "datos": datos, "adjunto": c.get("adjunto", "")})
    return contactos, omitidos


# ----------------------------------------------------------------- rutas
DIST = os.path.join(BASE, "agent-ui", "dist", "agent-ui", "browser")
_AVISO_SIN_BUILD = (
    "<!doctype html><meta charset=utf-8><title>Ethos Send</title><body style='font-family:system-ui;max-width:560px;margin:15vh auto;padding:0 20px'>"
    "<h1>Falta compilar la interfaz</h1><p>Ejecuta <code>cd agent-ui &amp;&amp; npm ci &amp;&amp; npm run build</code> "
    "y recarga, o usa <code>npm start</code> y abre <b>http://localhost:4200</b> (desarrollo).</p></body>"
)


@app.get("/", defaults={"ruta": ""})
@app.get("/<path:ruta>")
def spa(ruta):
    """Sirve el front Angular compilado. Cualquier ruta que no sea un archivo cae en index.html (rutas del SPA).
    Es publico a proposito: solo contiene el codigo de la interfaz; los datos estan detras de /api."""
    if ruta.startswith("api/"):
        return jsonify(error="No existe"), 404
    if not os.path.isfile(os.path.join(DIST, "index.html")):
        return _AVISO_SIN_BUILD, 503
    destino = os.path.join(DIST, ruta)
    if ruta and os.path.isfile(destino):
        resp = send_from_directory(DIST, ruta)
        if "-" in os.path.basename(ruta) and ruta.endswith((".js", ".css", ".woff2")):
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp
    resp = send_from_directory(DIST, "index.html")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.post("/api/contactos")
@exigir("envio.enviar")
def api_contactos():
    archivo = request.files.get("archivo")
    if not archivo:
        return jsonify(error="Falta el archivo"), 400
    try:
        columnas, filas = leer_tabla(archivo.filename, archivo.read())
    except Exception as e:
        return jsonify(error=f"No se pudo leer el archivo: {e}"), 400
    return jsonify(
        columnas=columnas, filas=filas,
        col_numero=detectar(columnas, ["numero", "número", "celular", "phone", "telefono", "teléfono", "movil", "whatsapp"]),
        col_nombre=detectar(columnas, ["name", "nombre"]),
        col_adjunto=detectar(columnas, ["imagen", "archivo", "adjunto", "pdf", "catalogo", "catálogo"]),
    )


@app.post("/api/adjuntos")
@exigir("envio.enviar")
def api_adjuntos():
    guardados = []
    for f in request.files.getlist("archivos"):
        original = secure_filename(f.filename) or "archivo"
        id_ = uuid.uuid4().hex[:8]
        ruta = os.path.join(UPLOADS, f"{id_}_{original}")
        f.save(ruta)
        guardados.append({"id": f"{id_}_{original}", "nombre": f.filename, "tam": os.path.getsize(ruta)})
    return jsonify(adjuntos=guardados)


@app.delete("/api/adjuntos/<id_>")
@exigir("envio.enviar")
def api_borrar_adjunto(id_):
    ruta = os.path.join(UPLOADS, secure_filename(id_))
    if os.path.exists(ruta):
        os.remove(ruta)
    return jsonify(ok=True)


# ----------------------------------------------------------------- envio por un operador (sin gestion)
# Quien tiene envio.enviar pero no envio.operar (rol operador) solo carga contactos, mensaje y adjuntos, y lanza.
# Lo que protege las cuentas (pausas, limites, horario, modo rapido, navegador, programacion) lo decide el servidor:
# el operador suele entrar desde otro equipo o el telefono, y su navegador no debe poder acelerar el envio.
CLAVES_PROTECCION = ("delay_min", "delay_max", "larga_cada", "larga_min", "larga_max", "lim_hora", "lim_dia",
                     "calentamiento", "horario", "h_ini", "h_fin", "rapido", "navegador", "programado", "tanda")


def gestiona_envio():
    return solicitante_actual().puede("envio.operar")


def cuerpo_operador(d):
    """El cuerpo que manda el operador, con la proteccion del servidor en lugar de la suya.
    Sin `cuentas`, se envia con las cuentas que tienen un numero vinculado (o la cuenta 1 si ninguna lo tiene)."""
    d = {k: v for k, v in (d or {}).items() if k not in CLAVES_PROTECCION}
    d.update(config.leer().get("envio_operador") or {})
    d.update(rapido=False, navegador="auto", programado="", tanda=TANDA_INICIAL)
    if not d.get("cuentas"):
        cuentas = leer_cuentas()
        d["cuentas"] = [c["id"] for c in cuentas if c.get("telefono")] or [cuentas[0]["id"]]
    return d


CFG_PROTECCION = ("dmin", "dmax", "larga_cada", "larga_min", "larga_max", "lim_hora", "lim_dia", "horario",
                  "h_ini", "h_fin", "calent", "rapido", "navegador", "tanda")


def proteger_cfg(cfg):
    """Para reanudar o reintentar como operador: la cola guardada pudo lanzarla otra persona en modo rapido."""
    perfil = parsear_cfg(cuerpo_operador({"cuentas": cfg.get("cuentas")}))
    return dict(cfg, **{k: perfil[k] for k in CFG_PROTECCION})


def progreso_publico():
    """Avance del envio sin datos de contactos: lo unico que ve quien no tiene envio.detalle.
    Si lo que corre es una campana del workflow, solo se dice que el equipo esta ocupado."""
    with lock:
        e = {k: ESTADO[k] for k in ("fase", "total", "hechos", "espera", "info", "error", "campana", "pausa_tanda")}
        conteo = {}
        for r in ESTADO["resultados"]:
            conteo[r["estado"]] = conteo.get(r["estado"], 0) + 1
        sesion = any(c["fase"] == "esperando_login" for c in ESTADO["cuentas"].values())
    if e["campana"]:
        return {"fase": e["fase"], "ajeno": True}
    total, hechos = e["total"] or 0, e["hechos"] or 0
    return {
        "fase": e["fase"], "ajeno": False, "total": total, "hechos": hechos,
        "porcentaje": round(hechos * 100 / total) if total else 0,
        "enviados": conteo.get("ENVIADO", 0), "errores": conteo.get("ERROR", 0),
        "no_validos": conteo.get("NO_VALIDO", 0), "excluidos": conteo.get("EXCLUIDO", 0),
        "espera": e["espera"], "info": e["info"], "error": e["error"], "pausa_tanda": e["pausa_tanda"],
        "esperando_sesion": sesion,
    }


@app.post("/api/iniciar")
@exigir("envio.enviar")
def api_iniciar():
    if ocupado():
        return jsonify(error="Ya hay un envio en curso"), 409
    if config.leer().get("bloquear_envio_manual"):
        return jsonify(error="El envío manual está deshabilitado: usa una campaña aprobada en /campanas"), 403
    d = request.get_json(force=True)
    if not gestiona_envio():
        d = cuerpo_operador(d)
    cfg = parsear_cfg(d)
    cfg["campana"] = ""  # el envio libre nunca se hace pasar por una campana aprobada
    if not cfg["cuentas"]:
        return jsonify(error="Selecciona al menos una cuenta de envio"), 400
    contactos, omitidos = parsear_contactos(d, re.sub(r"\D", "", str(d.get("prefijo", ""))), d.get("omitir_enviados", True))
    if not cfg["mensaje"] and not cfg["adjuntos"] and not any(c["adjunto"] for c in contactos):
        return jsonify(error="Escribe un mensaje o agrega al menos un adjunto"), 400
    if not contactos:
        return jsonify(error="No hay contactos validos por enviar", omitidos=omitidos), 400
    iniciar_trabajo(contactos, cfg)
    nombres = [c["nombre"] for c in cuentas_de_cfg(cfg)]
    return jsonify(ok=True, total=len(contactos), omitidos=omitidos, cuentas=nombres)


@app.post("/api/prueba")
@exigir("envio.enviar")
def api_prueba():
    """Envia el mensaje solo al numero de prueba, usando los datos del primer contacto."""
    if ocupado():
        return jsonify(error="Ya hay un envio en curso"), 409
    d = request.get_json(force=True)
    prefijo = re.sub(r"\D", "", str(d.get("prefijo", "")))
    numero = normalizar_numero(d.get("numero_prueba"), prefijo)
    if not numero_valido(numero):
        return jsonify(error="Numero de prueba invalido"), 400
    if not gestiona_envio():
        d = cuerpo_operador(d)
    cfg = parsear_cfg(d)
    cfg["campana"] = ""
    if not cfg["cuentas"]:
        return jsonify(error="Selecciona al menos una cuenta de envio"), 400
    cfg["cuentas"] = cfg["cuentas"][:1]  # la prueba sale por una sola cuenta
    base = (d.get("contactos") or [{}])[0]
    datos = dict(base.get("datos", {}))
    contacto = {"numero": numero, "nombre": datos.get("name", ""), "datos": datos, "adjunto": base.get("adjunto", "")}
    if not cfg["mensaje"] and not cfg["adjuntos"] and not contacto["adjunto"]:
        return jsonify(error="Escribe un mensaje o agrega un adjunto"), 400
    iniciar_trabajo([contacto], cfg, prueba=True)
    return jsonify(ok=True)


@app.post("/api/reintentar")
@exigir("envio.enviar")
def api_reintentar():
    if ocupado():
        return jsonify(error="Ya hay un envio en curso"), 409
    with lock:
        errores = [r["numero"] for r in ESTADO["resultados"] if r["estado"] == "ERROR"]
    contactos = [ULTIMA["contactos"][n] for n in errores if n in ULTIMA["contactos"]]
    if not contactos or not ULTIMA["cfg"]:
        return jsonify(error="No hay errores para reintentar"), 400
    cfg = dict(ULTIMA["cfg"], programado="")
    if not gestiona_envio():
        cfg = proteger_cfg(cfg)
    iniciar_trabajo(contactos, cfg)  # conserva cfg["campana"]: los reintentos de una campana siguen siendo suyos
    return jsonify(ok=True, total=len(contactos))


@app.get("/api/cola")
@exigir("envio.ver")
def api_cola():
    """`pendientes` = cola del envio manual. Las campanas tienen su propia cola (se ven en /campanas)."""
    colas = [] if ocupado() else colas_pendientes()
    return jsonify(pendientes=sum(c["pendientes"] for c in colas if not c["campana"]), colas=colas)


@app.post("/api/reanudar")
@exigir("envio.enviar")
def api_reanudar():
    if ocupado():
        return jsonify(error="Ya hay un envio en curso"), 409
    cola = leer_json(F_COLA, None)
    if not cola or not cola.get("contactos"):
        return jsonify(error="No hay envio pendiente"), 400
    cfg = cfg_reanudar(dict(cola["cfg"], campana=""))
    if not gestiona_envio():
        cfg = proteger_cfg(cfg)
    iniciar_trabajo(cola["contactos"], cfg)
    return jsonify(ok=True, total=len(cola["contactos"]))


@app.delete("/api/cola")
@exigir("envio.enviar")
def api_descartar_cola():
    if os.path.exists(F_COLA):
        os.remove(F_COLA)
    return jsonify(ok=True)


@app.post("/api/detener")
@exigir("envio.enviar")
def api_detener():
    with lock:
        campana = ESTADO["campana"]
    if campana and ocupado() and not solicitante_actual().puede("campanas.aprobar"):
        return jsonify(error="Lo que está en curso es una campaña aprobada: solo un aprobador puede detenerla"), 403
    DETENER.set()
    return jsonify(ok=True)


@app.get("/api/estado")
@exigir("envio.detalle")
def api_estado():
    """Estado completo: cada contacto con su numero y resultado. El operador usa /api/progreso."""
    with lock:
        return jsonify(ESTADO)


@app.get("/api/progreso")
@exigir("envio.ver")
def api_progreso():
    """Porcentaje y totales del envio, sin numeros ni nombres: para la pantalla del operador."""
    return jsonify(progreso_publico())


# --- cuentas de envio
lock_verificar = threading.Lock()


def _cuenta(id_):
    return next((c for c in leer_cuentas() if c["id"] == id_), None)


def _publica(c):
    return {"id": c["id"], "nombre": c["nombre"], "telefono": c.get("telefono", ""), "abierto": bool(navegador.puerto_activo(c["puerto"]))}


@app.get("/api/cuentas")
@exigir("envio.ver")
def api_cuentas():
    return jsonify([_publica(c) for c in leer_cuentas()])


@app.post("/api/cuentas")
@exigir("envio.operar")
def api_agregar_cuenta():
    d = request.get_json(force=True)
    cuentas = leer_cuentas()
    nuevo_id = str(max(int(c["id"]) for c in cuentas) + 1)
    nombre = (d.get("nombre") or "").strip() or f"Cuenta {nuevo_id}"
    if any(c["nombre"].lower() == nombre.lower() for c in cuentas):
        return jsonify(error="Ya existe una cuenta con ese nombre"), 400
    cuentas.append({"id": nuevo_id, "nombre": nombre, "puerto": max(c["puerto"] for c in cuentas) + 1,
                    "telefono": re.sub(r"\D", "", str(d.get("telefono", "")))})
    guardar_cuentas(cuentas)
    return jsonify(ok=True, id=nuevo_id)


@app.post("/api/cuentas/<id_>")
@exigir("envio.operar")
def api_editar_cuenta(id_):
    """Renombrar la cuenta o anotar su numero a mano (el numero tambien se detecta solo al verificar)."""
    d = request.get_json(force=True)
    cuentas = leer_cuentas()
    cta = next((c for c in cuentas if c["id"] == id_), None)
    if not cta:
        return jsonify(error="Cuenta no encontrada"), 404
    if "nombre" in d:
        nombre = (d["nombre"] or "").strip()
        if not nombre:
            return jsonify(error="El nombre no puede quedar vacío"), 400
        if any(c["nombre"].lower() == nombre.lower() and c["id"] != id_ for c in cuentas):
            return jsonify(error="Ya existe una cuenta con ese nombre"), 400
        cta["nombre"] = nombre
    if "telefono" in d:
        cta["telefono"] = re.sub(r"\D", "", str(d["telefono"] or ""))
    guardar_cuentas(cuentas)
    return jsonify(ok=True)


@app.delete("/api/cuentas/<id_>")
@exigir("envio.operar")
def api_quitar_cuenta(id_):
    if ocupado():
        return jsonify(error="No se pueden quitar cuentas durante un envio"), 409
    cuentas = leer_cuentas()
    if len(cuentas) <= 1:
        return jsonify(error="Debe quedar al menos una cuenta"), 400
    guardar_cuentas([c for c in cuentas if c["id"] != id_])  # el perfil (sesion) queda en disco
    return jsonify(ok=True)


@app.post("/api/cuentas/<id_>/abrir")
@exigir("envio.operar")
def api_abrir_cuenta(id_):
    """Abre el navegador de la cuenta para vincular el numero (QR) o revisar su sesion."""
    cta = _cuenta(id_)
    if not cta:
        return jsonify(error="Cuenta no encontrada"), 404
    d = request.get_json(silent=True) or {}
    try:
        nuevo = navegador.abrir(cta["perfil"], d.get("navegador", "auto"), cta["puerto"])
        if not nuevo and not ocupado():  # ya estaba abierto: se asegura que tenga una pestana de WhatsApp
            with lock_conexion:
                driver, _ = navegador.conectar(cta["perfil"], d.get("navegador", "auto"), cta["puerto"])
            try:
                navegador.asegurar_whatsapp(driver)
            finally:
                navegador.desconectar(driver)
    except Exception as e:
        return jsonify(error=str(e)), 500
    return jsonify(ok=True, ya_abierto=not nuevo)


@app.post("/api/cuentas/<id_>/verificar")
@exigir("envio.operar")
def api_verificar_cuenta(id_):
    """Lee la sesion de WhatsApp Web de esa cuenta: si esta vinculada y que numero es (se guarda).
    estado: cerrada | sin_whatsapp | esperando_qr | cargando | vinculada | verificando | error"""
    cta = _cuenta(id_)
    if not cta:
        return jsonify(error="Cuenta no encontrada"), 404
    if not navegador.puerto_activo(cta["puerto"]):
        return jsonify(estado="cerrada", telefono=cta.get("telefono", ""))
    if ocupado():
        return jsonify(error="Hay un envío o una revisión en curso: verifica cuando termine"), 409
    if not lock_verificar.acquire(blocking=False):
        return jsonify(estado="verificando", telefono=cta.get("telefono", ""))
    driver = None
    try:
        d = request.get_json(silent=True) or {}
        with lock_conexion:
            driver, _ = navegador.conectar(cta["perfil"], d.get("navegador", "auto"), cta["puerto"])
        info = sender.leer_sesion(driver)
    except Exception as e:
        return jsonify(estado="error", detalle=str(e).splitlines()[0][:200], telefono=cta.get("telefono", ""))
    finally:
        if driver:
            navegador.desconectar(driver)
        lock_verificar.release()
    if info["telefono"]:
        cuentas = leer_cuentas()
        for c in cuentas:
            if c["id"] == id_:
                c["telefono"] = info["telefono"]
        guardar_cuentas(cuentas)
    return jsonify(estado=info["estado"], telefono=info["telefono"] or cta.get("telefono", ""))


# --- plantillas
@app.get("/api/plantillas")
@exigir("envio.ver")
def api_plantillas():
    return jsonify(leer_json(F_PLANTILLAS, []))


@app.post("/api/plantillas")
@exigir("envio.operar")
def api_guardar_plantilla():
    d = request.get_json(force=True)
    nombre = (d.get("nombre") or "").strip()
    if not nombre:
        return jsonify(error="Ponle un nombre a la plantilla"), 400
    plantillas = [p for p in leer_json(F_PLANTILLAS, []) if p["nombre"] != nombre]
    plantillas.append({"nombre": nombre, "mensaje": d.get("mensaje", ""), "adjuntos": d.get("adjuntos", [])})
    escribir_json(F_PLANTILLAS, sorted(plantillas, key=lambda p: p["nombre"].lower()))
    return jsonify(ok=True)


@app.delete("/api/plantillas/<nombre>")
@exigir("envio.operar")
def api_borrar_plantilla(nombre):
    plantillas = [p for p in leer_json(F_PLANTILLAS, []) if p["nombre"] != nombre]
    escribir_json(F_PLANTILLAS, plantillas)
    return jsonify(ok=True)


# --- lista de exclusion
@app.get("/api/excluidos")
@exigir("envio.ver")
def api_excluidos():
    return jsonify(numeros=sorted(leer_excluidos()))


@app.post("/api/excluidos")
@exigir("envio.operar")
def api_guardar_excluidos():
    d = request.get_json(force=True)
    numeros = {re.sub(r"\D", "", n) for n in re.split(r"[\n,;]+", d.get("texto", ""))}
    guardar_excluidos({n for n in numeros if n})
    return jsonify(ok=True)


# --- historial de reportes
@app.get("/api/reportes")
@exigir("reportes.ver")
def api_reportes():
    salida = []
    if os.path.isdir(REPORTES):
        for nombre in sorted(os.listdir(REPORTES), reverse=True):
            if not nombre.endswith(".xlsx"):
                continue
            item = {"nombre": nombre}
            try:
                ws = load_workbook(os.path.join(REPORTES, nombre), read_only=True)["Resumen"]
                v = {r[0]: r[1] for r in ws.iter_rows(values_only=True) if r and r[0]}
                item.update(inicio=v.get("Inicio"), total=v.get("Total de contactos"),
                            enviados=v.get("Enviados correctamente"), errores=v.get("Con error"),
                            pendientes=v.get("Pendientes (no procesados)"))
            except Exception:
                pass
            salida.append(item)
    return jsonify(salida[:50])


@app.get("/api/reporte/<nombre>")
@exigir("reportes.ver")
def api_reporte(nombre):
    return send_from_directory(REPORTES, secure_filename(nombre), as_attachment=True)


# ----------------------------------------------------------------- workflow de campanas
class _Deps:
    """Lo que campanas.py necesita de este modulo (se inyecta para no importar app.py de vuelta)."""
    leer_tabla = staticmethod(leer_tabla)
    detectar = staticmethod(detectar)
    parsear_contactos = staticmethod(parsear_contactos)
    parsear_cfg = staticmethod(parsear_cfg)
    resolver_adjuntos_contacto = staticmethod(resolver_adjuntos_contacto)
    iniciar_trabajo = staticmethod(iniciar_trabajo)
    iniciar_revision = staticmethod(iniciar_revision)
    excluir_numero = staticmethod(excluir_numero)
    ocupado = staticmethod(ocupado)
    leer_cuentas = staticmethod(leer_cuentas)
    leer_log = staticmethod(leer_log)
    leer_excluidos = staticmethod(leer_excluidos)
    guardar_cola = staticmethod(guardar_cola)
    personalizar = staticmethod(personalizar)
    leer_json = staticmethod(leer_json)
    escribir_json = staticmethod(escribir_json)
    detener = staticmethod(lambda: DETENER.set())
    UPLOADS = UPLOADS
    REPORTES = REPORTES
    F_PLANTILLAS = F_PLANTILLAS
    CALENTAMIENTO = CALENTAMIENTO
    TANDA_INICIAL = TANDA_INICIAL
    LINEA_BAJA = LINEA_BAJA

    @staticmethod
    def estado():
        with lock:
            return {k: ESTADO[k] for k in ("fase", "total", "hechos", "campana", "error", "info")}


campanas.configurar(_Deps)
app.register_blueprint(rutas_identidad.bp)
app.register_blueprint(campanas.bp)
seguridad.instalar(app)   # puerta global: todo /api exige testigo salvo login, refresh, marca y salud


if __name__ == "__main__":
    estado_identidad = identidad.preparar()
    if not estado_identidad["usuarios"]:
        print("\n*** Aun no hay usuarios. Crea el primero con:\n"
              f"    python -m identidad.cli crear-usuario --empresa {estado_identidad['empresa']} --email TU@CORREO --nombre TuNombre --rol admin\n")
    migrar_log()
    campanas.iniciar_fondo()
    host = os.environ.get("ETHOS_HOST", "127.0.0.1")
    puerto = int(os.environ.get("ETHOS_PORT", "5055"))
    if os.environ.get("ETHOS_ABRIR_NAVEGADOR", "1") == "1":
        threading.Timer(1.0, lambda: webbrowser.open(f"http://localhost:{puerto}")).start()
    if os.environ.get("ETHOS_SERVIDOR") == "waitress":
        # Un solo proceso a proposito: el estado del envio, la cola y los hilos de fondo viven en memoria.
        from waitress import serve
        serve(app, host=host, port=puerto, threads=int(os.environ.get("ETHOS_HILOS", "16")))
    else:
        app.run(host=host, port=puerto, debug=False, threaded=True)
