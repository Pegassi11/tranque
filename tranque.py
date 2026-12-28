#!/usr/bin/env python3
# Alerta de tranque en la Vía Domingo Díaz, sentido Tocumen (el de la tarde).
# Consulta Google Routes y manda un aviso cuando cambia el color:
#   amarilla = se está poniendo feo, roja = tranque, verde = despejó.
# El horario lo pone cron: cada 4 min de 13:00 a 18:56, todos los días = 90 consultas.
# Google Demo Key: máximo 100 consultas al día (el 13/12 cortó en la 95: no pasar de 95).

import csv
import datetime
import json
import os
import smtplib
from email.message import EmailMessage
import urllib.parse
import urllib.request

# --- Configuración ---
# El tramo de la Domingo Díaz sentido Tocumen (~608 m, recto) que pasa por el paso a desnivel:
# la vía va por abajo y la rotonda queda arriba, a nivel de calle.
# Puntos elegidos por Alfredo, un poco adentro de los extremos del tramo (lejos de las rampas).
G_ORIGEN = (9.0294173, -79.4930879)
G_DESTINO = (9.0325342, -79.4885305)
RUMBO = 55                 # hacia dónde va el carro: 55° = noreste (0° = norte)

# Ratio = tiempo sin tráfico / tiempo con tráfico. 1.0 = fluido, 0.2 = tranque fuerte.
# Una sola línea (decidido 16/12, sin red de seguridad): 3 caídas para la roja, 2 arriba para el verde.
LINEA = 0.45

ESTADO = os.path.expanduser("~/tranque_estado.json")     # memoria entre una revisión y otra
REGISTRO = os.path.expanduser("~/tranque_registro.csv")  # historial (lo usa grafica.py)
CRUDO = os.path.expanduser("~/tranque_crudo.jsonl")      # la respuesta de Google tal cual, una línea por consulta

# Las llaves NO van en el código: se leen de variables de entorno (~/.tranque.env).
GOOGLE_KEY = os.environ.get("GOOGLE_KEY")
WA_PHONE = os.environ.get("WHATSAPP_PHONE")    # tu número con código de país, ej. 507XXXXXXXX
WA_KEY = os.environ.get("CALLMEBOT_KEY")       # la llave que te da CallMeBot
NTFY_TOPIC = os.environ.get("NTFY_TOPIC")      # tema de ntfy (notificaciones push al celular)
GMAIL_USER = os.environ.get("GMAIL_USER")      # cuenta de Gmail SOLO para el servidor (la que envía)
GMAIL_APP_PASS = os.environ.get("GMAIL_APP_PASS")  # contraseña de aplicación (16 letras), NO tu contraseña real
ALERTA_PARA = os.environ.get("ALERTA_PARA") or GMAIL_USER  # tu correo principal (el que recibe)


def ratio_google():
    """Devuelve (ratio, segundos con tráfico, segundos sin tráfico, metros, etiqueta de Google).
    Antes de convertir nada, guarda la respuesta cruda en CRUDO (por si algún día hay que recalcular)."""
    def punto(lat, lng):
        # heading = rumbo: le dice a Google en qué sentido vamos, para que no agarre el carril contrario
        return {"location": {"latLng": {"latitude": lat, "longitude": lng}, "heading": RUMBO}}
    cuerpo = json.dumps({
        "origin": punto(*G_ORIGEN),
        "destination": punto(*G_DESTINO),
        "travelMode": "DRIVE",
        "routingPreference": "TRAFFIC_AWARE",
        "extraComputations": ["TRAFFIC_ON_POLYLINE"],  # la etiqueta NORMAL / SLOW / TRAFFIC_JAM
    }).encode()
    req = urllib.request.Request(
        "https://routes.googleapis.com/directions/v2:computeRoutes",
        data=cuerpo,
        headers={
            "Content-Type": "application/json",
            "X-Goog-Api-Key": GOOGLE_KEY,
            "X-Goog-FieldMask": ("routes.duration,routes.staticDuration,routes.distanceMeters,"
                                 "routes.polyline.encodedPolyline,routes.travelAdvisory.speedReadingIntervals"),
        },
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        crudo = r.read().decode("utf-8")
    with open(CRUDO, "a", encoding="utf-8") as f:
        f.write(json.dumps({"fecha_hora": datetime.datetime.now().isoformat(timespec="seconds"),
                            "respuesta": json.loads(crudo)}, ensure_ascii=False) + "\n")
    ruta = json.loads(crudo)["routes"][0]
    con_trafico = float(ruta["duration"].rstrip("s"))
    sin_trafico = float(ruta["staticDuration"].rstrip("s"))
    metros = ruta.get("distanceMeters")
    # El tramo es recto: Google lo trata como un solo pedazo, así que hay una sola etiqueta.
    tramos = ruta.get("travelAdvisory", {}).get("speedReadingIntervals", [])
    etiqueta = "/".join(t.get("speed", "?") for t in tramos)
    return sin_trafico / con_trafico, con_trafico, sin_trafico, metros, etiqueta


def nuevo_color(estado, ratio):
    """La regla de los 3 colores (con histéresis: cuesta más entrar que quedarse).
      1ª lectura bajo 0.45: sigue verde.
      2ª más baja (también bajo 0.45): amarilla.
      Estando en amarilla, más baja otra vez (y la anterior también bajo 0.45): roja.
      Si sube pero no pasa de 0.45, no cambia. Si pasa arriba de 0.45, la cuenta de caídas vuelve a empezar.
      Para volver a verde (espejo de la bajada, 16/12 14:50): la anterior arriba de 0.45 y la actual
      arriba de 0.45 Y más alta. Si sube y baja arriba de la línea, mantiene el color.
    Recibe la memoria y la lectura nueva; devuelve el color nuevo.
    También guarda en la memoria la lectura anterior."""
    color = estado["color"]
    anterior = estado["anterior"]
    # "baja" = está bajo la línea y más bajo que la lectura anterior
    baja = anterior is not None and ratio < LINEA and ratio < anterior
    anterior_bajo = anterior is not None and anterior < LINEA
    # "sube" = está arriba de la línea y más alto que la lectura anterior
    sube = anterior is not None and ratio > LINEA and ratio > anterior
    anterior_arriba = anterior is not None and anterior > LINEA
    estado.pop("arriba", None)  # ya no se usa (era el conteo de la regla anterior)
    estado["anterior"] = ratio

    if color == "verde" and baja and anterior_bajo:
        return "amarilla"    # 2 seguidas bajo la línea y la segunda más baja (una sola no cuenta)
    if color == "amarilla" and baja and anterior_bajo:
        return "roja"        # corregido 16/12 14:32: la anterior también tiene que estar bajo la línea
    if color != "verde" and sube and anterior_arriba:
        return "verde"       # 2 seguidas arriba de la línea y la segunda más alta (roja -> verde directo)
    return color


PAGINA = "https://tranque.duckdns.org"


def avisar(asunto, cuerpo):
    """Manda el aviso por todos los canales configurados (Gmail, ntfy y/o WhatsApp).
    El asunto va corto porque es lo que se ve en la notificación del celular."""
    texto = asunto + "\n" + cuerpo
    if bool(GMAIL_USER) != bool(GMAIL_APP_PASS):
        # Lección del 09/12: si falta una de las dos, avisar en el log en vez de callarse.
        print("OJO: Gmail a medio configurar (falta GMAIL_USER o GMAIL_APP_PASS); no se envió correo")
    if GMAIL_USER and GMAIL_APP_PASS:
        msg = EmailMessage()
        msg["Subject"] = asunto
        msg["From"] = GMAIL_USER
        msg["To"] = ALERTA_PARA
        msg.set_content(cuerpo + "\n\nVer la gráfica: " + PAGINA + "\n\nEnviado por tranque.py desde tu servidor en Azure.")
        # Puerto 587 + STARTTLS: la conexión se cifra antes de mandar la contraseña.
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as smtp:
            smtp.starttls()
            smtp.login(GMAIL_USER, GMAIL_APP_PASS)
            smtp.send_message(msg)
    if NTFY_TOPIC:
        req = urllib.request.Request("https://ntfy.sh/" + NTFY_TOPIC, data=texto.encode("utf-8"),
                                     headers={"Title": "Tranque Domingo Diaz", "Priority": "high", "Click": PAGINA})
        urllib.request.urlopen(req, timeout=20)
    if WA_PHONE and WA_KEY:
        url = "https://api.callmebot.com/whatsapp.php?" + urllib.parse.urlencode(
            {"phone": WA_PHONE, "text": texto, "apikey": WA_KEY})
        urllib.request.urlopen(url, timeout=30)


def legible(segundos):
    """75 -> '1 min 15 s', 38 -> '38 s'."""
    segundos = round(segundos)
    if segundos < 60:
        return f"{segundos} s"
    return f"{segundos // 60} min {segundos % 60:02d} s"


def cargar_estado(hoy):
    """La memoria de la revisión anterior. Cada día empieza en verde."""
    nuevo = {"fecha": hoy, "color": "verde", "anterior": None, "inicio": None}
    try:
        with open(ESTADO) as f:
            estado = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return nuevo
    if estado.get("fecha") != hoy or "color" not in estado:
        return nuevo  # otro día, o la memoria del script viejo
    return estado


def registrar(ahora, ratio, color, con, sin, metros, etiqueta):
    """Guarda una línea por revisión. Desde el 16/12 también los segundos, la distancia y los km/h,
    para ver si staticDuration cambia y poder trabajar en tiempo o velocidad en vez de ratio."""
    kmh = round(metros / con * 3.6, 1) if metros and con else ""
    nuevo = not os.path.exists(REGISTRO)
    with open(REGISTRO, "a", newline="") as f:
        w = csv.writer(f)
        if nuevo:
            w.writerow(["fecha_hora", "google", "color", "seg_trafico", "seg_sin_trafico", "metros", "kmh",
                        "etiqueta_google"])
        w.writerow([ahora.isoformat(timespec="minutes"), ratio, color, round(con), round(sin), metros or "", kmh,
                    etiqueta])


MENSAJES = {
    "amarilla": "🟡 Se está poniendo feo",
    "roja": "🔴 Tranque",
    "verde": "🟢 Despejó",
}


def main():
    ahora = datetime.datetime.now()
    if not GOOGLE_KEY:
        print("Falta GOOGLE_KEY en ~/.tranque.env")
        return
    try:
        ratio, con, sin, metros, etiqueta = ratio_google()
    except Exception as e:
        print(f"{ahora:%Y-%m-%d %H:%M:%S} Google falló: {e}")
        return
    ratio = round(ratio, 2)

    estado = cargar_estado(ahora.date().isoformat())
    antes = estado["color"]
    despues = nuevo_color(estado, ratio)

    if despues != antes:
        tiempos = f"Pasar el tramo toma ~{legible(con)} (normal: {legible(sin)}). Ratio {ratio}."
        if antes == "verde":
            estado["inicio"] = f"{ahora:%H:%M}"
        if despues == "verde":
            duro = ""
            if estado.get("inicio"):
                h, m = map(int, estado["inicio"].split(":"))
                minutos = int((ahora - ahora.replace(hour=h, minute=m, second=0, microsecond=0)).total_seconds() // 60)
                duro = f"\nEmpezó a las {estado['inicio']} y duró ~{minutos} min."
            estado["inicio"] = None
            cuerpo = tiempos + duro
        else:
            cuerpo = tiempos + f"\nSe empezó a poner lento a las {estado['inicio']}."
        try:
            avisar(f"{MENSAJES[despues]} en la Domingo Díaz, {ahora:%H:%M}", cuerpo)
        except Exception as e:
            print("No se pudo mandar el aviso:", e)  # igual se guarda la lectura
        # Notificación del botón "Avisarme": en cada cambio de color, igual que el correo.
        try:
            from avisos.enviar import notificar
            print(notificar(f"{MENSAJES[despues]} en la Domingo Díaz", cuerpo))
        except Exception as e:
            print("No se pudo mandar la notificación:", e)
    estado["color"] = despues

    with open(ESTADO, "w") as f:
        json.dump(estado, f)
    registrar(ahora, ratio, despues, con, sin, metros, etiqueta)
    cambio = f" ({antes} -> {despues}, aviso enviado)" if despues != antes else ""
    print(f"{ahora:%Y-%m-%d %H:%M:%S} google={ratio} seg={con:.0f}/{sin:.0f} m={metros} {etiqueta} color={despues}{cambio}")


if __name__ == "__main__":
    main()
