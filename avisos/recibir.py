#!/usr/bin/env python3
"""Recibe las suscripciones del botón "Avisarme" y las guarda en suscritos.json.

Solo escucha dentro del servidor (127.0.0.1:8090); nginx le pasa /suscribir y /desuscribir.
"""
import fcntl
import json
import os
import re
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlsplit

CARPETA = os.environ.get("AVISOS_DIR") or os.path.dirname(os.path.abspath(__file__))
SUSCRITOS = os.path.join(CARPETA, "suscritos.json")
ORIGEN = os.environ.get("AVISOS_ORIGEN", "https://tranque.duckdns.org")
PUERTO = int(os.environ.get("AVISOS_PUERTO", "8090"))
MAX_BYTES = 4096
MAX_SUSCRITOS = 500

# Solo se aceptan direcciones de los servicios de notificaciones de los navegadores.
# Sin esto, cualquiera podría usar el servidor para mandar peticiones a donde quiera.
PERMITIDOS = re.compile(
    r"^(fcm\.googleapis\.com|updates\.push\.services\.mozilla\.com"
    r"|([a-z0-9-]+\.)+push\.apple\.com|web\.push\.apple\.com|([a-z0-9-]+\.)+notify\.windows\.com)$")


def direccion_valida(endpoint):
    if not isinstance(endpoint, str) or len(endpoint) > 1024 or not endpoint.isascii():
        return False
    try:
        u = urlsplit(endpoint)
        return (u.scheme == "https" and u.port in (None, 443) and not u.username and not u.password
                and bool(PERMITIDOS.match(u.hostname or "")) and not re.search(r"\s", endpoint))
    except ValueError:
        return False


def cambiar(funcion):
    """Lee la lista, le aplica la función y la guarda. El candado evita que dos procesos la pisen."""
    with open(SUSCRITOS + ".lock", "w") as candado:
        fcntl.flock(candado, fcntl.LOCK_EX)
        try:
            with open(SUSCRITOS) as f:
                lista = json.load(f)
        except FileNotFoundError:
            lista = []
        nueva = funcion(lista)
        if nueva != lista:
            with open(SUSCRITOS + ".tmp", "w") as f:
                json.dump(nueva, f, indent=1)
            os.replace(SUSCRITOS + ".tmp", SUSCRITOS)
        return nueva


class Recibir(BaseHTTPRequestHandler):
    timeout = 10

    def responder(self, codigo):
        self.send_response(codigo)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        if self.path not in ("/suscribir", "/desuscribir"):
            return self.responder(404)
        if self.headers.get("Origin") != ORIGEN:
            return self.responder(403)  # solo desde la propia página
        try:
            largo = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self.responder(411)
        if not 0 < largo <= MAX_BYTES:
            return self.responder(413)
        try:
            endpoint = json.loads(self.rfile.read(largo))["endpoint"]
        except (ValueError, KeyError, TypeError):
            return self.responder(400)
        if not direccion_valida(endpoint):
            return self.responder(400)

        if self.path == "/desuscribir":
            cambiar(lambda lista: [e for e in lista if e != endpoint])
            return self.responder(204)
        nueva = cambiar(lambda lista: lista if endpoint in lista or len(lista) >= MAX_SUSCRITOS
                        else lista + [endpoint])
        self.responder(204 if endpoint in nueva else 503)

    def log_message(self, formato, *args):
        print(self.command, self.path, args[1] if len(args) > 1 else "", flush=True)  # sin datos de nadie


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", PUERTO), Recibir).serve_forever()
