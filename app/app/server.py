#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Servidor HTTP de ftpstalker: API JSON + estaticos del panel, solo stdlib.

ThreadingHTTPServer con HTTP/1.1,
Content-Length siempre puesto (keep-alive sano) y timeout de socket de 60 s
para que un cliente colgado no retenga un hilo para siempre. JSON con
ensure_ascii=False.

Sesion por cookie firmada (auth.py). Sin sesion, /api/* devuelve 401 salvo
setup/login/logout y /api/estado, que ensena una version publica parcial
({"configurado": bool, "auth": false}) para que la SPA decida entre login y
setup; las paginas sirven index.html igualmente. Anti-CSRF ademas del
SameSite de la cookie: los POST/PUT/DELETE de /api exigen Content-Type
application/json, cosa que un formulario clasico de otro origen no puede
mandar, y su Origin (si viene) tiene que ser el nuestro.

Contra el DNS rebinding se valida la cabecera Host en toda peticion (ver
ControlHost): un navegador solo manda un Host con IP literal si el usuario
escribio la IP, asi que las IP pasan siempre; los nombres solo valen si son
de esta maquina o si resuelven a la IP de bind. Nombres de proxy propios:
variable de entorno FTPSTALKER_HOSTS (separados por comas).
"""

import datetime
import ipaddress
import json
import os
import re
import socket
import ssl
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__, ftpcliente
from . import planificador as planificador_mod
from . import tls as tls_mod
from .avisos import ReglaInvalida
from .cifrado import ErrorCifrado

RAIZ_WEB = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "web")
RAIZ_NOTIF_WEB = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "app", "_vendor", "notificaciones", "web")

MIMES = {".html": "text/html; charset=utf-8",
         ".css": "text/css; charset=utf-8",
         ".js": "application/javascript; charset=utf-8",
         ".svg": "image/svg+xml", ".png": "image/png",
         ".woff2": "font/woff2", ".ico": "image/x-icon"}

COOKIE = "ftpstalker"
DIAS_SESION = 90
MAX_CUERPO = 1048576  # nadie manda un mega de JSON legitimo

CIFRADOS = ("ninguno", "explicito", "implicito", "auto")
UNIDADES_PROG = ("minutos", "horas", "dias", "semanas", "meses")
MAX_CADA = 1000       # 'cada' mas grande que esto no es una programacion
MAX_USUARIO = 64      # el nombre viaja en la cookie: no puede crecer sin fin


# Entero que cabe en SQLite (63 bits): 18 cifras ASCII como mucho
_RE_ENTERO = re.compile(r"\A-?[0-9]{1,18}\Z")


def _param(qs, nombre, defecto=None):
    """Primer valor de un parametro de la query string, o el defecto."""
    valores = qs.get(nombre)
    return valores[0] if valores else defecto


def _entero(qs, nombre, defecto=None):
    """Parametro entero de la query; el defecto si falta o no es numero."""
    v = _param(qs, nombre)
    if v is None or not _RE_ENTERO.match(v):
        return defecto
    return int(v)


def _rutas_imposibles(seg):
    """True si algun tramo numerico no puede ser un id (SQLite no lo admite)."""
    return any(s.isdigit() and not _RE_ENTERO.match(s) for s in seg)


def _validar_prog(prog):
    """Comprueba el JSON de programacion antes de dejarlo entrar en la BD.

    Un prog corrupto no revienta al guardarlo, pero luego el planificador no
    sabe calcular su rejilla (el servidor no se escanearia nunca) y hasta
    puede tumbar /api/estado, asi que se rechaza en la puerta.

    Devuelve None si esta bien, o el mensaje de error para el 400.
    """
    if not isinstance(prog, dict):
        return "la programacion tiene que ser un objeto JSON"

    cada = prog.get("cada")
    if isinstance(cada, str) and cada.strip().isdigit():
        cada = int(cada.strip())   # los formularios a veces mandan cadenas
    if isinstance(cada, bool) or not isinstance(cada, int):
        return "la programacion necesita 'cada' (numero entero)"
    if cada < 1 or cada > MAX_CADA:
        return "'cada' tiene que estar entre 1 y %d" % MAX_CADA

    if prog.get("unidad") not in UNIDADES_PROG:
        return "'unidad' tiene que ser una de: %s" % ", ".join(UNIDADES_PROG)

    ancla = prog.get("ancla")
    if not isinstance(ancla, str) or not ancla.strip():
        return "falta el ancla (fecha y hora de inicio, ej. 2026-08-25T09:00)"
    try:
        momento = datetime.datetime.fromisoformat(ancla.strip())
    except ValueError:
        return ("el ancla '%s' no es una fecha ISO valida "
                "(ej. 2026-08-25T09:00)" % ancla.strip()[:40])
    if momento.tzinfo is not None:
        # todo el programa trabaja en hora local naive: una fecha con zona
        # descuadraria la rejilla de disparos
        return ("el ancla va sin zona horaria (hora local, "
                "ej. 2026-08-25T09:00)")

    dias = prog.get("dias_semana")
    if not isinstance(dias, list) or not dias:
        return "hay que marcar al menos un dia de la semana"
    for d in dias:
        if isinstance(d, bool) or not isinstance(d, int) or not 0 <= d <= 6:
            return "los dias de la semana van de 0 (lunes) a 6 (domingo)"
    return None


def _prog_limpio(prog):
    """Solo los campos validados de una programacion ya aceptada.

    Una clave extra (un NaN, por ejemplo) acabaria en /api/estado y el panel
    no podria leerlo.
    """
    return {"cada": int(prog["cada"]), "unidad": prog["unidad"],
            "ancla": prog["ancla"].strip(),
            "dias_semana": prog["dias_semana"]}


def _validar_servidor(datos, obligatorios=("nombre", "host")):
    """Tipos y rangos de los campos de un servidor que vengan en `datos`.

    `obligatorios`: los que, si vienen, no pueden estar vacios (la conexion
    de prueba se lanza a menudo antes de ponerle nombre al servidor).
    Devuelve None si estan bien, o el mensaje de error para el 400.
    """
    for campo in obligatorios:
        if campo in datos and not (isinstance(datos[campo], str)
                                   and datos[campo].strip()):
            return "%s: falta o no es texto" % campo
    for campo in ("usuario", "clave", "ruta"):
        if not isinstance(datos.get(campo) or "", str):
            return "%s: tiene que ser texto" % campo
    puerto = datos.get("puerto")
    if puerto not in (None, ""):
        if isinstance(puerto, str) and _RE_ENTERO.match(puerto.strip()):
            puerto = int(puerto)
        if isinstance(puerto, bool) or not isinstance(puerto, int) or \
                not 1 <= puerto <= 65535:
            return "el puerto va de 1 a 65535 (vacio = el normal)"
    if (datos.get("cifrado") or "ninguno") not in CIFRADOS:
        return "'cifrado' tiene que ser uno de: %s" % ", ".join(CIFRADOS)
    return None


def _son_texto(datos, *campos):
    """True si todos esos campos son texto o no vienen."""
    return all(isinstance(datos.get(c) or "", str) for c in campos)


def _constante_json(nombre):
    raise ValueError("%s no es JSON" % nombre)   # NaN, Infinity


class ControlHost(object):
    """Valida la cabecera Host para cortar los ataques de DNS rebinding.

    Sin esto, una web maliciosa puede apuntar su dominio a la IP del panel
    (que el navegador considerara entonces del mismo origen) y hablar con la
    API como si fuera la SPA; con el panel recien instalado eso significa
    quedarse con la cuenta de admin via POST /api/setup.

    Criterio, permisivo con el uso normal y cerrado con lo demas:
      - Host con IP literal: siempre vale (un navegador solo lo manda si el
        usuario escribio la IP, y el rebinding necesita un nombre).
      - 'localhost' (y '*.localhost'), el nombre de esta maquina y los que se
        listen en FTPSTALKER_HOSTS: valen.
      - cualquier otro nombre: solo si resuelve a la IP de bind (o a una IP
        de esta maquina cuando el bind es comodin) **y esa IP no es
        loopback**; asi el nombre en una VPN sigue funcionando y el truco
        clasico de apuntar un dominio a 127.0.0.1 no. El resultado se cachea
        unos minutos, en positivo y en negativo, para no hacer un DNS por
        peticion (ni dejar que nos entretengan con nombres al azar).
      - sin cabecera Host (HTTP/1.0): pasa; eso no lo hace un navegador.

    Queda un resquicio teorico: quien conozca la IP exacta de bind puede
    apuntarle un dominio suyo. Para cerrarlo del todo basta con entrar solo
    por IP y no listar nada en FTPSTALKER_HOSTS.
    """

    TTL = 300          # segundos de vida de cada resultado cacheado
    MAX_CACHE = 256    # tope de nombres recordados

    def __init__(self, bind, puerto, extra=()):
        self.bind = (bind or "").strip()
        self.puerto = puerto
        self.comodin = self.bind in ("", "0.0.0.0", "::", "*")
        nombres = set(["localhost"])
        if self.bind:
            nombres.add(self.bind.lower())
        for n in extra or ():
            n = (n or "").strip().lower()
            if n:
                nombres.add(n)
        try:
            propio = socket.gethostname() or ""
        except OSError:
            propio = ""
        if propio:
            nombres.add(propio.lower())
            nombres.add(propio.lower().split(".")[0])
            try:
                nombres.add(socket.getfqdn(propio).lower())
            except OSError:
                pass
        self.nombres = nombres
        self._lock = threading.Lock()
        self._cache = {}        # nombre -> (caduca, bool)
        self._locales = None    # (caduca, set de IP de esta maquina)

    # ------------------------------------------------------------ utilidades
    @staticmethod
    def solo_nombre(cabecera):
        """'[::1]:9104' -> '::1'; 'nas.local:9104' -> 'nas.local'."""
        h = (cabecera or "").strip().lower()
        if h.startswith("["):                 # IPv6 entre corchetes
            fin = h.find("]")
            return h[1:fin] if fin > 0 else ""
        if h.count(":") == 1:                 # nombre o IPv4 con puerto
            h = h.split(":")[0]
        return h

    @staticmethod
    def _es_ip(nombre):
        try:
            ipaddress.ip_address(nombre)
        except ValueError:
            return False
        return True

    @staticmethod
    def _resolver(nombre):
        """Todas las IP a las que resuelve un nombre (vacio si no resuelve)."""
        try:
            crudas = set(d[4][0] for d in socket.getaddrinfo(nombre, None))
        except (OSError, UnicodeError):
            return set()
        # las IPv6 pueden venir con scope ('fe80::1%eth0'): fuera el sufijo
        return set(d.split("%")[0] for d in crudas)

    def _destinos(self):
        """IP que cuentan como 'este servidor' para resolver nombres."""
        if not self.comodin and self._es_ip(self.bind):
            return set([self.bind])
        ahora = time.time()
        with self._lock:
            if self._locales and self._locales[0] > ahora:
                return self._locales[1]
        if not self.comodin:
            ips = self._resolver(self.bind)   # bind puesto por nombre
        else:
            ips = set(["127.0.0.1", "::1"])
            try:
                ips.update(socket.gethostbyname_ex(socket.gethostname())[2])
            except (OSError, UnicodeError):
                pass
        with self._lock:
            self._locales = (ahora + self.TTL, ips)
        return ips

    def _resuelve_aqui(self, nombre):
        """True si el nombre DNS apunta de verdad a este servidor."""
        ahora = time.time()
        with self._lock:
            guardado = self._cache.get(nombre)
            if guardado is not None and guardado[0] > ahora:
                return guardado[1]
        comunes = self._resolver(nombre) & self._destinos()
        # solo cuenta si coincide en una IP de verdad: si lo unico que
        # comparten es loopback, esto es el rebinding de toda la vida
        vale = any(self._es_ip(d) and not ipaddress.ip_address(d).is_loopback
                   for d in comunes)
        with self._lock:
            if len(self._cache) >= self.MAX_CACHE:
                self._cache.clear()
            self._cache[nombre] = (ahora + self.TTL, vale)
        return vale

    # ------------------------------------------------------------ el veredicto
    def permitido(self, cabecera):
        """True si esa cabecera Host apunta a este servidor."""
        if not cabecera:
            return True          # HTTP/1.0 sin Host: no es un navegador
        nombre = self.solo_nombre(cabecera)
        if not nombre:
            return False
        if nombre in self.nombres:
            return True
        if self._es_ip(nombre):
            return True          # con IP literal no hay rebinding posible
        if nombre.endswith(".localhost"):
            return True          # TLD reservado: siempre resuelve a loopback
        return self._resuelve_aqui(nombre)


def _usuario_admin(auth):
    """Nombre del admin, tolerando como lo exponga auth (metodo o config)."""
    u = getattr(auth, "usuario", None)
    if callable(u):
        return u()
    if isinstance(u, str):
        return u
    cfg = getattr(auth, "_cfg", None) or {}
    return cfg.get("usuario", "")


class Contexto(object):
    """Lo que comparten todas las peticiones: store, auth y planificador."""

    def __init__(self, store, auth, planificador, avisos=None):
        self.store = store
        self.auth = auth
        self.planificador = planificador
        self.avisos = avisos


class Peticion(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60
    server_version = "ftpstalker"

    # ---------------------------------------------------------- utilidades
    @property
    def ctx(self):
        return self.server.ctx

    def log_message(self, formato, *args):
        pass  # el ruido por peticion no aporta; los errores van aparte

    # ------------------------------------------------------------ HTTPS
    def _extremo_loopback(self):
        """True si el otro extremo es loopback (costura para las pruebas)."""
        host = (self.client_address or ("",))[0]
        try:
            ip = ipaddress.ip_address(str(host).split("%", 1)[0])
        except ValueError:
            return False
        return ip.is_loopback

    def _es_segura(self):
        """True si esta peticion llega por HTTPS (nativo o proxy local)."""
        cfg = getattr(self.server, "tls", None)
        if cfg is None:
            return False
        if cfg.nativo:
            return True
        if not cfg.url:
            return False
        return (self._extremo_loopback()
                and self.headers.get("X-Forwarded-Proto") == "https")

    def _ip_cliente(self):
        """IP para el freno de login; detras del proxy local, la del cliente."""
        cfg = getattr(self.server, "tls", None)
        if cfg is not None and cfg.url and self._extremo_loopback():
            crudo = ", ".join(self.headers.get_all("X-Forwarded-For") or [])
            ultimo = crudo.rsplit(",", 1)[-1].strip()
            if ultimo:
                try:
                    return str(ipaddress.ip_address(ultimo))
                except ValueError:
                    pass
        return self.client_address[0]

    def _ruta_destino(self):
        """self.path seguro para pegarle a la URL publica."""
        ruta = self.path or ""
        if not ruta.startswith("/") or any(
                ord(c) < 32 or 127 <= ord(c) <= 159 for c in ruta):
            return "/"
        return ruta

    def _exigir_segura(self, metodo):
        """Con URL publica, corta lo que no llega por HTTPS. True si corta."""
        cfg = getattr(self.server, "tls", None)
        if cfg is None or not cfg.url or self._es_segura():
            return False
        if metodo in ("GET", "HEAD"):
            self._responder(
                308, "", cabeceras={"Location": cfg.url + self._ruta_destino()})
        else:
            self._descartar_cuerpo()
            self._json({"error": "esta direccion solo atiende por HTTPS: %s"
                                 % cfg.url, "url": cfg.url}, 403)
        return True

    def _responder(self, codigo, cuerpo, tipo="text/plain; charset=utf-8",
                   cabeceras=None):
        if isinstance(cuerpo, str):
            cuerpo = cuerpo.encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        # nosniff en todo: ni el JSON ni un estatico deben poder
        # reinterpretarse como otra cosa en el navegador.
        # Sin Strict-Transport-Security a proposito: la cabecera obliga a
        # todo el nombre, no a un puerto, y dejaria sin acceso a otros
        # servicios HTTP de esta misma maquina.
        cab = {"Cache-Control": "no-store",
               "X-Content-Type-Options": "nosniff"}
        if self.close_connection:
            # ya hemos decidido cortar (cuerpo que no se pudo vaciar, Host
            # rechazado...): que el cliente se entere y no reuse el socket
            cab["Connection"] = "close"
        cab.update(cabeceras or {})
        for k, v in cab.items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(cuerpo)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, datos, codigo=200, cabeceras=None):
        self._responder(codigo, json.dumps(datos, ensure_ascii=False),
                        "application/json; charset=utf-8", cabeceras)

    def _fichero(self, relativo, cache=True, raiz=None):
        base = raiz or RAIZ_WEB
        ruta = os.path.normpath(os.path.join(base, relativo))
        if ruta != base and not ruta.startswith(base + os.sep):
            return self._responder(404, "no existe")
        if not os.path.isfile(ruta):
            return self._responder(404, "no existe")
        ext = os.path.splitext(ruta)[1].lower()
        with open(ruta, "rb") as f:
            cuerpo = f.read()
        self._responder(200, cuerpo, MIMES.get(ext, "application/octet-stream"),
                        {"Cache-Control":
                         "public, max-age=3600" if cache else "no-cache"})

    # ------------------------------------------------------ sesion y cuerpo
    def _nombre_cookie(self):
        """__Host- en conexion segura; el nombre de siempre en HTTP."""
        return ("__Host-" + COOKIE) if self._es_segura() else COOKIE

    def _sesion_ok(self):
        # A mano y no con SimpleCookie: esta tira la cabecera entera si otra
        # aplicacion del mismo host puso una cookie rara, y las cookies se
        # comparten entre puertos.
        nombre_cookie = self._nombre_cookie()
        for trozo in self.headers.get("Cookie", "").split(";"):
            nombre, _igual, valor = trozo.strip().partition("=")
            if nombre == nombre_cookie and self.ctx.auth.cookie_valida(
                    urllib.parse.unquote(valor)):
                return True
        return False

    def _cookie_sesion(self):
        valor = self.ctx.auth.cookie_nueva()
        # SameSite=Lax y no Strict: Strict rompe entrar desde el enlace de
        # un aviso en otra web.
        seguro = "; Secure" if self._es_segura() else ""
        return ("%s=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=Lax%s"
                % (self._nombre_cookie(), urllib.parse.quote(valor),
                   DIAS_SESION * 86400, seguro))

    def _cookie_borrada(self):
        seguro = "; Secure" if self._es_segura() else ""
        return ("%s=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax%s"
                % (self._nombre_cookie(), seguro))

    def _es_json(self):
        tipo = (self.headers.get("Content-Type") or "").split(";")[0]
        return tipo.strip().lower() == "application/json"

    def _largo_cuerpo(self):
        """Content-Length de la peticion, o None si no se puede fiar uno.

        None significa 'no se donde acaba este cuerpo': el que llame tiene
        que cerrar la conexion, porque con keep-alive los bytes sobrantes se
        leerian como la siguiente peticion.
        """
        if self.headers.get("Transfer-Encoding"):
            return None      # http.server no desmonta el troceado (chunked)
        crudo = self.headers.get("Content-Length")
        if crudo is None:
            return 0
        try:
            n = int(crudo)
        except ValueError:
            return None
        return n if n >= 0 else None

    def _descartar_cuerpo(self):
        """Se traga el cuerpo pendiente antes de una respuesta temprana.

        Contestar 400/404 sin consumir el cuerpo deja esos bytes en el socket
        y, con keep-alive, la siguiente peticion se parsea a partir de ellos:
        peticiones corruptas en cascada. Si no se puede vaciar, se cierra.
        """
        n = self._largo_cuerpo()
        if n is None or n > MAX_CUERPO:
            self.close_connection = True
            return
        while n > 0:
            trozo = self.rfile.read(min(n, 65536))
            if not trozo:
                self.close_connection = True
                return
            n -= len(trozo)

    def _json_cuerpo(self):
        """Cuerpo JSON como dict; {} si no hay cuerpo, None si es invalido."""
        n = self._largo_cuerpo()
        if n is None:
            self.close_connection = True  # framing dudoso: fuera keep-alive
            return None
        if n > MAX_CUERPO:
            self.close_connection = True  # no vamos a leerlo: fuera keep-alive
            return None
        if n <= 0:
            return {}
        crudo = self.rfile.read(n)
        if len(crudo) < n:                # cliente cortado a mitad del cuerpo
            self.close_connection = True
            return None
        try:
            datos = json.loads(crudo.decode("utf-8"),
                               parse_constant=_constante_json)
            # un sustituto suelto ("\\ud800") no se puede guardar ni comparar
            json.dumps(datos, ensure_ascii=False).encode("utf-8")
        except (ValueError, RecursionError):   # incluye los errores Unicode
            return None
        return datos if isinstance(datos, dict) else None

    # ------------------------------------------------- origen de la peticion
    def _host_ok(self):
        """Comprueba la cabecera Host (anti DNS rebinding). True si sigue."""
        control = getattr(self.server, "hosts", None)
        if control is None or control.permitido(self.headers.get("Host")):
            return True
        self.close_connection = True
        self._json({"error": "peticion rechazada: el nombre '%s' no es este "
                             "servidor. Entra por su IP o por localhost; si "
                             "usas un nombre propio o un proxy, ponlo en la "
                             "variable de entorno FTPSTALKER_HOSTS."
                    % (self.headers.get("Host") or "")[:80]}, 403)
        return False

    def _origen_ok(self):
        """El Origin de una escritura, si viene, tiene que ser el nuestro."""
        origen = self.headers.get("Origin")
        if not origen:
            return True          # peticion no-navegador o del mismo sitio
        if origen == "null":
            return False         # iframe con sandbox, file://... nada bueno
        try:
            partes = urllib.parse.urlsplit(origen)
            neto = partes.netloc.strip().lower()
            esquema = partes.scheme.lower()
        except ValueError:
            return False
        if not neto:
            return False
        # En conexion segura un origen http:// no vale aunque el nombre sea
        # el nuestro: el navegador estaria mezclando esquemas.
        if self._es_segura() and esquema == "http":
            return False
        cfg = getattr(self.server, "tls", None)
        if cfg is not None and cfg.url:
            # Con direccion publica fija solo vale esa, puerto incluido: otro
            # servicio de la misma maquina es para el navegador el mismo
            # sitio y SameSite no lo frena.
            return origen.strip().lower() == cfg.url.lower()
        if neto == (self.headers.get("Host") or "").strip().lower():
            return True
        control = getattr(self.server, "hosts", None)
        # puede diferir el puerto (proxy delante): basta con que el nombre
        # sea uno de los nuestros. Una IP literal ajena no vale: aqui, al
        # contrario que en Host, la elige la pagina que hace la peticion.
        return control is not None and \
            control.solo_nombre(neto) in control.nombres

    # ----------------------------------------------------------------- GET
    def do_HEAD(self):
        if not self._host_ok():
            return
        if self._exigir_segura("HEAD"):
            return
        self.send_error(501, "Unsupported method ('HEAD')")

    def do_GET(self):
        if not self._host_ok():
            return
        if self._exigir_segura("GET"):
            return
        partes = urllib.parse.urlsplit(self.path)
        ruta = partes.path
        if ruta.startswith("/api/"):
            qs = urllib.parse.parse_qs(partes.query)
            seg = [s for s in ruta.split("/") if s][1:]  # sin el 'api'
            if _rutas_imposibles(seg):
                return self._json({"error": "no existe"}, 404)
            try:
                return self._get_api(seg, qs)
            except Exception as e:  # jamas una traza al cliente
                print("ERROR api GET %s: %s" % (ruta, e), flush=True)
                return self._json({"error": "error interno"}, 500)
        # paginas y estaticos: se sirven tambien sin sesion (no ensenan datos;
        # la SPA decide entre login y setup mirando /api/estado)
        if ruta in ("/", "/index.html"):
            return self._fichero("index.html", cache=False)
        if ruta in ("/notificaciones/notificaciones.js",
                    "/notificaciones/notificaciones.css"):
            nombre = ruta.rsplit("/", 1)[-1]
            return self._fichero(nombre, raiz=RAIZ_NOTIF_WEB)
        self._fichero(ruta.lstrip("/"))

    def _get_api(self, seg, qs):
        if seg == ["estado"]:
            if not self._sesion_ok():
                return self._json({"configurado": self.ctx.auth.configurado(),
                                   "auth": False})
            return self._json(self._estado())
        if not self._sesion_ok():
            return self._json({"error": "auth"}, 401)
        if seg == ["ajustes"]:
            espacio = self.ctx.store.espacio_por_servidor()
            return self._json({
                "retencion_snapshots":
                    self.ctx.store.ajuste("retencion_snapshots", "90"),
                "usuario": _usuario_admin(self.ctx.auth),
                "espacio": espacio,
                "espacio_total": sum(e["bytes"] for e in espacio)})
        if seg == ["prog", "proximos"]:
            return self._proximos(qs)
        if self.ctx.avisos is not None:
            if seg == ["avisos"]:
                return self._json(self.ctx.avisos.estado())
            if seg and seg[0] == "notificaciones":
                camino = "/" + "/".join(seg[1:])
                codigo, cuerpo = self.ctx.avisos.atender(
                    "GET", camino, None)
                return self._json(cuerpo, codigo)
        if len(seg) == 3 and seg[0] == "servidores" and seg[1].isdigit():
            return self._get_servidor(int(seg[1]), seg[2], qs)
        if len(seg) == 3 and seg[0] == "escaneos" and seg[2] == "cambios" \
                and seg[1].isdigit():
            eid = int(seg[1])
            if self.ctx.store.escaneo(eid) is None:
                return self._json({"error": "no existe"}, 404)
            return self._json(self.ctx.store.cambios(
                eid, tipo=_param(qs, "tipo") or None,
                q=_param(qs, "q") or None,
                limite=_entero(qs, "limite", 500),
                desde=_entero(qs, "desde", 0)))
        self._json({"error": "no existe"}, 404)

    def _get_servidor(self, sid, accion, qs):
        alm = self.ctx.store
        if alm.servidor(sid) is None:
            return self._json({"error": "no existe"}, 404)
        if accion == "escaneos":
            return self._json(alm.escaneos(
                sid, limite=_entero(qs, "limite", 50),
                antes_de=_entero(qs, "antes_de", None)))
        if accion == "arbol":
            return self._arbol(sid, qs)
        if accion == "historia":
            return self._json(alm.historia(sid, _param(qs, "ruta", "")))
        if accion == "comparar":
            a = _entero(qs, "a")
            b = _entero(qs, "b")
            if a is None or b is None:
                return self._json({"error": "faltan los escaneos a y b"}, 400)
            r = alm.comparar(sid, a, b)
            if r is None:
                # o no son escaneos de este servidor, o la retencion ya se
                # llevo por delante alguno de los dos snapshots
                return self._json(
                    {"error": "no se pueden comparar esos dos escaneos: "
                              "alguno ya no conserva su foto"}, 404)
            return self._json(r)
        self._json({"error": "no existe"}, 404)

    def _arbol(self, sid, qs):
        """El explorador, sobre la ultima foto o sobre la que pidan.

        'foto' es el id del ESCANEO que produjo el snapshot. Sin ese
        parametro (o vacio, que es lo que manda un formulario sin elegir)
        se ve la mas reciente, como toda la vida.
        """
        ruta = _param(qs, "ruta", "")
        foto = (_param(qs, "foto", "") or "").strip()
        if not foto:
            r = self.ctx.store.arbol(sid, ruta)
            if r is None:
                return self._json({"error": "sin snapshot todavia"}, 404)
            return self._json(r)
        # una foto que no es un numero es tan inexistente como una que no
        # esta en la BD: mismo 404 y mismo mensaje, que la SPA solo sabe
        # reaccionar a uno
        if not foto.lstrip("-").isdigit():
            return self._json({"error": "no existe esa foto"}, 404)
        r = self.ctx.store.arbol(sid, ruta, int(foto))
        if r is None:
            return self._json({"error": "no existe esa foto"}, 404)
        self._json(r)

    def _estado(self):
        """La foto completa para el panel: servidores + planificador.

        El panel es lo unico que ve el usuario: un prog corrupto guardado en
        la BD (de una version vieja o editado a mano) no puede tumbarlo. Si
        el planificador no sabe que hacer con el, se publica proximo=None y
        el resto de la fila sigue saliendo.
        """
        alm = self.ctx.store
        try:
            est = self.ctx.planificador.estado()
        except Exception as e:
            print("aviso: el planificador no pudo dar su estado: %s" % e,
                  flush=True)
            est = {}
        if not isinstance(est, dict):
            est = {}
        escaneando = {}
        servidores = []
        for fila in alm.listar_servidores():
            e = est.get(fila["id"])
            if not isinstance(e, dict):
                e = {}
            r = dict(fila)
            r["ultimo"] = alm.ultimo_escaneo(fila["id"])
            prox = e.get("proximo")
            r["proximo"] = (int(prox)
                            if isinstance(prox, (int, float))
                            and not isinstance(prox, bool) else None)
            r["corriendo"] = bool(e.get("corriendo"))
            r["en_cola"] = bool(e.get("en_cola"))
            r["racha"] = alm.racha(fila["id"], 30)
            servidores.append(r)
            if r["corriendo"]:
                progreso = e.get("progreso")
                escaneando[fila["id"]] = (progreso
                                          if isinstance(progreso, dict)
                                          else {})
        salida = {"auth": True, "version": __version__,
                  "ahora": int(time.time()),
                  "escaneando": escaneando, "servidores": servidores}
        if self.ctx.avisos is not None:
            info_avisos = None
            modos = None
            try:
                est_av = self.ctx.avisos.estado()
                info_avisos = {
                    "disponible": bool(est_av.get("disponible")),
                    "activo": bool(est_av.get("activo")),
                }
                modos = {}
                for item in est_av.get("servidores") or []:
                    if isinstance(item, dict) and "id" in item:
                        modos[item["id"]] = item.get("modo", "general")
            except Exception as e:
                print("aviso: no se pudo leer el estado de avisos: %s" % e,
                      flush=True)
                modos = None
            por_srv = None
            try:
                por_srv = self.ctx.avisos.activas_por_servidor()
            except Exception as e:
                print("aviso: no se pudieron contar las reglas de avisos: %s"
                      % e, flush=True)
            if por_srv is not None:
                try:
                    cuentas = dict(
                        (r["id"], int(por_srv.get(r["id"], 0)))
                        for r in servidores)
                except Exception as e:
                    print("aviso: no se pudieron aplicar las reglas de "
                          "avisos: %s" % e, flush=True)
                else:
                    for r in servidores:
                        r["avisos"] = cuentas[r["id"]]
            if modos is not None:
                try:
                    for r in servidores:
                        r["avisos_modo"] = modos.get(r["id"], "general")
                except Exception as e:
                    print("aviso: no se pudo aplicar el modo de avisos: %s"
                          % e, flush=True)
            if info_avisos is not None:
                salida["avisos"] = info_avisos
        return salida

    def _proximos(self, qs):
        """Vista previa de la programacion para el formulario."""
        try:
            prog = json.loads(_param(qs, "prog", "") or "")
        except ValueError:
            prog = None
        if not isinstance(prog, dict):
            return self._json({"error": "programacion invalida"}, 400)
        fallo = _validar_prog(prog)
        if fallo:
            return self._json({"error": fallo}, 400)
        n = max(1, min(_entero(qs, "n", 3) or 3, 10))
        d = datetime.datetime.now()
        proximos = []
        for _ in range(n):
            d = planificador_mod.proximo_disparo(prog, d)
            if d is None:
                break
            proximos.append(int(time.mktime(d.timetuple())))
        self._json({"proximos": proximos})

    # -------------------------------------------------- POST / PUT / DELETE
    def do_POST(self):
        self._escritura("POST")

    def do_PUT(self):
        self._escritura("PUT")

    def do_DELETE(self):
        self._escritura("DELETE")

    def _escritura(self, metodo):
        if not self._host_ok():
            return
        if self._exigir_segura(metodo):
            return
        ruta = urllib.parse.urlsplit(self.path).path
        # los returns tempranos vacian el cuerpo primero: si no, con
        # keep-alive esos bytes se leerian como la siguiente peticion
        if not ruta.startswith("/api/"):
            self._descartar_cuerpo()
            return self._responder(404, "no existe")
        if not self._es_json():  # anti-CSRF
            self._descartar_cuerpo()
            return self._json(
                {"error": "se esperaba Content-Type application/json"}, 400)
        if not self._origen_ok():  # anti-CSRF: escritura desde otro sitio
            self._descartar_cuerpo()
            return self._json(
                {"error": "peticion rechazada: viene de otro origen"}, 403)
        datos = self._json_cuerpo()
        if datos is None:
            return self._json({"error": "JSON invalido"}, 400)
        seg = [s for s in ruta.split("/") if s][1:]  # sin el 'api'
        if _rutas_imposibles(seg):
            return self._json({"error": "no existe"}, 404)
        try:
            if metodo == "POST":
                self._post(seg, datos)
            elif metodo == "PUT":
                self._put(seg, datos)
            else:
                self._delete(seg)
        except ErrorCifrado as e:   # su mensaje dice que hacer
            self._json({"error": str(e)}, 400)
        except Exception as e:  # jamas una traza al cliente
            print("ERROR api %s %s: %s" % (metodo, ruta, e), flush=True)
            self._json({"error": "error interno"}, 500)

    def _post(self, seg, datos):
        if seg == ["setup"]:
            if self.ctx.auth.configurado():
                return self._json({"error": "ya configurado"}, 400)
            if not _son_texto(datos, "usuario", "clave"):
                return self._json(
                    {"error": "usuario y clave tienen que ser texto"}, 400)
            if len((datos.get("usuario") or "").strip()) > MAX_USUARIO:
                return self._json({"error": "el nombre de usuario es demasiado "
                                   "largo (maximo %d)" % MAX_USUARIO}, 400)
            if self.ctx.auth.alta(datos.get("usuario", ""),
                                  datos.get("clave", "")):
                return self._json({"ok": True}, cabeceras={
                    "Set-Cookie": self._cookie_sesion()})
            return self._json({"error": "usuario vacio o contrasena de menos "
                               "de 8 caracteres"}, 400)
        if seg == ["login"]:
            if not _son_texto(datos, "usuario", "clave"):
                return self._json(
                    {"error": "usuario y clave tienen que ser texto"}, 400)
            if self.ctx.auth.verificar(datos.get("usuario", ""),
                                       datos.get("clave", ""),
                                       self._ip_cliente()):
                return self._json({"ok": True}, cabeceras={
                    "Set-Cookie": self._cookie_sesion()})
            return self._json({"error": "usuario o contrasena incorrectos"},
                              401)
        if seg == ["logout"]:
            return self._json({"ok": True}, cabeceras={
                "Set-Cookie": self._cookie_borrada()})

        if not self._sesion_ok():
            return self._json({"error": "auth"}, 401)

        if seg == ["servidores"]:
            return self._crear_servidor(datos)
        if self.ctx.avisos is not None:
            if len(seg) == 4 and seg[0] == "avisos" and \
                    seg[1] == "servidores" and seg[2].isdigit() and \
                    seg[3] == "ensayo":
                try:
                    resultado = self.ctx.avisos.ensayar_servidor(
                        int(seg[2]), datos)
                except ReglaInvalida as e:
                    return self._json({"error": str(e)}, 400)
                if resultado is None:
                    return self._json({"error": "no existe"}, 404)
                return self._json(resultado)
            if seg == ["avisos", "reglas"]:
                try:
                    regla = self.ctx.avisos.crear(datos)
                except ReglaInvalida as e:
                    return self._json({"error": str(e)}, 400)
                self.ctx.avisos.recordar_origen(
                    self.headers.get("Origin"))
                return self._json({"regla": regla})
            if seg == ["avisos", "ensayo"]:
                try:
                    return self._json(self.ctx.avisos.ensayar(datos))
                except ReglaInvalida as e:
                    return self._json({"error": str(e)}, 400)
            if seg and seg[0] == "notificaciones":
                self.ctx.avisos.recordar_origen(
                    self.headers.get("Origin"))
                camino = "/" + "/".join(seg[1:])
                codigo, cuerpo = self.ctx.avisos.atender(
                    "POST", camino, datos)
                return self._json(cuerpo, codigo)
        if seg == ["probar"]:
            fallo = _validar_servidor(datos, obligatorios=("host",))
            if fallo:
                return self._json({"error": fallo}, 400)
            # en el propio hilo de la peticion; el cliente ya pone timeout 15
            return self._json(ftpcliente.probar(datos))
        if seg == ["clave"]:
            return self._cambiar_clave(datos)
        if seg == ["usuario"]:
            return self._cambiar_usuario(datos)
        if len(seg) == 3 and seg[0] == "servidores" and seg[1].isdigit():
            sid = int(seg[1])
            if self.ctx.store.servidor(sid) is None:
                return self._json({"error": "no existe"}, 404)
            if seg[2] == "escanear":
                self.ctx.planificador.ejecutar_ahora(sid)
                return self._json({"ok": True})
            if seg[2] == "pausa":
                return self._pausa(sid, datos)
        self._json({"error": "no existe"}, 404)

    def _put(self, seg, datos):
        if not self._sesion_ok():
            return self._json({"error": "auth"}, 401)
        if self.ctx.avisos is not None:
            if seg == ["avisos"]:
                if "url_panel" not in datos:
                    return self._json({"error": "falta url_panel"}, 400)
                try:
                    self.ctx.avisos.poner_url(datos.get("url_panel"))
                except ReglaInvalida as e:
                    return self._json({"error": str(e)}, 400)
                return self._json(self.ctx.avisos.estado())
            if len(seg) == 3 and seg[0] == "avisos" and \
                    seg[1] == "servidores" and seg[2].isdigit():
                try:
                    entrada = self.ctx.avisos.poner_servidor(
                        int(seg[2]), datos)
                except ReglaInvalida as e:
                    return self._json({"error": str(e)}, 400)
                if entrada is None:
                    return self._json({"error": "no existe"}, 404)
                self.ctx.avisos.recordar_origen(
                    self.headers.get("Origin"))
                return self._json({"servidor": entrada})
            if len(seg) == 3 and seg[0] == "avisos" and \
                    seg[1] == "reglas" and seg[2].isdigit():
                try:
                    regla = self.ctx.avisos.editar(int(seg[2]), datos)
                except ReglaInvalida as e:
                    return self._json({"error": str(e)}, 400)
                if regla is None:
                    return self._json({"error": "no existe"}, 404)
                return self._json({"regla": regla})
        if seg == ["ajustes"]:
            v = str(datos.get("retencion_snapshots", "")).strip()
            if not v.isdigit() or not _RE_ENTERO.match(v):
                return self._json(
                    {"error": "retencion invalida (dias, 0 = ilimitada)"}, 400)
            self.ctx.store.poner_ajuste("retencion_snapshots", str(int(v)))
            return self._json({"ok": True})
        if len(seg) == 2 and seg[0] == "servidores" and seg[1].isdigit():
            sid = int(seg[1])
            if self.ctx.store.servidor(sid) is None:
                return self._json({"error": "no existe"}, 404)
            fallo = _validar_servidor(datos)
            if fallo is None and "prog" in datos:
                # editar sin tocar la programacion vale
                fallo = _validar_prog(datos.get("prog"))
            if fallo:
                return self._json({"error": fallo}, 400)
            if "prog" in datos:
                datos["prog"] = _prog_limpio(datos["prog"])
            self.ctx.store.editar_servidor(sid, datos)
            return self._json({"ok": True})
        self._json({"error": "no existe"}, 404)

    def _delete(self, seg):
        if not self._sesion_ok():
            return self._json({"error": "auth"}, 401)
        if self.ctx.avisos is not None:
            if len(seg) == 3 and seg[0] == "avisos" and \
                    seg[1] == "reglas" and seg[2].isdigit():
                if not self.ctx.avisos.borrar(int(seg[2])):
                    return self._json({"error": "no existe"}, 404)
                return self._json({"ok": True})
        if len(seg) == 2 and seg[0] == "servidores" and seg[1].isdigit():
            sid = int(seg[1])
            if self.ctx.store.servidor(sid) is None:
                return self._json({"error": "no existe"}, 404)
            if self.ctx.avisos is not None:
                self.ctx.avisos.olvidar_servidor(sid)
            self.ctx.store.borrar_servidor(sid)
            return self._json({"ok": True})
        self._json({"error": "no existe"}, 404)

    def _crear_servidor(self, datos):
        if not datos.get("nombre") or not datos.get("host"):
            return self._json({"error": "faltan nombre o host"}, 400)
        fallo = _validar_servidor(datos)
        if fallo:
            return self._json({"error": fallo}, 400)
        if not isinstance(datos.get("prog"), dict):
            return self._json({"error": "falta la programacion"}, 400)
        fallo = _validar_prog(datos["prog"])
        if fallo:
            return self._json({"error": fallo}, 400)
        datos["prog"] = _prog_limpio(datos["prog"])
        self._json({"id": self.ctx.store.crear_servidor(datos)})

    def _pausa(self, sid, datos):
        activo = datos.get("activo")
        if not isinstance(activo, bool):
            return self._json({"error": "falta activo (true/false)"}, 400)
        # fila completa + solo el cambio de activo: asi da igual si el store
        # edita por campos sueltos o espera el juego completo
        campos = dict(self.ctx.store.servidor(sid))
        campos.pop("id", None)
        campos.pop("creado", None)
        campos["clave"] = ""  # '' = conservar la actual
        campos["activo"] = 1 if activo else 0
        self.ctx.store.editar_servidor(sid, campos)
        self._json({"ok": True})

    def _cambiar_clave(self, datos):
        if not _son_texto(datos, "actual", "nueva"):
            return self._json({"error": "las claves tienen que ser texto"}, 400)
        nueva = datos.get("nueva") or ""
        if len(nueva) < 8:
            return self._json({"error": "la nueva contrasena debe tener al "
                               "menos 8 caracteres"}, 400)
        if not self.ctx.auth.cambiar_clave(datos.get("actual") or "", nueva):
            return self._json(
                {"error": "la contrasena actual no es correcta"}, 400)
        # cambiar_clave ya rota el secreto (todas las sesiones mueren); aqui
        # solo se borra la cookie del navegador, que ya no vale para nada.
        self._json({"ok": True},
                   cabeceras={"Set-Cookie": self._cookie_borrada()})

    def _cambiar_usuario(self, datos):
        """Renombra al admin. Pide la contrasena a proposito.

        Con sesion basta para casi todo, pero no para esto: quien pillara
        una sesion abierta (un navegador sin bloquear) podria renombrar la
        cuenta y dejar al dueno sin saber con que entra. La contrasena es
        el segundo factor que lo impide.

        Y se renueva la cookie en la misma respuesta porque el nombre viaja
        dentro de su cuerpo firmado: sin renovarla, la sesion seguiria
        valiendo pero anunciando el nombre viejo.
        """
        if not _son_texto(datos, "usuario", "clave"):
            return self._json(
                {"error": "usuario y clave tienen que ser texto"}, 400)
        nuevo = (datos.get("usuario") or "").strip()
        if not nuevo:
            return self._json(
                {"error": "el nombre de usuario no puede estar vacio"}, 400)
        if len(nuevo) > MAX_USUARIO:
            return self._json({"error": "el nombre de usuario es demasiado "
                               "largo (maximo %d)" % MAX_USUARIO}, 400)
        if not self.ctx.auth.cambiar_usuario(nuevo, datos.get("clave") or ""):
            return self._json({"error": "la contrasena no es correcta"}, 400)
        self._json({"ok": True, "usuario": _usuario_admin(self.ctx.auth)},
                   cabeceras={"Set-Cookie": self._cookie_sesion()})


class _ServidorHTTPS(ThreadingHTTPServer):
    """ThreadingHTTPServer que hace el apretón TLS en el hilo de la peticion.

    Accept() devuelve el socket crudo y el hilo de la peticion es quien
    espera el handshake: un cliente que conecta y calla solo ocupa su hilo
    (con el timeout de Peticion), nunca el bucle que acepta conexiones.
    """

    def finish_request(self, request, client_address):
        ctx = getattr(self, "ssl_context", None)
        if ctx is None:
            return super(_ServidorHTTPS, self).finish_request(
                request, client_address)
        request.settimeout(Peticion.timeout)
        try:
            conexion = ctx.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError):
            # apretón fallido: esa conexion se cierra y el servidor sigue,
            # sin traza en la salida
            try:
                request.close()
            except OSError:
                pass
            return
        try:
            super(_ServidorHTTPS, self).finish_request(
                conexion, client_address)
        finally:
            try:
                conexion.close()
            except OSError:
                pass


def servir(bind, puerto, store, auth, planificador, hosts_extra=None,
           avisos=None, tls=None):
    """Construye el servidor listo para serve_forever() (lo arranca main).

    `hosts_extra`: nombres adicionales aceptados en la cabecera Host (los de
    un proxy o un dominio propio). Si no se pasan, se leen de la variable de
    entorno FTPSTALKER_HOSTS, separados por comas.
    `tls`: configuracion de app/tls.py; None = HTTP sin nada.
    """
    if hosts_extra is None:
        hosts_extra = [h for h in
                       (os.environ.get("FTPSTALKER_HOSTS") or "").split(",")
                       if h.strip()]
    nombres = list(hosts_extra)
    if tls is not None and tls.url:
        nombre = urllib.parse.urlsplit(tls.url).hostname
        if nombre:
            nombres.append(nombre)
    ssl_context = tls_mod.contexto(tls) \
        if tls is not None and tls.nativo else None
    servidor = _ServidorHTTPS((bind, puerto), Peticion)
    servidor.daemon_threads = True
    servidor.tls = tls
    servidor.ssl_context = ssl_context
    servidor.ctx = Contexto(store, auth, planificador, avisos=avisos)
    servidor.hosts = ControlHost(bind, servidor.server_address[1], nombres)
    return servidor
