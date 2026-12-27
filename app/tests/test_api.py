#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests de la API HTTP con el servidor real en un puerto efimero.

Levanta el ThreadingHTTPServer sobre un datadir temporal y le habla por
urllib con su CookieJar, como haria el navegador: setup -> login -> 401 sin
cookie -> CRUD de servidor -> pausa -> ajustes -> cambio de clave ->
prog/proximos -> selector de fotos del arbol -> espacio en disco -> cambio
de nombre de usuario. Sin FTP real: el planificador se crea con un escaner
nulo y no se arranca (aqui solo se prueba la capa HTTP).

Los ultimos tests bajan a socket pelado (keep-alive, cabecera Host), que es
lo unico que urllib no sabe hacer: abre una conexion por peticion.

Los metodos van numerados porque el orden importa (unittest los corre por
orden alfabetico) y comparten estado a nivel de clase.
"""

import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)

from app import server  # noqa: E402
from app.auth import Auth  # noqa: E402
from app.listado import Entrada  # noqa: E402
from app.planificador import Planificador  # noqa: E402
from app.store import Store  # noqa: E402

USUARIO = "admin"
# con tilde a proposito: el nombre viaja por la cookie y se compara con
# hmac, donde un caracter no ASCII sobre str lanza TypeError (ya paso una vez)
USUARIO_TILDE = "José"
CLAVE = "secretisima1"
CLAVE_NUEVA = "todavia-mas-secreta2"

CAMPOS = {
    "nombre": "nas de pruebas",
    "host": "ftp.ejemplo.test",
    "puerto": 2121,
    "cifrado": "ninguno",
    "verificar_tls": 0,
    "anonimo": 1,
    "usuario": "",
    "clave": "",
    "ruta": "/",
    "activo": 1,
    "prog": {"cada": 6, "unidad": "horas", "ancla": "2026-08-25T09:00",
             "dias_semana": [0, 1, 2, 3, 4, 5, 6]},
}


PROG_OK = {"cada": 6, "unidad": "horas", "ancla": "2026-08-25T09:00",
           "dias_semana": [0, 1, 2, 3, 4, 5, 6]}


def _con_prog(prog):
    """CAMPOS con otra programacion (para probar la validacion)."""
    campos = dict(CAMPOS)
    if prog is None:
        campos.pop("prog", None)
    else:
        campos["prog"] = prog
    return campos


class TestApi(unittest.TestCase):

    servidor_id = None
    otro_id = None
    arbol_id = None

    @classmethod
    def setUpClass(cls):
        cls.datadir = tempfile.mkdtemp(prefix="ftpstalker-test-")
        cls.store = Store(cls.datadir)
        cls.auth = Auth(cls.datadir)
        cls.planificador = Planificador(
            cls.store, lambda servidor_id, motivo, progreso=None: None)
        # sin arrancar(): aqui no debe escanearse nada
        cls.httpd = server.servir("127.0.0.1", 0, cls.store, cls.auth,
                                  cls.planificador)  # puerto 0 = efimero
        cls.puerto = cls.httpd.server_address[1]
        cls.base = "http://127.0.0.1:%d" % cls.puerto
        cls.hilo = threading.Thread(target=cls.httpd.serve_forever,
                                    daemon=True)
        cls.hilo.start()
        # el tarro se guarda aparte para poder mirar la cookie por dentro
        # (el nombre del admin viaja en ella)
        cls.tarro = CookieJar()
        cls.abridor = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(cls.tarro))
        cls.abridor_anonimo = urllib.request.build_opener()  # sin cookies

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        # en Windows la BD puede seguir abierta; mejor dejar basura que fallar
        shutil.rmtree(cls.datadir, ignore_errors=True)

    # ------------------------------------------------------------ utilidades
    def pedir(self, metodo, ruta, datos=None, esperado=200, anonimo=False,
              tipo="application/json"):
        """Peticion a la API; comprueba el codigo y devuelve el JSON."""
        cuerpo = None
        if datos is not None:
            cuerpo = json.dumps(datos).encode("utf-8")
        elif metodo != "GET":
            cuerpo = b""
        cabeceras = {}
        if metodo != "GET" and tipo:
            cabeceras["Content-Type"] = tipo
        peticion = urllib.request.Request(self.base + ruta, data=cuerpo,
                                          headers=cabeceras, method=metodo)
        abridor = self.abridor_anonimo if anonimo else self.abridor
        try:
            with abridor.open(peticion, timeout=10) as resp:
                codigo, crudo = resp.getcode(), resp.read()
        except urllib.error.HTTPError as e:
            codigo, crudo = e.code, e.read()
        self.assertEqual(esperado, codigo,
                         "%s %s -> %s (esperaba %s): %r"
                         % (metodo, ruta, codigo, esperado, crudo[:300]))
        return json.loads(crudo.decode("utf-8")) if crudo else None

    def fila_de(self, sid):
        """La fila de un servidor dentro de GET /api/estado."""
        r = self.pedir("GET", "/api/estado")
        filas = [s for s in r["servidores"] if s["id"] == sid]
        self.assertEqual(1, len(filas))
        return filas[0]

    def fila_servidor(self):
        """La fila de nuestro servidor dentro de GET /api/estado."""
        return self.fila_de(self.servidor_id)

    def cookie_actual(self):
        """La cookie de sesion que guarda el 'navegador', ya sin escapar."""
        for galleta in self.tarro:
            if galleta.name == "ftpstalker":
                return urllib.parse.unquote(galleta.value)
        return None

    # ---------------------------------------------- socket pelado (keep-alive)
    def crudo(self):
        """Conexion HTTP a pelo, para lo que urllib no deja probar."""
        sock = socket.create_connection(("127.0.0.1", self.puerto), timeout=10)
        sock.settimeout(10)
        self.addCleanup(sock.close)
        return sock

    def peticion_cruda(self, sock, metodo, ruta, cabeceras=(), cuerpo=b"",
                       host=None):
        """Manda una peticion HTTP/1.1 tal cual por el socket."""
        lineas = ["%s %s HTTP/1.1" % (metodo, ruta),
                  "Host: %s" % (host or "127.0.0.1:%d" % self.puerto)]
        lineas.extend(cabeceras)
        sock.sendall(("\r\n".join(lineas) + "\r\n\r\n").encode("ascii")
                     + cuerpo)

    def respuesta_cruda(self, sock):
        """Lee una respuesta entera: (primera linea, cabeceras, cuerpo)."""
        datos = b""
        while b"\r\n\r\n" not in datos:
            trozo = sock.recv(4096)
            if not trozo:
                self.fail("el servidor cerro sin contestar: %r" % datos[:200])
            datos += trozo
        cabeceras, cuerpo = datos.split(b"\r\n\r\n", 1)
        texto = cabeceras.decode("latin-1")
        largo = 0
        for linea in texto.split("\r\n")[1:]:
            if linea.lower().startswith("content-length:"):
                largo = int(linea.split(":", 1)[1].strip())
        while len(cuerpo) < largo:
            trozo = sock.recv(4096)
            if not trozo:
                break
            cuerpo += trozo
        return texto.split("\r\n")[0], texto, cuerpo.decode("utf-8", "replace")

    # ---------------------------------------------------------------- tests
    def test_01_estado_sin_configurar(self):
        r = self.pedir("GET", "/api/estado", anonimo=True)
        self.assertEqual({"configurado": False, "auth": False}, r)

    def test_02_setup(self):
        r = self.pedir("POST", "/api/setup",
                       {"usuario": USUARIO, "clave": CLAVE})
        self.assertTrue(r.get("ok"))
        # la cookie recien puesta ya vale
        r = self.pedir("GET", "/api/estado")
        self.assertIs(True, r["auth"])
        self.assertEqual([], r["servidores"])
        self.assertIn("version", r)
        self.assertIn("ahora", r)
        self.assertIn("escaneando", r)
        # el setup solo funciona una vez
        self.pedir("POST", "/api/setup",
                   {"usuario": "otro", "clave": "12345678"}, esperado=400)

    def test_03_login(self):
        self.pedir("POST", "/api/logout")
        r = self.pedir("GET", "/api/estado")
        self.assertEqual({"configurado": True, "auth": False}, r)
        self.pedir("POST", "/api/login",
                   {"usuario": USUARIO, "clave": "malisima"}, esperado=401)
        r = self.pedir("POST", "/api/login",
                       {"usuario": USUARIO, "clave": CLAVE})
        self.assertTrue(r.get("ok"))
        r = self.pedir("GET", "/api/estado")
        self.assertIs(True, r["auth"])

    def test_04_sin_cookie_401(self):
        r = self.pedir("GET", "/api/ajustes", anonimo=True, esperado=401)
        self.assertEqual({"error": "auth"}, r)
        self.pedir("POST", "/api/servidores", CAMPOS, anonimo=True,
                   esperado=401)
        # /api/estado sin cookie es la version publica parcial, no un 401
        r = self.pedir("GET", "/api/estado", anonimo=True)
        self.assertEqual({"configurado": True, "auth": False}, r)

    def test_05_crear_servidor(self):
        # anti-CSRF: sin Content-Type application/json no pasa ni con sesion
        self.pedir("POST", "/api/servidores", CAMPOS, tipo="text/plain",
                   esperado=400)
        # sin nombre ni host -> 400
        self.pedir("POST", "/api/servidores", {"nombre": "", "host": ""},
                   esperado=400)
        r = self.pedir("POST", "/api/servidores", CAMPOS)
        self.assertIsInstance(r.get("id"), int)
        type(self).servidor_id = r["id"]

    def test_06_estado_con_servidor(self):
        fila = self.fila_servidor()
        self.assertEqual(CAMPOS["nombre"], fila["nombre"])
        self.assertEqual(CAMPOS["host"], fila["host"])
        self.assertNotIn("clave", fila)  # la clave jamas sale por la API
        self.assertIsNone(fila["ultimo"])  # aun sin escaneos
        self.assertEqual([], fila["racha"])
        self.assertIn("proximo", fila)
        self.assertIn("corriendo", fila)
        self.assertIn("en_cola", fila)

    def test_07_editar_servidor(self):
        campos = dict(CAMPOS)
        campos["nombre"] = "nas renombrado"
        campos["puerto"] = 21
        campos["clave"] = ""  # '' = conservar la anterior
        self.pedir("PUT", "/api/servidores/%d" % self.servidor_id, campos)
        fila = self.fila_servidor()
        self.assertEqual("nas renombrado", fila["nombre"])
        self.assertEqual(21, fila["puerto"])
        self.pedir("PUT", "/api/servidores/99999", campos, esperado=404)

    def test_08_pausa(self):
        self.pedir("POST", "/api/servidores/%d/pausa" % self.servidor_id,
                   {"activo": False})
        self.assertFalse(self.fila_servidor()["activo"])
        self.pedir("POST", "/api/servidores/%d/pausa" % self.servidor_id,
                   {"activo": True})
        self.assertTrue(self.fila_servidor()["activo"])
        self.pedir("POST", "/api/servidores/99999/pausa", {"activo": True},
                   esperado=404)

    def test_09_ajustes(self):
        r = self.pedir("GET", "/api/ajustes")
        self.assertEqual(USUARIO, r["usuario"])
        self.assertEqual("90", str(r["retencion_snapshots"]))
        self.pedir("PUT", "/api/ajustes", {"retencion_snapshots": "30"})
        r = self.pedir("GET", "/api/ajustes")
        self.assertEqual("30", str(r["retencion_snapshots"]))
        self.pedir("PUT", "/api/ajustes", {"retencion_snapshots": "muchos"},
                   esperado=400)

    def test_10_cambio_de_clave(self):
        self.pedir("POST", "/api/clave",
                   {"actual": "no-es-esta", "nueva": CLAVE_NUEVA},
                   esperado=400)
        self.pedir("POST", "/api/clave",
                   {"actual": CLAVE, "nueva": "corta"}, esperado=400)
        vieja = self.cookie_actual()
        r = self.pedir("POST", "/api/clave",
                       {"actual": CLAVE, "nueva": CLAVE_NUEVA})
        self.assertTrue(r.get("ok"))
        # la sesion se cierra: el navegador pierde la cookie...
        self.assertIsNone(self.cookie_actual())
        self.pedir("GET", "/api/servidores/%d/escaneos" % self.servidor_id,
                   esperado=401)
        # ...y quien se la hubiera guardado tampoco entra con ella
        sock = self.crudo()
        self.peticion_cruda(sock, "GET", "/api/servidores/%d/escaneos"
                            % self.servidor_id, cabeceras=[
                                "Cookie: ftpstalker=%s"
                                % urllib.parse.quote(vieja)])
        self.assertIn(" 401 ", self.respuesta_cruda(sock)[0])
        # la vieja ya no entra; la nueva si
        self.pedir("POST", "/api/login",
                   {"usuario": USUARIO, "clave": CLAVE}, esperado=401)
        r = self.pedir("POST", "/api/login",
                       {"usuario": USUARIO, "clave": CLAVE_NUEVA})
        self.assertTrue(r.get("ok"))

    def test_11_prog_proximos(self):
        prog = {"cada": 1, "unidad": "horas", "ancla": "2026-08-25T09:00",
                "dias_semana": [0, 1, 2, 3, 4, 5, 6]}
        consulta = urllib.parse.urlencode({"prog": json.dumps(prog), "n": 3})
        r = self.pedir("GET", "/api/prog/proximos?" + consulta)
        self.assertEqual(3, len(r["proximos"]))
        anterior = int(time.time()) - 60  # margen por el reloj del test
        for epoch in r["proximos"]:
            self.assertGreater(epoch, anterior)
            anterior = epoch
        self.pedir("GET", "/api/prog/proximos?prog=%7Bmal", esperado=400)

    def test_12_borrar_servidor(self):
        self.pedir("DELETE", "/api/servidores/%d" % self.servidor_id)
        r = self.pedir("GET", "/api/estado")
        self.assertEqual([], [s for s in r["servidores"]
                              if s["id"] == self.servidor_id])
        self.pedir("DELETE", "/api/servidores/%d" % self.servidor_id,
                   esperado=404)

    # ------------------------------- validacion de la programacion (POST/PUT)
    def test_13_prog_invalida_al_crear(self):
        malas = [
            ("sin prog", None),
            ("prog que no es objeto", "cada 6 horas"),
            ("cada a cero", dict(PROG_OK, cada=0)),
            ("cada negativo", dict(PROG_OK, cada=-3)),
            ("cada disparatado", dict(PROG_OK, cada=10 ** 9)),
            ("cada que no es numero", dict(PROG_OK, cada="muchas")),
            ("cada booleano", dict(PROG_OK, cada=True)),
            ("unidad inventada", dict(PROG_OK, unidad="lustros")),
            ("sin unidad", {"cada": 6, "ancla": "2026-08-25T09:00",
                            "dias_semana": [0]}),
            ("ancla con zona", dict(PROG_OK, ancla="2026-08-25T09:00+02:00")),
            ("ancla ilegible", dict(PROG_OK, ancla="manana a primera hora")),
            ("ancla que no es texto", dict(PROG_OK, ancla=1756108800)),
            ("sin dias", {"cada": 6, "unidad": "horas",
                          "ancla": "2026-08-25T09:00"}),
            ("dias vacios", dict(PROG_OK, dias_semana=[])),
            ("dias fuera de rango", dict(PROG_OK, dias_semana=[0, 7])),
            ("dias con texto", dict(PROG_OK, dias_semana=["lunes"])),
            ("dias que no son lista", dict(PROG_OK, dias_semana="0123456")),
        ]
        for etiqueta, prog in malas:
            r = self.pedir("POST", "/api/servidores", _con_prog(prog),
                           esperado=400)
            self.assertIn("error", r, etiqueta)
            self.assertTrue(r["error"], etiqueta)
        # y nada de eso se colo en la BD
        r = self.pedir("GET", "/api/estado")
        self.assertEqual([], r["servidores"])
        # la buena si entra
        r = self.pedir("POST", "/api/servidores", _con_prog(PROG_OK))
        type(self).otro_id = r["id"]

    def test_14_prog_invalida_al_editar(self):
        ruta = "/api/servidores/%d" % self.otro_id
        for prog in (dict(PROG_OK, unidad="siglos"),
                     dict(PROG_OK, dias_semana=[9]),
                     dict(PROG_OK, ancla="2026-08-25T09:00Z"),
                     "no soy un objeto"):
            r = self.pedir("PUT", ruta, _con_prog(prog), esperado=400)
            self.assertIn("error", r)
        # la programacion guardada sigue siendo la buena
        self.assertEqual(PROG_OK, self.fila_de(self.otro_id)["prog"])
        # editar sin tocar la programacion vale
        self.pedir("PUT", ruta, {"nombre": "sin tocar la prog"})
        self.assertEqual("sin tocar la prog",
                         self.fila_de(self.otro_id)["nombre"])
        self.assertEqual(PROG_OK, self.fila_de(self.otro_id)["prog"])
        # la vista previa tambien rechaza lo que no vale
        consulta = urllib.parse.urlencode(
            {"prog": json.dumps(dict(PROG_OK, dias_semana=[7]))})
        self.pedir("GET", "/api/prog/proximos?" + consulta, esperado=400)

    def test_15_estado_aguanta_prog_corrupto(self):
        """Un prog imposible ya guardado no puede tumbar el panel.

        Ni aunque el planificador se atragante con el: /api/estado tiene que
        contestar 200 con proximo=None y el resto de la fila entera.
        """
        corrupto = {"cada": 10 ** 12, "unidad": "dias",
                    "ancla": "2026-08-25T09:00",
                    "dias_semana": [0, 1, 2, 3, 4, 5, 6]}
        self.store.editar_servidor(self.otro_id, {"prog": corrupto})
        fila = self.fila_de(self.otro_id)   # 200, no 500
        self.assertIsNone(fila["proximo"])

        # el planificador atragantado, en sus tres sabores
        bueno = self.planificador.estado

        def revienta():
            raise OverflowError("prog imposible")

        for malo in (revienta,
                     lambda: None,
                     lambda: {self.otro_id: {"proximo": "manana"}}):
            self.planificador.estado = malo
            try:
                fila = self.fila_de(self.otro_id)
            finally:
                self.planificador.estado = bueno
            self.assertIsNone(fila["proximo"])
            self.assertEqual(self.otro_id, fila["id"])
            self.assertIn("racha", fila)

        self.store.editar_servidor(self.otro_id, {"prog": PROG_OK})
        self.assertEqual(PROG_OK, self.fila_de(self.otro_id)["prog"])

    # ------------------------------------------------------ comparar sin foto
    def test_16_comparar(self):
        sid = self.otro_id
        # sin a ni b -> 400
        self.pedir("GET", "/api/servidores/%d/comparar" % sid, esperado=400)
        # escaneos que no existen (o cuyo snapshot ya podo la retencion):
        # 404 con mensaje, jamas un 200 con 'null' que revienta la SPA
        r = self.pedir("GET", "/api/servidores/%d/comparar?a=90001&b=90002"
                       % sid, esperado=404)
        self.assertIn("error", r)
        # con dos fotos de verdad si compara
        eid1 = self.store.abrir_escaneo(sid, "manual")
        self.store.cerrar_escaneo_ok(
            eid1, [Entrada("a.txt", "f", 10, "2026-08-01 10:00")], "mlsd")
        eid2 = self.store.abrir_escaneo(sid, "manual")
        self.store.cerrar_escaneo_ok(
            eid2, [Entrada("a.txt", "f", 20, "2026-08-02 10:00")], "mlsd")
        r = self.pedir("GET", "/api/servidores/%d/comparar?a=%d&b=%d"
                       % (sid, eid1, eid2))
        self.assertIn("cambios", r)
        self.assertEqual(1, len(r["cambios"]))

    # ------------------------------------------- keep-alive y cabecera Host
    def test_17_respuesta_temprana_no_corrompe_el_keepalive(self):
        """400/404 tempranos tienen que vaciar el cuerpo de la peticion.

        Si no, con keep-alive esos bytes se leen como la siguiente linea de
        peticion y todo lo que venga detras sale corrupto.
        """
        cuerpo = json.dumps(CAMPOS).encode("utf-8")
        largo = "Content-Length: %d" % len(cuerpo)
        casos = [
            # (ruta, content-type, codigo esperado)
            ("/api/servidores", "text/plain", "400"),   # anti-CSRF
            ("/no/existe", "application/json", "404"),  # fuera de /api
        ]
        for ruta, tipo, codigo in casos:
            sock = self.crudo()
            self.peticion_cruda(sock, "POST", ruta,
                                ["Content-Type: " + tipo, largo], cuerpo)
            linea, _cab, _cuerpo = self.respuesta_cruda(sock)
            self.assertIn(codigo, linea, ruta)
            # la conexion sigue viva y limpia: otra peticion por el mismo
            # socket tiene que contestarse como si nada
            self.peticion_cruda(sock, "GET", "/api/estado")
            linea, _cab, texto = self.respuesta_cruda(sock)
            self.assertIn("200", linea, ruta)
            self.assertIn("configurado", texto)
            sock.close()

    def test_18_content_length_invalido_cierra(self):
        """Sin saber donde acaba el cuerpo no hay keep-alive que valga."""
        sock = self.crudo()
        self.peticion_cruda(sock, "POST", "/api/setup",
                            ["Content-Type: application/json",
                             "Content-Length: muchos"], b"{}")
        linea, cabeceras, _ = self.respuesta_cruda(sock)
        self.assertIn("400", linea)
        self.assertIn("close", cabeceras.lower())
        self.assertEqual(b"", sock.recv(100))  # el servidor ya ha cerrado
        sock.close()

    def test_19_nosniff_en_todo(self):
        sock = self.crudo()
        self.peticion_cruda(sock, "GET", "/api/estado")
        _linea, cabeceras, _ = self.respuesta_cruda(sock)
        self.assertIn("x-content-type-options: nosniff", cabeceras.lower())
        sock.close()

    def test_20_host_y_origen(self):
        """Anti DNS rebinding: el Host tiene que ser este servidor."""
        # nombre que no es nuestro (y no resuelve): fuera
        sock = self.crudo()
        self.peticion_cruda(sock, "GET", "/api/estado",
                            host="rebind.invalid:%d" % self.puerto)
        linea, _cab, texto = self.respuesta_cruda(sock)
        self.assertIn("403", linea)
        self.assertIn("error", texto)
        sock.close()
        # lo mismo para el setup, que es el premio gordo del rebinding
        sock = self.crudo()
        self.peticion_cruda(sock, "POST", "/api/setup",
                            ["Content-Type: application/json",
                             "Content-Length: 2"], b"{}",
                            host="rebind.invalid:%d" % self.puerto)
        linea, _cab, _texto = self.respuesta_cruda(sock)
        self.assertIn("403", linea)
        sock.close()
        # por IP y por localhost se entra como siempre
        for host in ("127.0.0.1:%d" % self.puerto,
                     "localhost:%d" % self.puerto):
            sock = self.crudo()
            self.peticion_cruda(sock, "GET", "/api/estado", host=host)
            linea, _cab, texto = self.respuesta_cruda(sock)
            self.assertIn("200", linea, host)
            self.assertIn("configurado", texto)
            sock.close()
        # escritura con Origin de otro sitio: tampoco
        sock = self.crudo()
        self.peticion_cruda(sock, "POST", "/api/login",
                            ["Content-Type: application/json",
                             "Origin: http://rebind.invalid",
                             "Content-Length: 2"], b"{}")
        linea, _cab, _texto = self.respuesta_cruda(sock)
        self.assertIn("403", linea)
        sock.close()

    def test_21_limpieza(self):
        self.pedir("DELETE", "/api/servidores/%d" % self.otro_id)
        r = self.pedir("GET", "/api/estado")
        self.assertEqual([], r["servidores"])

    # ------------------------------------------- selector de fotos del arbol
    def _servidor_con_fotos(self):
        """Un servidor con tres escaneos, que dan solo DOS fotos.

        El segundo escaneo no encuentra cambios, asi que reutiliza el
        snapshot del primero: por eso el selector tiene que agrupar por
        snapshot y quedarse con el escaneo mas viejo de cada grupo (el que
        de verdad produjo la foto y cuyos contadores la explican).
        """
        sid = self.pedir("POST", "/api/servidores",
                         dict(CAMPOS, nombre="servidor con fotos"))["id"]
        eid1 = self.store.abrir_escaneo(sid, "manual")
        self.store.cerrar_escaneo_ok(
            eid1, [Entrada("a.txt", "f", 10, "2026-08-01 10:00")], "mlsd")
        eid2 = self.store.abrir_escaneo(sid, "manual")
        self.store.cerrar_escaneo_ok(
            eid2, [Entrada("a.txt", "f", 10, "2026-08-01 10:00")], "mlsd")
        eid3 = self.store.abrir_escaneo(sid, "manual")
        self.store.cerrar_escaneo_ok(
            eid3, [Entrada("a.txt", "f", 20, "2026-08-02 10:00"),
                   Entrada("dir", "d", None, None),
                   Entrada("dir/c.txt", "f", 7, "2026-08-02 11:00")], "mlsd")
        return sid, eid1, eid3

    def test_22_arbol_con_foto(self):
        sid, primera, ultima = self._servidor_con_fotos()
        type(self).arbol_id = sid

        # sin 'foto': la mas reciente, como toda la vida
        r = self.pedir("GET", "/api/servidores/%d/arbol" % sid)
        self.assertEqual(ultima, r["escaneo"]["id"])
        self.assertEqual(["dir", "a.txt"],
                         [e["nombre"] for e in r["entradas"]])
        # y ahora tambien la lista de fotos, la mas reciente arriba
        fotos = r["fotos"]
        self.assertEqual([ultima, primera], [f["id"] for f in fotos])
        for clave in ("fin", "estado", "num_archivos", "num_dirs",
                      "bytes_total", "nuevos", "borrados", "modificados"):
            self.assertIn(clave, fotos[0])

        # una foto concreta: el arbol de entonces, no el de ahora
        r = self.pedir("GET", "/api/servidores/%d/arbol?foto=%d"
                       % (sid, primera))
        self.assertEqual(primera, r["escaneo"]["id"])
        self.assertEqual(["a.txt"], [e["nombre"] for e in r["entradas"]])
        self.assertEqual(10, r["entradas"][0]["tam"])
        # en la primera foto no hubo cambios: nada marcado (si saliera la
        # 'M' del tercer escaneo, la marca estaria contando otra foto)
        self.assertIsNone(r["entradas"][0]["cambio"])
        self.assertEqual([ultima, primera], [f["id"] for f in r["fotos"]])

        # la carpeta se conserva al cambiar de foto
        r = self.pedir("GET", "/api/servidores/%d/arbol?ruta=dir&foto=%d"
                       % (sid, ultima))
        self.assertEqual(["c.txt"], [e["nombre"] for e in r["entradas"]])
        self.assertEqual("N", r["entradas"][0]["cambio"])

        # foto inexistente, foto de OTRO servidor y foto que no es un
        # numero: el mismo 404 con el mismo mensaje
        otro = self.pedir("POST", "/api/servidores",
                          dict(CAMPOS, nombre="servidor vecino"))["id"]
        eid_otro = self.store.abrir_escaneo(otro, "manual")
        self.store.cerrar_escaneo_ok(
            eid_otro, [Entrada("z.txt", "f", 1, "2026-08-01 10:00")], "mlsd")
        for foto in ("999999", str(eid_otro), "la-de-ayer", "-1"):
            r = self.pedir("GET", "/api/servidores/%d/arbol?foto=%s"
                           % (sid, foto), esperado=404)
            self.assertEqual("no existe esa foto", r["error"], foto)
        # el servidor de al lado si sabe abrir su propia foto
        r = self.pedir("GET", "/api/servidores/%d/arbol?foto=%d"
                       % (otro, eid_otro))
        self.assertEqual(["z.txt"], [e["nombre"] for e in r["entradas"]])

        # sin snapshot todavia se mantiene el 404 de siempre, con su mensaje
        virgen = self.pedir("POST", "/api/servidores",
                            dict(CAMPOS, nombre="servidor sin escanear"))["id"]
        r = self.pedir("GET", "/api/servidores/%d/arbol" % virgen,
                       esperado=404)
        self.assertEqual("sin snapshot todavia", r["error"])
        self.pedir("GET", "/api/servidores/99999/arbol", esperado=404)

    # ------------------------------------------------------ espacio en disco
    def test_23_espacio_en_ajustes(self):
        r = self.pedir("GET", "/api/ajustes")
        # lo que ya devolvia sigue ahi
        self.assertEqual(USUARIO, r["usuario"])
        self.assertEqual("30", str(r["retencion_snapshots"]))

        espacio = r["espacio"]
        self.assertIsInstance(espacio, list)
        self.assertIsInstance(r["espacio_total"], int)
        # salen todos los servidores, tambien el que nunca se ha escaneado
        estado = self.pedir("GET", "/api/estado")
        self.assertEqual(sorted(s["id"] for s in estado["servidores"]),
                         sorted(e["id"] for e in espacio))
        # de mayor a menor, y el total es la suma
        self.assertEqual(sorted((e["bytes"] for e in espacio), reverse=True),
                         [e["bytes"] for e in espacio])
        self.assertEqual(sum(e["bytes"] for e in espacio), r["espacio_total"])
        self.assertGreater(r["espacio_total"], 0)

        mio = [e for e in espacio if e["id"] == self.arbol_id]
        self.assertEqual(1, len(mio), "falta el servidor de las fotos")
        self.assertGreater(mio[0]["bytes"], 0)
        self.assertEqual(3, mio[0]["n_escaneos"])
        for clave in ("nombre", "snapshots", "n_snapshots", "cambios",
                      "n_cambios", "escaneos"):
            self.assertIn(clave, mio[0])

    # ------------------------------------------------- cambio de nombre
    def test_24_cambiar_usuario(self):
        # sin sesion no se renombra a nadie
        self.pedir("POST", "/api/usuario",
                   {"usuario": "colado", "clave": CLAVE_NUEVA},
                   anonimo=True, esperado=401)
        # vacio, de solo espacios, kilometrico o con la contrasena mal: 400
        for datos in ({"usuario": "", "clave": CLAVE_NUEVA},
                      {"usuario": "   ", "clave": CLAVE_NUEVA},
                      {"usuario": "j" * 65, "clave": CLAVE_NUEVA},
                      {"usuario": "colado", "clave": "no-es-esta"}):
            r = self.pedir("POST", "/api/usuario", datos, esperado=400)
            self.assertTrue(r.get("error"), datos)
        # y nada de eso ha tocado el nombre
        self.assertEqual(USUARIO, self.pedir("GET", "/api/ajustes")["usuario"])

        # 64 caracteres justos si valen: el tope es 'mas de 64'
        largo = "j" * 64
        r = self.pedir("POST", "/api/usuario",
                       {"usuario": largo, "clave": CLAVE_NUEVA})
        self.assertEqual(largo, r["usuario"])

        # el cambio de verdad, con tilde y con espacios que hay que recortar
        cookie_vieja = self.cookie_actual()
        r = self.pedir("POST", "/api/usuario",
                       {"usuario": "  %s  " % USUARIO_TILDE,
                        "clave": CLAVE_NUEVA})
        self.assertEqual(USUARIO_TILDE, r["usuario"])
        # la cookie se renueva en la misma respuesta (lleva el nombre dentro)
        cookie = self.cookie_actual()
        self.assertNotEqual(cookie_vieja, cookie)
        self.assertTrue(cookie.startswith(USUARIO_TILDE + "|"), cookie)
        # la sesion sigue viva y el panel ya ensena el nombre nuevo
        self.assertIs(True, self.pedir("GET", "/api/estado")["auth"])
        self.assertEqual(USUARIO_TILDE,
                         self.pedir("GET", "/api/ajustes")["usuario"])

        # y se entra con el nombre nuevo; con el viejo ya no
        self.pedir("POST", "/api/logout")
        r = self.pedir("POST", "/api/login",
                       {"usuario": USUARIO_TILDE, "clave": CLAVE_NUEVA})
        self.assertTrue(r.get("ok"))
        self.pedir("POST", "/api/login",
                   {"usuario": USUARIO, "clave": CLAVE_NUEVA}, esperado=401)
        self.assertIs(True, self.pedir("GET", "/api/estado")["auth"])


if __name__ == "__main__":
    unittest.main()
