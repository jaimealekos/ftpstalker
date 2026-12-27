#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pruebas de los fallos encontrados y corregidos en la 1.1.0.

Sin red exterior: dobles en memoria y, para la API, un servidor en 127.0.0.1.
"""

import ftplib
import hashlib
import http.client
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

from app import ftpcliente, server
from app.auth import MAX_FALLOS, Auth
from app.ftpcliente import ClienteFtp, ErrorRuta
from app.listado import Entrada
from app.planificador import Planificador
from app.store import Store
from tests.test_listado import _ClienteFalso
from tests.test_planificador import (EscanerFalso, StoreFalso, epoch, esperar,
                                     prog_horas)

PROG = {"cada": 6, "unidad": "horas", "ancla": "2026-08-25T09:00",
        "dias_semana": [0, 1, 2, 3, 4, 5, 6]}
FICHERO = Entrada("a.txt", "f", 1, "2026-01-01 00:00")


class ConCarpeta(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ftpstalker_reg_")
        self.addCleanup(shutil.rmtree, self.dir, True)


class TestHistorico(ConCarpeta):
    def setUp(self):
        ConCarpeta.setUp(self)
        self.store = Store(self.dir)
        self.addCleanup(self.store.cerrar)
        self.sid = self._alta()

    def _alta(self):
        return self.store.crear_servidor(
            {"nombre": "x", "host": "ftp.ejemplo.test", "ruta": "/pub",
             "prog": PROG})

    def _escanear(self, entradas, ilistables=()):
        eid = self.store.abrir_escaneo(self.sid, "programado")
        return self.store.cerrar_escaneo_ok(eid, entradas, "mlsd",
                                            ilistables=ilistables)

    def test_carpeta_siempre_prohibida_no_descarta_escaneos(self):
        foto = [FICHERO, Entrada("lost+found", "d", None, None)]
        self._escanear(foto, ["lost+found"])
        self._escanear(foto, ["lost+found"])
        self.assertEqual("ok", self.store.ultimo_escaneo(self.sid)["estado"])

    def test_carpeta_que_deja_de_listarse_si_descarta(self):
        self._escanear([Entrada("d", "d", None, None),
                        Entrada("d/x", "f", 1, None)])
        self._escanear([Entrada("d", "d", None, None)], ["d"])
        self.assertEqual("error",
                         self.store.ultimo_escaneo(self.sid)["estado"])

    def test_nombres_con_separadores_unicode(self):
        raros = [Entrada("a b\u0085c.txt", "f", 1, None)]
        self._escanear(raros)
        self._escanear(raros)
        ultimo = self.store.ultimo_escaneo(self.sid)
        self.assertEqual(("ok", 0), (ultimo["estado"], ultimo["nuevos"]))

    def test_borrar_no_reutiliza_ids(self):
        viejo = self.store.abrir_escaneo(self.sid, "programado")
        self.store.borrar_servidor(self.sid)
        nuevo = self._alta()
        self.assertNotEqual(self.sid, nuevo)
        self.assertNotEqual(viejo, self.store.abrir_escaneo(nuevo, "manual"))
        # y el escaneo huérfano no graba nada en nadie
        self.assertIsNone(self.store.cerrar_escaneo_ok(viejo, [FICHERO],
                                                       "mlsd"))

    def test_cambiar_ruta_empieza_referencia(self):
        self._escanear([FICHERO])
        self.store.editar_servidor(self.sid, {"ruta": "/otra"})
        self._escanear([Entrada("b.txt", "f", 2, None)])
        self.assertEqual("primero",
                         self.store.ultimo_escaneo(self.sid)["estado"])

    def test_deshacer_el_cambio_de_ruta_conserva_la_foto(self):
        self._escanear([FICHERO])
        self.store.editar_servidor(self.sid, {"ruta": "/otra"})
        self.store.editar_servidor(self.sid, {"ruta": "/pub"})
        self._escanear([Entrada("b.txt", "f", 2, None)])
        self.assertEqual("ok", self.store.ultimo_escaneo(self.sid)["estado"])

    def test_volver_tras_escanear_empieza_referencia(self):
        self._escanear([FICHERO])
        for ruta in ("/otra", "/pub"):
            self.store.editar_servidor(self.sid, {"ruta": ruta})
            self._escanear([FICHERO])
            self.assertEqual("primero",
                             self.store.ultimo_escaneo(self.sid)["estado"])

    def test_guardar_sin_cambiar_ruta_sigue_comparando(self):
        self._escanear([FICHERO])
        self.store.editar_servidor(self.sid, {"ruta": "/pub/",
                                              "nombre": "y"})
        self._escanear([Entrada("b.txt", "f", 2, None)])
        ultimo = self.store.ultimo_escaneo(self.sid)
        self.assertEqual(("ok", 1, 1), (ultimo["estado"], ultimo["nuevos"],
                                        ultimo["borrados"]))


class TestRecorrido(unittest.TestCase):
    def test_enlace_nuevo_no_roba_la_carpeta_real(self):
        class ConEnlace(_ClienteFalso):
            def _entrar(self, ruta_abs):
                _ClienteFalso._entrar(self, ruta_abs)
                if ruta_abs == "/zz":
                    self._aqui = "/real"
                return self._aqui
        arbol = {"/": [("real", "d", None, None), ("zz", "l", None, None)],
                 "/real": [("f", "f", 1, None)], "/zz": []}
        rutas = [e.ruta for e in ConEnlace(arbol).listar_arbol("/")[0]]
        self.assertEqual(["real", "real/f", "zz"], rutas)

    def test_mlsd_no_admitida_rehace_con_list(self):
        class SinMlsd(_ClienteFalso):
            def _listar_cwd(self, metodo, tope=None):
                if metodo == "mlsd" and self._aqui == "/d":
                    raise ftplib.error_perm("502 no implementada")
                return _ClienteFalso._listar_cwd(self, metodo)
        cli = SinMlsd({"/": [("d", "d", None, None)],
                       "/d": [("f", "f", 1, None)]})
        cli.mlsd_ok = True
        entradas, metodo, ilistables = cli.listar_arbol("/")
        self.assertEqual("list", metodo)
        self.assertEqual(["d", "d/f"], [e.ruta for e in entradas])
        self.assertEqual([], ilistables)

    def _con_lineas(self, lineas, error=None):
        class Canal(object):
            def retrlines(self, orden, recibir):
                for ln in lineas:
                    recibir(ln)
                if error:
                    raise error

            def close(self):
                pass
        cli = ClienteFtp(host="x", cifrado="ninguno")
        cli.ftp = Canal()
        cli._entrar = lambda ruta: ruta
        return cli

    def test_formato_desconocido_no_es_carpeta_vacia(self):
        self.assertRaises(ErrorRuta,
                          self._con_lineas(["???", "¿¿¿"]).listar_arbol, "/")

    def test_vacia_dicho_con_palabras(self):
        for texto in ("No files found", "/pub:", "total 0"):
            cli = self._con_lineas([texto])
            self.assertEqual(([], []), cli.listar_arbol("/")[::2], texto)

    def test_450_no_files_es_carpeta_vacia(self):
        cli = self._con_lineas([], ftplib.error_temp("450 No files found"))
        self.assertEqual([], cli.listar_arbol("/")[0])

    def test_listado_sin_fin_se_corta(self):
        linea = "-rw-r--r-- 1 a b 5 Jan 01 2020 f%d"
        cli = self._con_lineas(linea % i for i in range(10 ** 9))
        entradas, _metodo, ilistables = cli.listar_arbol("/", tope_entradas=50)
        self.assertIn("*TRUNCADO*", ilistables)
        self.assertLessEqual(len(entradas), 50)

    def test_mlsd_conserva_nombres_con_espacios(self):
        cli = self._con_lineas(["type=file;size=3; con espacio.txt"])
        self.assertEqual(("con espacio.txt", "f", 3),
                         cli._listar_cwd("mlsd")[0][:3])

    def test_cifrado_desconocido_no_cae_a_texto_plano(self):
        self.assertRaises(ValueError, ClienteFtp, host="x", cifrado="tls9")
        self.assertFalse(ftpcliente.probar({"host": "x",
                                            "cifrado": "tls9"})["ok"])


class TestReloj(unittest.TestCase):
    def _plan(self, ultimo):
        store, esc = StoreFalso(), EscanerFalso()
        ahora = datetime.now()
        store.servidores = [{"id": 1, "activo": 1,
                             "prog": prog_horas(ahora - timedelta(hours=26))}]
        store.ultimos[1] = dict(
            ultimo, id=7, inicio=epoch(ahora - timedelta(minutes=30)))
        return esc, Planificador(store, esc)

    def test_escaneo_cortado_por_reinicio_se_recupera(self):
        esc, plan = self._plan({"error": "interrumpido: reinicio",
                                "motivo": "programado"})
        plan._vuelta()
        self.assertTrue(esperar(lambda: esc.llamadas == [(1, "recuperado")]))

    def test_recuperacion_cortada_no_entra_en_bucle(self):
        esc, plan = self._plan({"error": "interrumpido: reinicio",
                                "motivo": "recuperado"})
        plan._vuelta()
        self.assertEqual([], plan._cola)
        self.assertEqual([], esc.llamadas)

    def test_reloj_atrasado_recalcula(self):
        _esc, plan = self._plan({})
        plan._vuelta()
        ahora = datetime.now()
        plan._vuelta_ant = ahora + timedelta(hours=1)
        plan._proximos[1] = ahora + timedelta(hours=40)
        plan._vuelta()
        self.assertLessEqual(plan._proximos[1], ahora + timedelta(hours=7))


class TestCuenta(ConCarpeta):
    def test_rafaga_de_claves_no_salta_el_freno(self):
        auth = Auth(self.dir)
        auth.alta("ana", "clave-buena-1")
        calculos = []
        barrera = threading.Barrier(MAX_FALLOS * 4)
        de_verdad = hashlib.pbkdf2_hmac

        def lento(*a):
            calculos.append(1)
            time.sleep(0.3)     # todas dentro a la vez si no hay freno
            return de_verdad(*a)

        def intento():
            barrera.wait()
            auth.verificar("ana", "mala", "1.1.1.1")

        hilos = [threading.Thread(target=intento)
                 for _ in range(MAX_FALLOS * 4)]
        with mock.patch("app.auth.hashlib.pbkdf2_hmac", lento):
            for h in hilos:
                h.start()
            for h in hilos:
                h.join()
        self.assertEqual(MAX_FALLOS, len(calculos))
        self.assertFalse(auth.verificar("ana", "clave-buena-1", "1.1.1.1"))
        self.assertTrue(auth.verificar("ana", "clave-buena-1", "2.2.2.2"))

    def test_solo_una_alta_simultanea(self):
        auth = Auth(self.dir)
        res = []
        hilos = [threading.Thread(target=lambda i=i: res.append(
            auth.alta("u%d" % i, "clave-buena-1"))) for i in range(6)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()
        self.assertEqual(1, res.count(True))


class TestPeticiones(ConCarpeta):
    def setUp(self):
        ConCarpeta.setUp(self)
        self.store = Store(self.dir)
        self.addCleanup(self.store.cerrar)
        self.auth = Auth(self.dir)
        self.auth.alta("ana", "clave-buena-1")
        plan = Planificador(self.store, lambda s, m, progreso=None: None)
        self.httpd = server.servir("127.0.0.1", 0, self.store, self.auth, plan)
        hilo = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        hilo.start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.cookie = "ftpstalker=" + self.auth.cookie_nueva()

    def pedir(self, metodo, ruta, cuerpo=None, **cabeceras):
        con = http.client.HTTPConnection("127.0.0.1",
                                         self.httpd.server_address[1],
                                         timeout=10)
        self.addCleanup(con.close)
        h = {"Cookie": self.cookie, "Content-Type": "application/json"}
        h.update(cabeceras)
        if cuerpo is not None and not isinstance(cuerpo, str):
            cuerpo = json.dumps(cuerpo)
        con.request(metodo, ruta, body=cuerpo, headers=h)
        resp = con.getresponse()
        return resp.status, json.loads(resp.read().decode("utf-8"))

    def alta(self, **cambios):
        return self.pedir("POST", "/api/servidores",
                          dict({"nombre": "n", "host": "h", "prog": PROG},
                               **cambios))

    def test_cookie_ajena_rara_no_cierra_la_sesion(self):
        _c, r = self.pedir("GET", "/api/estado",
                           Cookie='otra={"a":[1]}; ' + self.cookie)
        self.assertIn("servidores", r)

    def test_origen_de_otra_ip_rechazado(self):
        self.assertEqual(403, self.pedir("POST", "/api/servidores", {},
                                         Origin="http://10.9.9.9")[0])

    def test_id_gigante_es_404(self):
        self.assertEqual(404, self.pedir(
            "GET", "/api/servidores/%s/arbol" % ("9" * 40))[0])

    def test_datos_imposibles_son_400(self):
        for malo in ({"puerto": 70000}, {"puerto": True}, {"cifrado": "x"},
                     {"host": 5}, {"ruta": ["/"]}):
            self.assertEqual(400, self.alta(**malo)[0], malo)
        for crudo in ('{"nombre": NaN}', '{"nombre": "\\ud800"}',
                      "[" * 100000):
            self.assertEqual(400, self.pedir("POST", "/api/servidores",
                                             crudo)[0], crudo[:20])

    def test_probar_sin_nombre(self):
        codigo, r = self.pedir("POST", "/api/probar", {
            "nombre": "", "host": "127.0.0.1", "puerto": 1})
        self.assertEqual((200, False), (codigo, r["ok"]))

    def test_prog_guarda_solo_lo_validado(self):
        codigo, _r = self.alta(prog=dict(PROG, extra="x"))
        self.assertEqual(200, codigo)
        fila = self.pedir("GET", "/api/estado")[1]["servidores"][0]
        self.assertNotIn("extra", fila["prog"])


if __name__ == "__main__":
    unittest.main()
