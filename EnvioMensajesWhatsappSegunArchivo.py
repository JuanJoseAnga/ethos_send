import argparse
import csv
import os
import random
import re
import time
from datetime import datetime
from urllib.parse import quote

from selenium import webdriver
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from webdriver_manager.chrome import ChromeDriverManager

# Selectores (atributos estables, sin rutas absolutas)
XPATH_CAJA_MENSAJE = '//footer//div[@contenteditable="true"][@role="textbox"]'
XPATH_POPUP = '//div[@data-animate-modal-popup="true"] | //div[@role="dialog"]'
XPATH_PENDIENTE = '//span[@data-icon="msg-time"]'  # reloj: mensaje aun no enviado

CAMPOS_LOG = ["NumeroCelular", "Estado", "Detalle", "FechaHora"]


def cargar_enviados(ruta_log):
    """Devuelve el conjunto de numeros ya enviados, para no repetirlos al relanzar."""
    enviados = set()
    if os.path.exists(ruta_log):
        with open(ruta_log, newline="", encoding="utf-8") as f:
            for fila in csv.DictReader(f, delimiter=";"):
                if fila.get("Estado") == "ENVIADO":
                    enviados.add(fila["NumeroCelular"])
    return enviados


def registrar(ruta_log, numero, estado, detalle=""):
    """Agrega una linea al log de resultados."""
    nuevo = not os.path.exists(ruta_log)
    with open(ruta_log, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CAMPOS_LOG, delimiter=";")
        if nuevo:
            writer.writeheader()
        writer.writerow({
            "NumeroCelular": numero,
            "Estado": estado,
            "Detalle": detalle,
            "FechaHora": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })


def normalizar_numero(numero):
    """Deja solo digitos (con codigo de pais)."""
    return re.sub(r"\D", "", numero)


def enviar_uno(driver, numero, mensaje, timeout_chat=60, timeout_envio=60):
    """Envia un mensaje. Retorna (estado, detalle)."""
    driver.get(f"https://web.whatsapp.com/send?phone={numero}&text={quote(mensaje)}")

    # Esperar a que aparezca la caja de mensaje O un popup (numero invalido)
    def caja_o_popup(d):
        cajas = d.find_elements(By.XPATH, XPATH_CAJA_MENSAJE)
        if cajas:
            return ("caja", cajas[0])
        popups = d.find_elements(By.XPATH, XPATH_POPUP)
        if popups and popups[0].text.strip():
            return ("popup", popups[0])
        return False

    try:
        tipo, elemento = WebDriverWait(driver, timeout_chat).until(caja_o_popup)
    except TimeoutException:
        return "ERROR", "No cargo el chat (timeout)"

    if tipo == "popup":
        return "NO_VALIDO", elemento.text.strip().replace("\n", " ")[:150]

    caja = elemento
    # Dar un instante para que el texto prellenado se cargue en la caja
    try:
        WebDriverWait(driver, 10).until(lambda d: caja.text.strip() != "")
    except TimeoutException:
        return "ERROR", "El mensaje no se cargo en la caja de texto"

    caja.send_keys(Keys.ENTER)

    # Confirmar envio: la caja queda vacia y no hay mensajes con reloj pendiente
    try:
        WebDriverWait(driver, timeout_envio).until(
            lambda d: caja.text.strip() == ""
            and not d.find_elements(By.XPATH, XPATH_PENDIENTE)
        )
    except TimeoutException:
        return "ERROR", "No se pudo confirmar el envio (timeout)"

    return "ENVIADO", ""


def main():
    parser = argparse.ArgumentParser(description="Envio masivo por WhatsApp Web")
    parser.add_argument("--csv", default="Plantilla_Envio_Chats_WhatsApp.csv", help="CSV de entrada (separador ;)")
    parser.add_argument("--log", default="resultados_envio.csv", help="CSV de resultados")
    parser.add_argument("--min-pausa", type=float, default=8, help="Pausa minima entre mensajes (s)")
    parser.add_argument("--max-pausa", type=float, default=20, help="Pausa maxima entre mensajes (s)")
    parser.add_argument("--limite", type=int, default=200, help="Maximo de mensajes por ejecucion")
    args = parser.parse_args()

    # Leer y validar el CSV
    filas = []
    with open(args.csv, newline="", encoding="utf-8") as f:
        for n, row in enumerate(csv.DictReader(f, delimiter=";"), start=2):
            numero = normalizar_numero(row.get("NumeroCelular", ""))
            mensaje = (row.get("MensajePersonalizado") or "").strip()
            if not numero or not mensaje:
                print(f"Fila {n} omitida (numero o mensaje vacio)")
                continue
            filas.append((numero, mensaje))

    enviados = cargar_enviados(args.log)
    pendientes = [(n, m) for n, m in filas if n not in enviados]
    print(f"{len(filas)} filas validas, {len(enviados)} ya enviadas, {len(pendientes)} pendientes")
    if not pendientes:
        return

    options = webdriver.ChromeOptions()
    options.add_argument(f"user-data-dir={os.path.join(os.getcwd(), 'whatsapp_user_data')}")
    # Aceptar el aviso "salir del sitio?" que aparece al navegar con texto prellenado
    options.set_capability("unhandledPromptBehavior", "accept")

    driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=options)

    try:
        print("Abriendo WhatsApp Web (escanea el QR si es necesario)...")
        driver.get("https://web.whatsapp.com/")
        # Espera hasta que la sesion este lista (aparece la lista de chats)
        WebDriverWait(driver, 300).until(
            EC.presence_of_element_located((By.XPATH, '//div[@id="pane-side"]'))
        )

        total = min(len(pendientes), args.limite)
        for i, (numero, mensaje) in enumerate(pendientes[:total], start=1):
            print(f"[{i}/{total}] Enviando a {numero}...")
            try:
                estado, detalle = enviar_uno(driver, numero, mensaje)
            except Exception as e:  # un fallo no detiene el resto
                estado, detalle = "ERROR", str(e).splitlines()[0][:150]

            registrar(args.log, numero, estado, detalle)
            print(f"    -> {estado} {detalle}")

            if i < total:
                time.sleep(random.uniform(args.min_pausa, args.max_pausa))

        if len(pendientes) > total:
            print(f"Limite de {args.limite} alcanzado; quedan {len(pendientes) - total} pendientes.")
    finally:
        driver.quit()


if __name__ == "__main__":
    main()
