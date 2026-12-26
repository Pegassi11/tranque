#!/usr/bin/env python3
"""Manda la notificación a todos los que tocaron "Avisarme".

El texto se publica en aviso.json y a cada celular se le manda solo un "toque" vacío:
al recibirlo, sw.js lee aviso.json y muestra la notificación.
Probar a mano:  python3 ~/avisos/enviar.py "Prueba" "Hola desde el servidor"
"""
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from recibir import CARPETA, SUSCRITOS, cambiar, direccion_valida

LLAVE = os.path.join(CARPETA, "vapid.pem")   # privada: no sale del servidor
AVISO = os.environ.get("AVISOS_JSON", "/var/www/tranque/aviso.json")
PAGINA = "https://tranque.duckdns.org"


def b64(datos):
    return base64.urlsafe_b64encode(datos).rstrip(b"=").decode()


def cargar_llave():
    with open(LLAVE, "rb") as f:
        return serialization.load_pem_private_key(f.read(), None)


def crear_llave():
    """Se corre una sola vez. Si se cambia la llave, todos tienen que volver a tocar el botón."""
    pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    with os.fdopen(os.open(LLAVE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(pem)


def publica(llave):
    return b64(llave.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))


def permiso(llave, endpoint):
    """El pase firmado (VAPID) con el que Google comprueba que el aviso viene de este servidor."""
    u = urlsplit(endpoint)
    partes = [{"typ": "JWT", "alg": "ES256"},
              {"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 3600, "sub": PAGINA}]
    texto = ".".join(b64(json.dumps(p, separators=(",", ":")).encode()) for p in partes)
    r, s = decode_dss_signature(llave.sign(texto.encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={texto}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={publica(llave)}"


def tocar(llave, endpoint):
    """Devuelve el código HTTP: 201 = entregado, 404/410 = esa suscripción ya no existe."""
    req = urllib.request.Request(endpoint, data=b"", method="POST", headers={
        "Authorization": permiso(llave, endpoint), "TTL": "1800", "Urgency": "high", "Topic": "tranque"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def notificar(titulo, texto):
    with open(AVISO + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"titulo": titulo, "texto": texto}, f, ensure_ascii=False)
    os.replace(AVISO + ".tmp", AVISO)
    try:
        with open(SUSCRITOS) as f:
            lista = [e for e in json.load(f) if direccion_valida(e)]
    except FileNotFoundError:
        lista = []
    if not lista:
        return "push: nadie suscrito"
    llave, bien, fallos, muertos = cargar_llave(), 0, [], set()
    for endpoint in lista:
        try:
            codigo = tocar(llave, endpoint)
        except Exception as e:
            codigo = type(e).__name__
        if codigo in (200, 201, 202):
            bien += 1
        elif codigo in (404, 410):
            muertos.add(endpoint)   # quitó el permiso o borró los datos del navegador
        else:
            fallos.append(codigo)
    if muertos:
        cambiar(lambda actual: [e for e in actual if e not in muertos])
    return f"push: {bien} enviados, {len(muertos)} dados de baja, fallos {fallos}"


if __name__ == "__main__":
    if sys.argv[1:] == ["--crear-llave"]:
        crear_llave()
        print(publica(cargar_llave()))
    elif len(sys.argv) == 3:
        print(notificar(sys.argv[1], sys.argv[2]))
    else:
        print(__doc__)
