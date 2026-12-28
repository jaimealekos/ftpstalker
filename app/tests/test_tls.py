#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests de configuracion TLS y del panel por HTTPS.

Se prueba el servidor real en un puerto efimero con un store/auth falsos
(solo lo que tocan /api/estado, /api/ajustes y /api/login). El TLS nativo usa
un certificado autofirmado hecho con openssl en un temporal; si falta la
orden, esas pruebas se saltan.
"""

import http.client
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)

from app import server, tls  # noqa: E402


class _AuthFalsa(object):
    usuario = "admin"

    def __init__(self):
        self.ips = []
        self.verificar_ok = True
        self.token = "token-bueno"

    def configurado(self):
        return True

    def cookie_nueva(self):
        return self.token

    def cookie_valida(self, valor):
        return valor == self.token

    def verificar(self, usuario, clave, ip):
        self.ips.append(ip)
        return self.verificar_ok


class _StoreFalso(object):
    def espacio_por_servidor(self):
        return []

    def ajuste(self, nombre, defecto):
        return defecto


class _PlanificadorFalso(object):
    def estado(self):
        return {}


class _BaseServidor(unittest.TestCase):
    def arrancar(self, cfg=None):
        auth = _AuthFalsa()
        httpd = server.servir("127.0.0.1", 0, _StoreFalso(), auth,
                              _PlanificadorFalso(), hosts_extra=[], tls=cfg)
        puerto = httpd.server_address[1]
        hilo = threading.Thread(target=httpd.serve_forever, daemon=True)
        hilo.start()

        def cerrar():
            httpd.shutdown()
            httpd.server_close()
            hilo.join(timeout=2)

        self.addCleanup(cerrar)
        return httpd, auth, puerto

    def pedir(self, puerto, metodo, ruta, cabeceras=None, cuerpo=None):
        if isinstance(cuerpo, str):
            cuerpo = cuerpo.encode("utf-8")
        conn = http.client.HTTPConnection("127.0.0.1", puerto, timeout=5)
        try:
            conn.request(metodo, ruta, body=cuerpo,
                         headers=dict(cabeceras or {}))
            resp = conn.getresponse()
            datos = resp.read()
            cab = dict((k.lower(), v) for k, v in resp.getheaders())
            return resp.status, cab, datos
        finally:
            conn.close()

    def abrir_crudo(self, puerto, timeout=5):
        sock = socket.create_connection(("127.0.0.1", puerto),
                                        timeout=timeout)
        sock.settimeout(timeout)
        self.addCleanup(sock.close)
        return sock

    def leer_respuesta(self, sock):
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
        return texto.split("\r\n")[0], texto, cuerpo

    def cuerpo_login(self, usuario="admin", clave="clave"):
        return json.dumps({"usuario": usuario, "clave": clave})


class TestConfigTLS(unittest.TestCase):

    def test_sin_variables_no_hay_tls(self):
        cfg = tls.leer({})
        self.assertEqual("", cfg.url)
        self.assertEqual("", cfg.cert)
        self.assertEqual("", cfg.llave)
        self.assertFalse(cfg.nativo)
        self.assertFalse(cfg.seguro)
        with self.assertRaises(tls.ErrorTLS):
            tls.contexto(cfg)

    def test_url_valida_se_guarda_sin_barra_final(self):
        cfg = tls.leer({"FTPSTALKER_URL": "https://panel.ejemplo.test/"})
        self.assertEqual("https://panel.ejemplo.test", cfg.url)
        self.assertTrue(cfg.seguro)
        self.assertFalse(cfg.nativo)
        cfg = tls.leer({"FTPSTALKER_URL": "https://panel.ejemplo.test:8443"})
        self.assertEqual("https://panel.ejemplo.test:8443", cfg.url)

    def test_url_invalidas(self):
        malas = [
            "http://panel.ejemplo.test",
            "ftp://panel.ejemplo.test",
            "https://",
            "https:///ruta",
            "https://panel.ejemplo.test/ruta",
            "https://usuario@panel.ejemplo.test",
            "https://usuario:clave@panel.ejemplo.test",
            "https://panel.ejemplo.test?x=1",
            "https://panel.ejemplo.test?",
            "https://panel.ejemplo.test#trozo",
            "https://panel.ejemplo.test#",
            "https://panel.ejemplo.test:abc",
            "https://panel.ejemplo.test:0",
            "https://panel.ejemplo.test:99999",
            "https://panel ejemplo.test",
        ]
        for valor in malas:
            with self.assertRaises(tls.ErrorTLS, msg=valor):
                tls.leer({"FTPSTALKER_URL": valor})

    def test_certificado_y_llave_van_juntos(self):
        cfg = tls.leer({"FTPSTALKER_TLS_CERT": "cert.pem",
                        "FTPSTALKER_TLS_KEY": "llave.pem"})
        self.assertTrue(cfg.nativo)
        self.assertTrue(cfg.seguro)
        self.assertEqual("", cfg.url)
        for entorno in (
                {"FTPSTALKER_TLS_CERT": "cert.pem"},
                {"FTPSTALKER_TLS_KEY": "llave.pem"},
                {"FTPSTALKER_TLS_CERT": "cert.pem",
                 "FTPSTALKER_TLS_KEY": "llave.pem",
                 "FTPSTALKER_URL": "https://panel.ejemplo.test"}):
            with self.assertRaises(tls.ErrorTLS, msg=repr(entorno)):
                tls.leer(entorno)

    def test_contexto_errores_de_fichero_o_pem(self):
        with tempfile.TemporaryDirectory(prefix="ftpstalker-pem-") as d:
            cert = os.path.join(d, "cert.pem")
            llave = os.path.join(d, "llave.pem")
            with open(cert, "w") as f:
                f.write("esto no es un pem\n")
            with open(llave, "w") as f:
                f.write("tampoco\n")
            for cfg in (
                    tls.Config(cert=os.path.join(d, "no-existe.pem"),
                               llave=os.path.join(d, "no-existe.key")),
                    tls.Config(cert=cert, llave=llave)):
                with self.assertRaises(tls.ErrorTLS) as caso:
                    tls.contexto(cfg)
                self.assertIn("certificado TLS", str(caso.exception))


class TestProxyHTTPS(_BaseServidor):

    URL = "https://panel.ejemplo.test"

    def _cfg(self):
        return tls.leer({"FTPSTALKER_URL": self.URL})

    def test_redireccion_y_destino(self):
        _httpd, _auth, puerto = self.arrancar(self._cfg())
        host_local = "127.0.0.1:%d" % puerto

        # La redireccion sale de la configuracion, no del Host de la peticion
        status, cab, _ = self.pedir(
            puerto, "GET", "/api/estado?x=1",
            {"Host": "panel.ejemplo.test:9999"})
        self.assertEqual(308, status)
        self.assertEqual(self.URL + "/api/estado?x=1", cab["location"])

        # HEAD tambien redirige, con el mismo destino
        status, cab, _ = self.pedir(
            puerto, "HEAD", "/index.html", {"Host": host_local})
        self.assertEqual(308, status)
        self.assertEqual(self.URL + "/index.html", cab["location"])

        # Un self.path raro no se cuelga del destino: se va a la raiz
        sock = self.abrir_crudo(puerto)
        sock.sendall(("GET sinbarra HTTP/1.1\r\nHost: %s\r\n\r\n"
                      % host_local).encode("ascii"))
        linea, cabeceras, _ = self.leer_respuesta(sock)
        self.assertIn(" 308 ", linea)
        self.assertIn("location: %s/" % self.URL, cabeceras.lower())

        # Los caracteres de control tampoco pasan al Location
        sock = self.abrir_crudo(puerto)
        sock.sendall(("GET /a\x7fb HTTP/1.1\r\nHost: %s\r\n\r\n"
                      % host_local).encode("latin-1"))
        linea, cabeceras, _ = self.leer_respuesta(sock)
        self.assertIn(" 308 ", linea)
        self.assertIn("location: %s/" % self.URL, cabeceras.lower())

    def test_post_inseguro_403_y_vacia_el_cuerpo(self):
        _httpd, _auth, puerto = self.arrancar(self._cfg())
        host_local = "127.0.0.1:%d" % puerto
        cuerpo = self.cuerpo_login().encode("utf-8")
        sock = self.abrir_crudo(puerto)
        sock.sendall(
            ("POST /api/login HTTP/1.1\r\nHost: %s\r\n"
             "Content-Type: application/json\r\nContent-Length: %d\r\n\r\n"
             % (host_local, len(cuerpo))).encode("ascii") + cuerpo)
        linea, _cab, respuesta = self.leer_respuesta(sock)
        self.assertIn(" 403 ", linea)
        datos = json.loads(respuesta.decode("utf-8"))
        self.assertEqual(self.URL, datos["url"])
        self.assertIn(self.URL, datos["error"])

        # El cuerpo se ha vaciado: la siguiente peticion por el mismo socket
        # se entiende limpia y redirige.
        sock.sendall(("GET /api/estado HTTP/1.1\r\nHost: %s\r\n\r\n"
                      % host_local).encode("ascii"))
        linea, _cab, _cuerpo = self.leer_respuesta(sock)
        self.assertIn(" 308 ", linea)

    def test_x_forwarded_se_ignora_sin_url(self):
        for cfg in (None, tls.Config()):
            _httpd, _auth, puerto = self.arrancar(cfg)
            status, _cab, cuerpo = self.pedir(
                puerto, "GET", "/api/estado",
                {"Host": "127.0.0.1:%d" % puerto,
                 "X-Forwarded-Proto": "https",
                 "X-Forwarded-For": "203.0.113.9"})
            self.assertEqual(200, status)
            self.assertFalse(json.loads(cuerpo.decode("utf-8"))["auth"])

    def test_x_forwarded_se_ignora_si_el_extremo_no_es_loopback(self):
        _httpd, _auth, puerto = self.arrancar(self._cfg())
        host_local = "127.0.0.1:%d" % puerto
        with mock.patch.object(server.Peticion, "_extremo_loopback",
                               lambda self: False):
            status, cab, _ = self.pedir(
                puerto, "GET", "/api/estado",
                {"Host": host_local, "X-Forwarded-Proto": "https"})
            self.assertEqual(308, status)
            self.assertEqual(self.URL + "/api/estado", cab["location"])
            status, _cab, cuerpo = self.pedir(
                puerto, "POST", "/api/login",
                {"Host": host_local, "X-Forwarded-Proto": "https",
                 "Content-Type": "application/json"},
                self.cuerpo_login())
            self.assertEqual(403, status)
            self.assertEqual(self.URL,
                             json.loads(cuerpo.decode("utf-8"))["url"])

    def test_cookie_host_segura_y_rechazo_de_la_otra(self):
        _httpd, _auth, puerto = self.arrancar(self._cfg())
        host_local = "127.0.0.1:%d" % puerto
        cabeceras = {"Host": host_local, "X-Forwarded-Proto": "https",
                     "Content-Type": "application/json",
                     "Origin": self.URL}
        status, cab, _ = self.pedir(
            puerto, "POST", "/api/login", cabeceras, self.cuerpo_login())
        self.assertEqual(200, status)
        puesta = cab["set-cookie"]
        self.assertIn("__Host-ftpstalker=token-bueno", puesta)
        self.assertIn("Secure", puesta)
        self.assertIn("Path=/", puesta)
        self.assertNotIn("SameSite=Strict", puesta)

        # Solo el nombre __Host- vale en conexion segura
        status, _cab, cuerpo = self.pedir(
            puerto, "GET", "/api/ajustes",
            {"Host": host_local, "X-Forwarded-Proto": "https",
             "Cookie": "__Host-ftpstalker=token-bueno"})
        self.assertEqual(200, status)
        self.assertEqual("admin",
                         json.loads(cuerpo.decode("utf-8"))["usuario"])
        status, _cab, _cuerpo = self.pedir(
            puerto, "GET", "/api/ajustes",
            {"Host": host_local, "X-Forwarded-Proto": "https",
             "Cookie": "ftpstalker=token-bueno"})
        self.assertEqual(401, status)

        # En HTTP plano, la cookie de siempre y sin Secure
        _httpd2, _auth2, puerto2 = self.arrancar(None)
        host2 = "127.0.0.1:%d" % puerto2
        status, cab, _ = self.pedir(
            puerto2, "POST", "/api/login",
            {"Host": host2, "Content-Type": "application/json"},
            self.cuerpo_login())
        self.assertEqual(200, status)
        puesta = cab["set-cookie"]
        self.assertIn("ftpstalker=token-bueno", puesta)
        self.assertNotIn("__Host-", puesta)
        self.assertNotIn("Secure", puesta)
        status, _cab, _cuerpo = self.pedir(
            puerto2, "GET", "/api/ajustes",
            {"Host": host2, "Cookie": "ftpstalker=token-bueno"})
        self.assertEqual(200, status)
        status, _cab, _cuerpo = self.pedir(
            puerto2, "GET", "/api/ajustes",
            {"Host": host2, "Cookie": "__Host-ftpstalker=token-bueno"})
        self.assertEqual(401, status)

    def test_ip_del_freno_de_login(self):
        _httpd, auth, puerto = self.arrancar(self._cfg())
        host_local = "127.0.0.1:%d" % puerto

        def login(extra=None):
            cab = {"Host": host_local, "X-Forwarded-Proto": "https",
                   "Content-Type": "application/json"}
            cab.update(extra or {})
            self.pedir(puerto, "POST", "/api/login", cab,
                       self.cuerpo_login())
            return auth.ips[-1]

        # Detras del proxy local vale el ultimo valor de la cadena
        self.assertEqual(
            "203.0.113.7",
            login({"X-Forwarded-For": "198.51.100.1, 203.0.113.7"}))
        self.assertEqual("2001:db8::1",
                         login({"X-Forwarded-For": "2001:db8::1"}))
        # Si el ultimo no es IP, o la cabecera falta, la conexion manda
        self.assertEqual("127.0.0.1",
                         login({"X-Forwarded-For": "no-es-una-ip"}))
        self.assertEqual("127.0.0.1",
                         login({"X-Forwarded-For": "198.51.100.1, basura"}))
        self.assertEqual("127.0.0.1", login())

        # Sin URL configurada no se hace caso de X-Forwarded-For
        _httpd2, auth2, puerto2 = self.arrancar(None)
        self.pedir(puerto2, "POST", "/api/login",
                   {"Host": "127.0.0.1:%d" % puerto2,
                    "Content-Type": "application/json",
                    "X-Forwarded-For": "203.0.113.7"},
                   self.cuerpo_login())
        self.assertEqual(["127.0.0.1"], auth2.ips)

        # Y con extremo que no es loopback, tampoco
        with mock.patch.object(server.Peticion, "_extremo_loopback",
                               lambda self: False):
            self.assertEqual("127.0.0.1",
                             login({"X-Forwarded-For": "203.0.113.7"}))

    def test_origin(self):
        _httpd, _auth, puerto = self.arrancar(self._cfg())
        host_local = "127.0.0.1:%d" % puerto

        def login(origin, host=host_local, seguro=True):
            cab = {"Host": host, "Content-Type": "application/json",
                   "Origin": origin}
            if seguro:
                cab["X-Forwarded-Proto"] = "https"
            return self.pedir(puerto, "POST", "/api/login", cab,
                              self.cuerpo_login())[0]

        # El origen exacto de la URL publica vale aunque no sea el Host
        self.assertEqual(200, login(self.URL))
        # En conexion segura un Origin http:// se rechaza, aunque coincida
        self.assertEqual(403, login("http://panel.ejemplo.test"))
        self.assertEqual(403, login("http://" + host_local, host_local))
        self.assertEqual(403, login("https://otro.invalid"))

        # En HTTP sin URL, el mismo origen que el Host sigue valiendo
        _httpd2, _auth2, puerto2 = self.arrancar(None)
        host2 = "127.0.0.1:%d" % puerto2
        status, _cab, _cuerpo = self.pedir(
            puerto2, "POST", "/api/login",
            {"Host": host2, "Content-Type": "application/json",
             "Origin": "http://" + host2}, self.cuerpo_login())
        self.assertEqual(200, status)
        status, _cab, _cuerpo = self.pedir(
            puerto2, "POST", "/api/login",
            {"Host": host2, "Content-Type": "application/json",
             "Origin": "http://otro.invalid"}, self.cuerpo_login())
        self.assertEqual(403, status)

    def test_origen_de_otro_puerto_de_la_misma_maquina_no_vale(self):
        _httpd, _auth, puerto = self.arrancar(tls.Config(url=self.URL))
        nombre = self.URL.split("//")[1].split(":")[0]
        cab = {"Host": nombre, "Content-Type": "application/json",
               "X-Forwarded-Proto": "https"}
        for origen, esperado in ((self.URL, 200),
                                 ("https://%s:9999" % nombre, 403)):
            cab["Origin"] = origen
            codigo, _c, _d = self.pedir(puerto, "POST", "/api/login", cab,
                                        self.cuerpo_login())
            self.assertEqual(codigo, esperado, origen)

    def test_puerto_443_se_quita_como_hace_el_navegador(self):
        self.assertEqual(
            tls.leer({"FTPSTALKER_URL": "https://a.test:443/"}).url,
            "https://a.test")


class TestTLSNativo(_BaseServidor):

    def _certificado(self):
        if shutil.which("openssl") is None:
            self.skipTest("falta la orden openssl")
        d = tempfile.mkdtemp(prefix="ftpstalker-tls-")
        self.addCleanup(shutil.rmtree, d, True)
        cert = os.path.join(d, "cert.pem")
        llave = os.path.join(d, "llave.pem")
        orden = ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                 "-sha256", "-keyout", llave, "-out", cert, "-days", "1",
                 "-subj", "/CN=localhost"]
        try:
            subprocess.run(orden, check=True, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=30)
        except (OSError, subprocess.CalledProcessError) as e:
            self.skipTest("openssl no pudo crear el certificado: %s" % e)
        return cert, llave

    def _cfg_nativa(self):
        cert, llave = self._certificado()
        return tls.leer({"FTPSTALKER_TLS_CERT": cert,
                         "FTPSTALKER_TLS_KEY": llave})

    def _cliente_tls(self):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx

    def _pedir_tls(self, puerto, metodo, ruta, cabeceras=None, cuerpo=None):
        if isinstance(cuerpo, str):
            cuerpo = cuerpo.encode("utf-8")
        conn = http.client.HTTPSConnection(
            "127.0.0.1", puerto, timeout=5, context=self._cliente_tls())
        try:
            conn.request(metodo, ruta, body=cuerpo,
                         headers=dict(cabeceras or {}))
            resp = conn.getresponse()
            datos = resp.read()
            cab = dict((k.lower(), v) for k, v in resp.getheaders())
            version = conn.sock.version() if conn.sock is not None else None
            return resp.status, cab, datos, version
        finally:
            conn.close()

    def test_nativo_https_tls13_y_cookie(self):
        cfg = self._cfg_nativa()
        httpd, _auth, puerto = self.arrancar(cfg)
        self.assertIs(cfg, httpd.tls)
        self.assertIsNotNone(httpd.ssl_context)
        self.assertEqual(ssl.TLSVersion.TLSv1_3,
                         httpd.ssl_context.minimum_version)

        host_local = "127.0.0.1:%d" % puerto
        status, _cab, cuerpo, version = self._pedir_tls(
            puerto, "GET", "/api/estado", {"Host": host_local})
        self.assertEqual(200, status)
        self.assertFalse(json.loads(cuerpo.decode("utf-8"))["auth"])
        self.assertEqual("TLSv1.3", version)

        status, cab, _cuerpo, _version = self._pedir_tls(
            puerto, "POST", "/api/login",
            {"Host": host_local, "Content-Type": "application/json"},
            self.cuerpo_login())
        self.assertEqual(200, status)
        self.assertIn("__Host-ftpstalker=token-bueno", cab["set-cookie"])
        self.assertIn("Secure", cab["set-cookie"])

    def test_tls_12_se_rechaza(self):
        _httpd, _auth, puerto = self.arrancar(self._cfg_nativa())
        ctx = self._cliente_tls()
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.maximum_version = ssl.TLSVersion.TLSv1_2
        sock = socket.create_connection(("127.0.0.1", puerto), timeout=5)
        try:
            with self.assertRaises((ssl.SSLError, OSError)):
                ctx.wrap_socket(sock, server_hostname="localhost")
        finally:
            try:
                sock.close()
            except OSError:
                pass
        # El servidor sigue vivo y atendiendo por TLS 1.3
        status, _cab, _cuerpo, _version = self._pedir_tls(
            puerto, "GET", "/api/estado",
            {"Host": "127.0.0.1:%d" % puerto})
        self.assertEqual(200, status)

    def test_cliente_callado_no_bloquea_a_otro(self):
        _httpd, _auth, puerto = self.arrancar(self._cfg_nativa())
        callado = socket.create_connection(("127.0.0.1", puerto), timeout=5)
        self.addCleanup(callado.close)
        # Se deja conectar y no manda nada; el accept no debe quedarse en el
        # handshake esperando a este cliente.
        time.sleep(0.2)
        status, _cab, _cuerpo, _version = self._pedir_tls(
            puerto, "GET", "/api/estado",
            {"Host": "127.0.0.1:%d" % puerto})
        self.assertEqual(200, status)

    def test_apretón_fallido_cierra_sin_tumbar_el_servidor(self):
        _httpd, _auth, puerto = self.arrancar(self._cfg_nativa())
        malo = socket.create_connection(("127.0.0.1", puerto), timeout=5)
        self.addCleanup(malo.close)
        malo.settimeout(2)
        malo.sendall(b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n")
        try:
            while malo.recv(4096):
                pass
        except OSError:
            pass
        status, _cab, _cuerpo, _version = self._pedir_tls(
            puerto, "GET", "/api/estado",
            {"Host": "127.0.0.1:%d" % puerto})
        self.assertEqual(200, status)


if __name__ == "__main__":
    unittest.main()
