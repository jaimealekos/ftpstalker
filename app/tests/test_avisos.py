#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pruebas del modulo de avisos: reglas, encaje, redaccion, disparo, HTTP."""

from __future__ import annotations

import contextlib
import datetime
import http.client
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from unittest import mock

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)

from app import avisos as avisos_mod
from app import server
from app.avisos import Avisos, HoraLocal, ReglaInvalida, encaja, redactar, \
    validar_regla
from app.auth import Auth
from app.listado import Entrada
from app.store import Store


class FakeNotifier(object):
    """Notificador de mentira que apunta las llamadas."""

    def __init__(self, ruta, **kw):
        self.ruta = ruta
        self.kw = kw
        self.calls = []
        self.active = False
        self.fail = False
        self.started = 0
        self.stopped = 0
        self.intentos = 0

    def notify(self, titulo, cuerpo="", **kw):
        self.intentos += 1
        if self.fail:
            raise RuntimeError("fallo simulado del notificador")
        self.calls.append({
            "titulo": titulo,
            "cuerpo": cuerpo,
            "level": kw.get("level"),
            "url": kw.get("url"),
            "kind": kw.get("kind"),
            "dedupe_key": kw.get("dedupe_key"),
        })
        return len(self.calls)

    def is_active(self):
        return self.active

    def start(self):
        self.started += 1

    def stop(self):
        self.stopped += 1

    def _state(self):
        return {"app_name": "ftpstalker", "channels": [], "bell": {}}

    def _inbox_test(self):
        return {"ok": True}


def _cambio(ruta, tipo, es_dir=0, antes=None, despues=None, nombre=None,
            carpeta=None):
    if nombre is None:
        nombre = ruta.rsplit("/", 1)[-1]
    if carpeta is None:
        carpeta = ruta.rsplit("/", 1)[0] if "/" in ruta else ""
    return {
        "ruta": ruta, "carpeta": carpeta, "nombre": nombre, "tipo": tipo,
        "es_dir": es_dir, "tam_antes": antes, "tam_despues": despues,
        "fecha_antes": None, "fecha_despues": None,
    }


class BaseAvisos(unittest.TestCase):

    def setUp(self):
        if sys.version_info < (3, 12):
            self.skipTest("la libreria de notificaciones exige Python 3.12")
        self.tmp = tempfile.mkdtemp(prefix="ftpstalker-avisos-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = Store(self.tmp)
        self.addCleanup(self.store.cerrar)
        self.fake = None
        self.avisos = self._nuevo_avisos()

    def _nuevo_avisos(self, activo=False, fallando=False):
        def crear(ruta, **kw):
            self.fake = FakeNotifier(ruta, **kw)
            self.fake.active = activo
            self.fake.fail = fallando
            return self.fake
        return Avisos(self.store, self.tmp, crear_notifier=crear)

    def _servidor(self, nombre="Debian"):
        return self.store.crear_servidor({
            "nombre": nombre, "host": "ftp.ejemplo.test", "prog": {},
        })

    def _vacio(self):
        self.store.poner_ajuste("avisos_reglas", "[]")

    def _ok(self, sid, entradas):
        eid = self.store.abrir_escaneo(sid, "manual")
        return self.store.cerrar_escaneo_ok(eid, entradas, "mlsd")

    def _error(self, sid, texto):
        eid = self.store.abrir_escaneo(sid, "manual")
        self.store.cerrar_escaneo_error(eid, texto)
        return self.store.escaneo(eid)

    def _fecha_escaneo(self, eid, inicio, fin):
        with self.store._lock, self.store._con:
            self.store._con.execute(
                "UPDATE escaneos SET inicio=?, fin=? WHERE id=?",
                (inicio, fin, eid))


class TestReglasYValidacion(BaseAvisos):

    def test_validar_regla_defaults_y_limites(self):
        r = validar_regla({"nombre": "  Mi regla  "}, [1, 2])
        self.assertEqual("Mi regla", r["nombre"])
        self.assertTrue(r["activa"])
        self.assertEqual("cambios", r["clase"])
        self.assertTrue(r["todos"])
        self.assertEqual([], r["servidores"])
        self.assertEqual(["N", "B", "M"], r["tipos"])
        self.assertEqual("", r["incluye"])
        self.assertEqual("", r["excluye"])
        self.assertEqual("", r["carpeta"])
        self.assertEqual(1, r["minimo"])
        self.assertEqual(2, r["fallos"])
        self.assertEqual("normal", r["nivel"])

        r = validar_regla({
            "nombre": "otra", "todos": False, "servidores": [2, 2],
            "tipos": ["M", "N"], "carpeta": "/pub/", "minimo": 4,
            "fallos": 5, "nivel": "info", "activa": False,
        }, [1, 2])
        self.assertEqual([2], r["servidores"])
        self.assertEqual(["N", "M"], r["tipos"])
        self.assertEqual("pub", r["carpeta"])
        self.assertFalse(r["activa"])

        malas = [
            "no es objeto",
            {"nombre": ""},
            {"nombre": "x" * 81},
            {"nombre": "x", "clase": "otra"},
            {"nombre": "x", "activa": 1},
            {"nombre": "x", "todos": False, "servidores": []},
            {"nombre": "x", "todos": False, "servidores": [99]},
            {"nombre": "x", "tipos": []},
            {"nombre": "x", "tipos": ["N", "X"]},
            {"nombre": "x", "minimo": 0},
            {"nombre": "x", "minimo": 100001},
            {"nombre": "x", "minimo": True},
            {"nombre": "x", "fallos": 0},
            {"nombre": "x", "fallos": 51},
            {"nombre": "x", "nivel": "critico"},
            {"nombre": "x", "incluye": "a" * 501},
            {"nombre": "x", "excluye": 3},
            {"nombre": "x", "carpeta": 3},
        ]
        for datos in malas:
            with self.assertRaises(ReglaInvalida, msg=repr(datos)):
                validar_regla(datos, [1, 2])

        with self.assertRaises(ReglaInvalida) as ctx:
            validar_regla({"nombre": "x", "todos": False}, [])
        self.assertEqual("Elige al menos un servidor", str(ctx.exception))

    def test_fabrica_corrupto_ids_y_crud(self):
        estado = self.avisos.estado()
        self.assertTrue(estado["disponible"])
        self.assertEqual("", estado["motivo"])
        self.assertEqual(2, len(estado["reglas"]))
        self.assertEqual(1, estado["reglas"][0]["id"])
        self.assertEqual("Cambios en cualquier servidor",
                         estado["reglas"][0]["nombre"])
        self.assertEqual("normal", estado["reglas"][0]["nivel"])
        self.assertEqual(2, estado["reglas"][1]["id"])
        self.assertEqual("averia", estado["reglas"][1]["clase"])
        self.assertEqual("urgent", estado["reglas"][1]["nivel"])
        self.assertEqual(2, estado["reglas"][1]["fallos"])

        # una lista vacia guardada sigue vacia: no vuelven las de fabrica
        self.store.poner_ajuste("avisos_reglas", "[]")
        self.assertEqual([], self.avisos.estado()["reglas"])

        # JSON corrupto: print, lista vacia y sin sobrescribir
        self.store.poner_ajuste("avisos_reglas", "{mal")
        salida = io.StringIO()
        with contextlib.redirect_stdout(salida):
            reglas = self.avisos.estado()["reglas"]
        self.assertEqual([], reglas)
        self.assertIn("avisos:", salida.getvalue())
        self.assertEqual("{mal", self.store.ajuste("avisos_reglas", ""))

        # los ids no se reutilizan aunque se borre el ultimo
        sid = self._servidor()
        self.store.poner_ajuste("avisos_reglas", "[]")
        r1 = self.avisos.crear({"nombre": "uno", "todos": False,
                                "servidores": [sid]})
        self.assertEqual(3, r1["id"])
        r2 = self.avisos.crear({"nombre": "dos"})
        self.assertEqual(4, r2["id"])
        self.assertTrue(self.avisos.borrar(4))
        self.assertFalse(self.avisos.borrar(4))
        self.assertIsNone(self.avisos.editar(99, {"nombre": "nada"}))
        r3 = self.avisos.crear({"nombre": "tres"})
        self.assertEqual(5, r3["id"])

        # editar normaliza y conserva el id
        editada = self.avisos.editar(3, {"nombre": "uno editado",
                                         "todos": True})
        self.assertEqual(3, editada["id"])
        self.assertEqual("uno editado", editada["nombre"])
        self.assertTrue(editada["todos"])

        # editar con todos=false y sin servidores: mensaje del contrato
        with self.assertRaises(ReglaInvalida) as ctx:
            self.avisos.editar(3, {"nombre": "x", "todos": False})
        self.assertEqual("Elige al menos un servidor", str(ctx.exception))

        # activas_por_servidor cuenta solo activas que cubren
        self.store.poner_ajuste("avisos_reglas", "[]")
        sid2 = self._servidor("Otro")
        self.avisos.crear({"nombre": "todas", "activa": True, "todos": True})
        self.avisos.crear({"nombre": "apagada", "activa": False,
                           "todos": True})
        self.avisos.crear({"nombre": "solo2", "activa": True,
                           "todos": False, "servidores": [sid2]})
        self.avisos.crear({"nombre": "solo1", "activa": True,
                           "todos": False, "servidores": [sid]})
        cuentas = self.avisos.activas_por_servidor()
        self.assertEqual(2, cuentas[sid])
        self.assertEqual(2, cuentas[sid2])

    def test_servidor_borrado_no_se_convierte_en_todos(self):
        sid = self._servidor()
        self._vacio()
        regla = self.avisos.crear({"nombre": "solo este", "todos": False,
                                   "servidores": [sid]})
        self.avisos.olvidar_servidor(sid)
        guardada = self.avisos.estado()["reglas"][0]
        self.assertEqual(regla["id"], guardada["id"])
        self.assertFalse(guardada["todos"])
        self.assertEqual([], guardada["servidores"])
        # no cubre a ningun servidor, tampoco a uno nuevo
        sid2 = self._servidor("Nuevo")
        cuentas = self.avisos.activas_por_servidor()
        self.assertEqual(0, cuentas[sid])
        self.assertEqual(0, cuentas[sid2])
        # y editar esa regla vacia obliga a elegir servidor
        with self.assertRaises(ReglaInvalida) as ctx:
            self.avisos.editar(regla["id"], guardada)
        self.assertEqual("Elige al menos un servidor", str(ctx.exception))


class TestEncaje(BaseAvisos):

    def test_patrones_carpeta_y_mayusculas(self):
        base = {"nombre": "r", "todos": True, "clase": "cambios",
                "tipos": ["N"], "incluye": "", "excluye": "",
                "carpeta": "Pub"}
        regla = validar_regla(base, [])

        self.assertTrue(encaja(regla, _cambio("Pub/foto.JPG", "N")))
        self.assertTrue(encaja(regla, _cambio("Pub/sub/foto.jpg", "N")))
        self.assertFalse(encaja(regla, _cambio("Publico/foto.jpg", "N")))
        self.assertFalse(encaja(regla, _cambio("pub/foto.jpg", "N")))
        self.assertFalse(encaja(regla, _cambio("Pub/foto.jpg", "B")))

        # contiene, sin comodines, sobre la ruta entera
        r = validar_regla(dict(base, carpeta="", incluye="Foto"), [])
        self.assertTrue(encaja(r, _cambio("dir/fotografia.txt", "N")))
        self.assertFalse(encaja(r, _cambio("dir/otra.txt", "N")))

        # comodines contra nombre y ruta; casefold; separadores coma/salto
        r = validar_regla(dict(base, carpeta="",
                               incluye="*.JPG, /tmp/*\notro[12].txt"), [])
        self.assertTrue(encaja(r, _cambio("a/b/Foto.jpg", "N")))
        self.assertTrue(encaja(r, _cambio("/tmp/x.bin", "N")))
        self.assertTrue(encaja(r, _cambio("d/otro1.txt", "N")))
        self.assertFalse(encaja(r, _cambio("d/otro3.txt", "N")))

        # incluye vacio = todo; excluye gana siempre
        r = validar_regla(dict(base, carpeta="", incluye="",
                               excluye="*.tmp, borrador"), [])
        self.assertTrue(encaja(r, _cambio("a/foto.jpg", "N")))
        self.assertFalse(encaja(r, _cambio("a/foto.tmp", "N")))
        self.assertFalse(encaja(r, _cambio("a/Borrador.txt", "N")))


class TestTransEscaneo(BaseAvisos):

    def test_primer_escaneo_callado(self):
        sid = self._servidor()
        fila = self._ok(sid, [Entrada("a.txt", "f", 10,
                                      "2026-01-01 00:00")])
        self.assertEqual("primero", fila["estado"])
        # Aunque hubiera filas de cambio, 'primero' no genera avisos.
        with self.store._lock, self.store._con:
            self.store._con.execute(
                "INSERT INTO cambios (escaneo_id, servidor_id, ruta,"
                " carpeta, nombre, tipo, es_dir, tam_despues)"
                " VALUES (?,?,?,?,?,?,0,?)",
                (fila["id"], sid, "a.txt", "", "a.txt", "N", 10))
            self.store._con.execute(
                "UPDATE escaneos SET nuevos=1 WHERE id=?", (fila["id"],))
        fila = self.store.escaneo(fila["id"])
        self.avisos.tras_escaneo(fila)
        self.assertEqual([], self.fake.calls)

    def test_minimo_no_avisa_ni_se_los_queda(self):
        sid = self._servidor()
        self._vacio()
        # urgente exige 2 pero solo encaja 1: no avisa ni lo consume
        self.avisos.crear({"nombre": "urgente min2", "clase": "cambios",
                           "nivel": "urgent", "minimo": 2,
                           "incluye": "a.txt"})
        # normal min1 lo recoge despues
        self.avisos.crear({"nombre": "normal min1", "clase": "cambios",
                           "nivel": "normal", "minimo": 1})
        self._ok(sid, [])
        fila = self._ok(sid, [Entrada("a.txt", "f", 10,
                                      "2026-01-01 00:00")])
        self.assertEqual("ok", fila["estado"])
        self.avisos.tras_escaneo(fila)
        self.assertEqual(1, len(self.fake.calls))
        self.assertEqual("normal", self.fake.calls[0]["level"])
        self.assertIn("+ a.txt", self.fake.calls[0]["cuerpo"])

    def test_reparto_entre_dos_reglas_sin_duplicar(self):
        sid = self._servidor()
        self._vacio()
        r_urgente = self.avisos.crear({
            "nombre": "urgente txt", "clase": "cambios",
            "nivel": "urgent", "minimo": 1, "incluye": "*.txt",
            "id": 50,
        })
        self.avisos.crear({
            "nombre": "normal todo", "clase": "cambios",
            "nivel": "normal", "minimo": 1,
        })
        self._ok(sid, [])
        fila = self._ok(sid, [
            Entrada("a.txt", "f", 10, "2026-01-01 00:00"),
            Entrada("b.log", "f", 20, "2026-01-01 00:00"),
        ])
        self.avisos.tras_escaneo(fila)
        self.assertEqual(2, len(self.fake.calls))
        # la urgente va primero aunque su id sea mayor
        self.assertEqual("urgent", self.fake.calls[0]["level"])
        self.assertIn("Debian: 1 nuevo", self.fake.calls[0]["titulo"])
        self.assertEqual("+ a.txt (10 B)", self.fake.calls[0]["cuerpo"])
        self.assertIn("cambios:%s:%s" % (fila["id"], r_urgente["id"]),
                      self.fake.calls[0]["dedupe_key"])
        self.assertEqual("normal", self.fake.calls[1]["level"])
        self.assertEqual("+ b.log (20 B)", self.fake.calls[1]["cuerpo"])
        self.assertNotIn("a.txt", self.fake.calls[1]["cuerpo"])
        for llamada in self.fake.calls:
            self.assertEqual("cambios", llamada["kind"])
            self.assertIsNone(llamada["url"])

    def test_enlace_a_la_ficha_del_servidor(self):
        sid = self._servidor()
        self.avisos.poner_url("http://panel.local:9104/")
        self._ok(sid, [])
        self.avisos.tras_escaneo(self._ok(sid, [
            Entrada("a.txt", "f", 5, "2026-01-01 00:00")]))
        self.assertEqual("http://panel.local:9104/#/srv/%d" % sid,
                         self.fake.calls[0]["url"])

    def test_servidor_no_cubierto_y_regla_apagada(self):
        sid1 = self._servidor("Uno")
        sid2 = self._servidor("Dos")
        self._vacio()
        self.avisos.crear({"nombre": "solo dos", "clase": "cambios",
                           "todos": False, "servidores": [sid2]})
        self.avisos.crear({"nombre": "apagada", "clase": "cambios",
                           "activa": False, "todos": True})
        self._ok(sid1, [])
        fila = self._ok(sid1, [Entrada("a.txt", "f", 5,
                                       "2026-01-01 00:00")])
        self.avisos.tras_escaneo(fila)
        self.assertEqual([], self.fake.calls)

        self._ok(sid2, [])
        fila2 = self._ok(sid2, [Entrada("b.txt", "f", 6,
                                        "2026-01-01 00:00")])
        self.avisos.tras_escaneo(fila2)
        self.assertEqual(1, len(self.fake.calls))
        self.assertIn("Dos", self.fake.calls[0]["titulo"])

    def test_averia_justo_en_n_y_no_en_n_mas_uno(self):
        sid = self._servidor()
        self._vacio()
        self.avisos.crear({"nombre": "cae", "clase": "averia",
                           "fallos": 2, "nivel": "info"})
        f1 = self._error(sid, "timeout 1")
        self.assertEqual(1, self.store.racha_errores(sid, f1["id"])["n"])
        self.avisos.tras_escaneo(f1)
        self.assertEqual([], self.fake.calls)
        f2 = self._error(sid, "timeout 2")
        racha2 = self.store.racha_errores(sid, f2["id"])
        self.assertEqual(2, racha2["n"])
        self.assertEqual(f1["inicio"], racha2["desde"])
        self.avisos.tras_escaneo(f2)
        self.assertEqual(1, len(self.fake.calls))
        self.assertEqual("Debian: 2 escaneos fallidos seguidos",
                         self.fake.calls[0]["titulo"])
        self.assertEqual("timeout 2", self.fake.calls[0]["cuerpo"])
        self.assertEqual("info", self.fake.calls[0]["level"])
        self.assertEqual("averia", self.fake.calls[0]["kind"])
        self.assertEqual("averia:%s" % f2["id"],
                         self.fake.calls[0]["dedupe_key"])
        f3 = self._error(sid, "timeout 3")
        self.avisos.tras_escaneo(f3)
        self.assertEqual(1, len(self.fake.calls))

    def test_averia_n_uno_titulo(self):
        sid = self._servidor()
        self._vacio()
        self.avisos.crear({"nombre": "cae ya", "clase": "averia",
                           "fallos": 1, "nivel": "urgent"})
        f1 = self._error(sid, "connection refused")
        self.avisos.tras_escaneo(f1)
        self.assertEqual(1, len(self.fake.calls))
        self.assertEqual("Debian no responde",
                         self.fake.calls[0]["titulo"])
        self.assertEqual("urgent", self.fake.calls[0]["level"])

    def test_vuelta_a_funcionar_y_nivel_capado(self):
        sid = self._servidor()
        self._vacio()
        self.avisos.crear({"nombre": "cae", "clase": "averia",
                           "fallos": 2, "nivel": "urgent"})
        self._ok(sid, [])
        f1 = self._error(sid, "e1")
        f2 = self._error(sid, "e2")
        self.avisos.tras_escaneo(f1)
        self.avisos.tras_escaneo(f2)
        self.fake.calls[:] = []
        fila = self._ok(sid, [Entrada("a.txt", "f", 1,
                                      "2026-01-01 00:00")])
        self.assertEqual("ok", fila["estado"])
        self.avisos.tras_escaneo(fila)
        self.assertEqual(1, len(self.fake.calls))
        self.assertEqual("Debian vuelve a funcionar",
                         self.fake.calls[0]["titulo"])
        self.assertTrue(self.fake.calls[0]["cuerpo"].startswith(
            "Falló 2 veces seguidas, desde hace "))
        self.assertTrue(self.fake.calls[0]["cuerpo"].endswith("."))
        self.assertEqual("normal", self.fake.calls[0]["level"])
        self.assertEqual("vuelta:%s" % fila["id"],
                         self.fake.calls[0]["dedupe_key"])

    def test_vuelta_singular(self):
        sid = self._servidor()
        self._vacio()
        self.avisos.crear({"nombre": "cae", "clase": "averia",
                           "fallos": 1, "nivel": "info"})
        self._ok(sid, [])
        self.avisos.tras_escaneo(self._error(sid, "e1"))
        self.fake.calls[:] = []
        fila = self._ok(sid, [Entrada("a.txt", "f", 1,
                                      "2026-01-01 00:00")])
        self.avisos.tras_escaneo(fila)
        self.assertEqual(1, len(self.fake.calls))
        self.assertIn("Falló 1 vez seguida, desde hace",
                      self.fake.calls[0]["cuerpo"])
        self.assertEqual("info", self.fake.calls[0]["level"])

    def test_interrumpido_y_corriendo_ignorados(self):
        sid = self._servidor()
        self._vacio()
        self.avisos.crear({"nombre": "cae", "clase": "averia",
                           "fallos": 2, "nivel": "normal"})
        f1 = self._error(sid, "timeout 1")
        f_int = self._error(sid, "interrumpido: corte del programa")
        self.store.abrir_escaneo(sid, "manual")  # se queda 'corriendo'
        f3 = self._error(sid, "timeout 3")
        self.avisos.tras_escaneo(f1)
        self.avisos.tras_escaneo(f_int)
        self.avisos.tras_escaneo(f3)
        self.assertEqual(1, len(self.fake.calls))
        self.assertEqual("Debian: 2 escaneos fallidos seguidos",
                         self.fake.calls[0]["titulo"])
        self.assertEqual("averia:%s" % f3["id"],
                         self.fake.calls[0]["dedupe_key"])

    def test_notifier_que_lanza_no_rompe_tras_escaneo(self):
        sid = self._servidor()
        self._vacio()
        self.avisos.crear({"nombre": "a", "nivel": "urgent",
                           "incluye": "a.txt"})
        self.avisos.crear({"nombre": "b", "nivel": "normal",
                           "incluye": "b.txt"})
        self._ok(sid, [])
        fila = self._ok(sid, [
            Entrada("a.txt", "f", 1, "2026-01-01 00:00"),
            Entrada("b.txt", "f", 2, "2026-01-01 00:00"),
        ])
        self.fake.fail = True
        salida = io.StringIO()
        with contextlib.redirect_stdout(salida):
            self.avisos.tras_escaneo(fila)
        self.assertIn("avisos:", salida.getvalue())
        # el fallo de una regla no impide intentar la siguiente
        self.assertEqual(2, self.fake.intentos)

    def test_tras_escaneo_sin_servidor_o_no_dict(self):
        self.avisos.tras_escaneo(None)
        self.avisos.tras_escaneo({"estado": "ok"})
        self.avisos.tras_escaneo({"id": 1, "estado": "ok",
                                  "servidor_id": None})
        self.assertEqual([], self.fake.calls)


class TestRedactar(unittest.TestCase):

    def test_titulo_singular_plural_y_miles(self):
        cambios = [
            _cambio("a", "N", despues=10),
            _cambio("b", "B", antes=20),
            _cambio("c", "M", antes=1, despues=2),
        ]
        titulo, cuerpo = redactar("Debian", cambios)
        self.assertEqual("Debian: 1 nuevo, 1 borrado, 1 modificado",
                         titulo)
        self.assertEqual(
            "+ a (10 B)\n− b (20 B)\n~ c (1 B → 2 B)", cuerpo)

        muchos = ([_cambio("f%04d" % i, "N", despues=1)
                   for i in range(1234)] +
                  [_cambio("m", "M", antes=1, despues=1)])
        titulo, _ = redactar("Debian", muchos)
        self.assertEqual("Debian: 1.234 nuevos, 1 modificado", titulo)

    def test_tamanos_y_modificados(self):
        cambios = [
            _cambio("a", "M", antes=1024, despues=1024),
            _cambio("b", "M", antes=None, despues=1048576),
            _cambio("c", "M", antes=1024 * 1024 * 1024 * 4,
                    despues=int(4.2 * 1024 ** 3)),
            _cambio("d", "M", antes=None, despues=None),
            _cambio("e", "N", despues=None),
            _cambio("f", "N", despues=1536),
            _cambio("g", "B", antes=10 * 1024, despues=None),
        ]
        _, cuerpo = redactar("S", cambios)
        lineas = cuerpo.splitlines()
        self.assertEqual("~ a (1,0 KB)", lineas[0])
        self.assertEqual("~ b (1,0 MB)", lineas[1])
        self.assertTrue(lineas[2].startswith("~ c (4,0 GB → "))
        self.assertTrue(lineas[2].endswith(" GB)"))
        self.assertEqual("~ d", lineas[3])
        self.assertEqual("+ e", lineas[4])
        self.assertEqual("+ f (1,5 KB)", lineas[5])
        self.assertEqual("− g (10,0 KB)", lineas[6])

    def test_colapso_carpeta_y_recorte(self):
        cambios = [
            _cambio("fotos", "N", es_dir=1),
            _cambio("fotos/a.jpg", "N", antes=None, despues=10),
            _cambio("fotos/sub", "N", es_dir=1),
            _cambio("fotos/sub/b.jpg", "N", antes=None, despues=20),
        ]
        titulo, cuerpo = redactar("Debian", cambios)
        self.assertEqual("Debian: 4 nuevos", titulo)
        self.assertEqual("+ fotos/ (carpeta, 3 dentro)", cuerpo)

        # el recorte cuenta lineas mostradas, no elementos colapsados
        cambios = [_cambio("fotos", "N", es_dir=1)]
        cambios += [_cambio("fotos/f%02d" % i, "N", despues=1)
                    for i in range(100)]
        cambios += [_cambio("z%02d" % i, "N", despues=1)
                    for i in range(11)]
        _, cuerpo = redactar("Debian", cambios)
        lineas = cuerpo.splitlines()
        self.assertEqual(11, len(lineas))
        self.assertEqual("+ fotos/ (carpeta, 100 dentro)", lineas[0])
        self.assertEqual("…y 2 más", lineas[-1])

        # carpeta borrada con contenido del mismo tipo
        cambios = [
            _cambio("viejos", "B", es_dir=1),
            _cambio("viejos/a", "B", antes=5),
        ]
        _, cuerpo = redactar("Debian", cambios)
        self.assertEqual("− viejos/ (carpeta, 1 dentro)", cuerpo)


class TestFormatos(unittest.TestCase):

    def test_tamanos_y_duraciones_en_el_limite(self):
        self.assertEqual("1,0 MB", avisos_mod._tamano(1048575))
        self.assertEqual("1023 B", avisos_mod._tamano(1023))
        self.assertEqual("1 segundo", avisos_mod._duracion(1))
        _, cuerpo = redactar("X", [_cambio("a.iso", "M", antes=4 * 2 ** 30,
                                           despues=4 * 2 ** 30 + 5)])
        self.assertEqual("~ a.iso (4,0 GB)", cuerpo)


class TestEnsayo(BaseAvisos):

    def test_ensayar_cambios_y_ventana(self):
        sid = self._servidor()
        self._vacio()
        self.avisos.crear({"nombre": "otra que no cuenta", "minimo": 1})
        self._ok(sid, [])
        f1 = self._ok(sid, [Entrada("a.txt", "f", 10,
                                    "2026-01-01 00:00")])
        f2 = self._ok(sid, [
            Entrada("a.txt", "f", 10, "2026-01-01 00:00"),
            Entrada("b.txt", "f", 20, "2026-01-01 00:00"),
            Entrada("c.txt", "f", 30, "2026-01-01 00:00"),
        ])
        # separar fechas para que el ejemplo sea f2 inequivocamente
        ahora = int(time.time())
        self._fecha_escaneo(f1["id"], ahora - 100, ahora - 100)
        self._fecha_escaneo(f2["id"], ahora - 50, ahora - 50)

        r = self.avisos.ensayar({"nombre": "todas", "clase": "cambios",
                                  "minimo": 1})
        self.assertEqual(30, r["dias"])
        self.assertEqual(2, r["avisos"])
        self.assertIsNotNone(r["ejemplo"])
        self.assertEqual("Debian: 2 nuevos", r["ejemplo"]["titulo"])
        self.assertEqual(ahora - 50, r["ejemplo"]["cuando"])

        r = self.avisos.ensayar({"nombre": "min2", "minimo": 2})
        self.assertEqual(1, r["avisos"])
        self.assertEqual("Debian: 2 nuevos", r["ejemplo"]["titulo"])

        r = self.avisos.ensayar({"nombre": "nada", "incluye": "*.log"})
        self.assertEqual(0, r["avisos"])
        self.assertIsNone(r["ejemplo"])

        # lo anterior a 30 dias queda fuera de la ventana
        viejo = int(time.time()) - 31 * 86400
        self._fecha_escaneo(f2["id"], viejo, viejo)
        r = self.avisos.ensayar({"nombre": "todas", "minimo": 1})
        self.assertEqual(1, r["avisos"])
        self.assertEqual("Debian: 1 nuevo", r["ejemplo"]["titulo"])

        # no guarda ni modifica las reglas
        self.assertEqual(1, len(self.avisos.estado()["reglas"]))
        with self.assertRaises(ReglaInvalida):
            self.avisos.ensayar({"nombre": "", "minimo": 1})

    def test_ensayar_averias_y_vuelta(self):
        sid = self._servidor()
        self._ok(sid, [])
        f1 = self._error(sid, "e1")
        f2 = self._error(sid, "e2")
        f_int = self._error(sid, "interrumpido: x")
        f_ok = self._ok(sid, [Entrada("a.txt", "f", 1,
                                      "2026-01-01 00:00")])
        ahora = int(time.time())
        self._fecha_escaneo(f1["id"], ahora - 200, ahora - 200)
        self._fecha_escaneo(f2["id"], ahora - 150, ahora - 150)
        self._fecha_escaneo(f_int["id"], ahora - 100, ahora - 100)
        self._fecha_escaneo(f_ok["id"], ahora - 50, ahora - 50)
        r = self.avisos.ensayar({"nombre": "cae", "clase": "averia",
                                  "fallos": 2})
        self.assertEqual(2, r["avisos"])
        self.assertEqual("Debian vuelve a funcionar",
                         r["ejemplo"]["titulo"])
        self.assertEqual(ahora - 50, r["ejemplo"]["cuando"])

        r = self.avisos.ensayar({"nombre": "cae3", "clase": "averia",
                                  "fallos": 3})
        self.assertEqual(0, r["avisos"])
        self.assertIsNone(r["ejemplo"])


    def test_averia_larga_sin_consulta_por_escaneo(self):
        sid = self._servidor()
        ahora = int(time.time())
        # tres fallos antes de la ventana de 30 días y cuatro dentro
        for i in range(7):
            fila = self._error(sid, "timeout")
            t = ahora - (31 * 86400 if i < 3 else 1000) + i
            self._fecha_escaneo(fila["id"], t, t)
        with mock.patch.object(self.store, "racha_errores",
                               wraps=self.store.racha_errores) as racha:
            cinco = self.avisos.ensayar(
                {"nombre": "x", "clase": "averia", "fallos": 5})
            self.assertEqual(1, racha.call_count)
        self.assertEqual(1, cinco["avisos"])
        self.assertIn("5 escaneos fallidos", cinco["ejemplo"]["titulo"])
        # el segundo fallo cayó fuera de la ventana: no cuenta
        dos = self.avisos.ensayar(
            {"nombre": "x", "clase": "averia", "fallos": 2})
        self.assertEqual(0, dos["avisos"])

    def test_dias_reales_si_se_llega_al_tope(self):
        sid = self._servidor()
        self._ok(sid, [])
        ahora = int(time.time())
        for i in range(3):
            fila = self._ok(sid, [Entrada("a%d" % i, "f", 1,
                                          "2026-01-01 00:00")])
            t = ahora - (3 - i) * 86400 + 60
            self._fecha_escaneo(fila["id"], t, t)
        with mock.patch.object(avisos_mod, "MAX_ESCANEOS_ENSAYO", 2):
            r = self.avisos.ensayar({"nombre": "x"})
        self.assertEqual(2, r["avisos"])
        self.assertEqual(2, r["dias"])


class TestNoDisponible(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ftpstalker-avisos-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = Store(self.tmp)
        self.addCleanup(self.store.cerrar)

    @unittest.skipUnless(sys.version_info >= (3, 12),
                         "con Python viejo el motivo es otro")
    def test_fallo_al_crear_notifier_503_y_motivo(self):
        def boom(ruta, **kw):
            raise RuntimeError("sin base de notificaciones")
        av = Avisos(self.store, self.tmp, crear_notifier=boom)
        self.assertFalse(av.disponible)
        self.assertIn("sin base de notificaciones", av.motivo)
        self.assertFalse(av.hay_via())
        estado = av.estado()
        self.assertFalse(estado["disponible"])
        self.assertEqual(av.motivo, estado["motivo"])
        self.assertFalse(estado["activo"])
        self.assertEqual(2, len(estado["reglas"]))
        av.arrancar()
        av.parar()
        codigo, cuerpo = av.atender("GET", "/state", None)
        self.assertEqual(503, codigo)
        self.assertEqual({"error": av.motivo}, cuerpo)

    def test_python_menor_312_motivo_exacto(self):
        llamadas = []

        def crear(ruta, **kw):
            llamadas.append(ruta)
            return object()
        with mock.patch.object(avisos_mod.sys, "version_info", (3, 8, 0)):
            av = Avisos(self.store, self.tmp, crear_notifier=crear)
        self.assertFalse(av.disponible)
        self.assertEqual(
            "Las notificaciones necesitan Python 3.12 o más nuevo; "
            "este servidor tiene 3.8. El resto del programa funciona igual.",
            av.motivo)
        self.assertEqual([], llamadas)
        codigo, cuerpo = av.atender("POST", "/inbox/test", {})
        self.assertEqual(503, codigo)
        self.assertEqual({"error": av.motivo}, cuerpo)


class TestUrlYOrigen(BaseAvisos):

    def test_poner_url_y_recordar_origen(self):
        self.avisos.poner_url("http://panel.local:9104")
        self.assertEqual("http://panel.local:9104",
                         self.avisos.estado()["url_panel"])
        self.avisos.poner_url("")
        self.assertEqual("", self.avisos.estado()["url_panel"])
        for mala in ("ftp://x", "panel.local", "http://"):
            with self.assertRaises(ReglaInvalida):
                self.avisos.poner_url(mala)

        # loopback/localhost no se recuerda
        for origen in ("http://localhost:9104",
                       "http://127.0.0.1:9104",
                       "http://[::1]:9104",
                       "http://sub.localhost:9104",
                       "no-es-url"):
            self.avisos.recordar_origen(origen)
            self.assertEqual("", self.avisos.estado()["url_panel"])

        # un origen de red se guarda solo si esta vacia
        self.avisos.recordar_origen("http://192.168.1.20:9104")
        self.assertEqual("http://192.168.1.20:9104",
                         self.avisos.estado()["url_panel"])
        self.avisos.recordar_origen("http://otro.ejemplo:9104")
        self.assertEqual("http://192.168.1.20:9104",
                         self.avisos.estado()["url_panel"])

    def test_arrancar_parar_y_estado_activo(self):
        self.avisos.arrancar()
        self.avisos.parar()
        self.assertEqual(1, self.fake.started)
        self.assertEqual(1, self.fake.stopped)
        self.assertFalse(self.avisos.hay_via())
        self.assertFalse(self.avisos.estado()["activo"])
        self.fake.active = True
        self.assertTrue(self.avisos.hay_via())
        self.assertTrue(self.avisos.estado()["activo"])
        # atender usa la API de la libreria con el notifier falso
        codigo, cuerpo = self.avisos.atender("GET", "/state", None)
        self.assertEqual(200, codigo)
        self.assertEqual("ftpstalker", cuerpo["app_name"])
        codigo, cuerpo = self.avisos.atender("POST", "/inbox/test", {})
        self.assertEqual(200, codigo)
        self.assertTrue(cuerpo["ok"])


class TestHoraLocal(unittest.TestCase):

    @unittest.skipUnless(hasattr(time, "tzset"), "Windows no tiene tzset")
    def test_europe_madrid_invierno_verano_y_cambios(self):
        viejo_tz = os.environ.get("TZ")
        try:
            os.environ["TZ"] = "Europe/Madrid"
            time.tzset()
            z = HoraLocal()
            invierno = datetime.datetime(2026, 1, 15, 12, 0, tzinfo=z)
            verano = datetime.datetime(2026, 7, 15, 12, 0, tzinfo=z)
            self.assertEqual(datetime.timedelta(hours=1),
                             invierno.utcoffset())
            self.assertEqual(datetime.timedelta(hours=2),
                             verano.utcoffset())
            self.assertEqual(datetime.timedelta(0), invierno.dst())
            self.assertEqual(datetime.timedelta(hours=1), verano.dst())
            self.assertEqual("CET", invierno.tzname())
            self.assertEqual("CEST", verano.tzname())

            # vuelta a invierno: las 02:30 ocurren dos veces
            primera = datetime.datetime(2026, 10, 25, 2, 30, tzinfo=z,
                                        fold=0)
            segunda = datetime.datetime(2026, 10, 25, 2, 30, tzinfo=z,
                                        fold=1)
            self.assertEqual(datetime.timedelta(hours=2),
                             primera.utcoffset())
            self.assertEqual(datetime.timedelta(hours=1),
                             segunda.utcoffset())

            # paso a verano: las 02:30 no existen (hueco)
            hueco0 = datetime.datetime(2026, 3, 29, 2, 30, tzinfo=z,
                                       fold=0)
            hueco1 = datetime.datetime(2026, 3, 29, 2, 30, tzinfo=z,
                                       fold=1)
            self.assertEqual(datetime.timedelta(hours=1),
                             hueco0.utcoffset())
            self.assertEqual(datetime.timedelta(hours=2),
                             hueco1.utcoffset())

            utc = datetime.timezone.utc
            loc_v = datetime.datetime(2026, 7, 15, 12, 0,
                                      tzinfo=utc).astimezone(z)
            self.assertEqual((14, 0), (loc_v.hour, loc_v.minute))
            self.assertEqual(datetime.timedelta(hours=2), loc_v.utcoffset())
            loc_i = datetime.datetime(2026, 1, 15, 12, 0,
                                      tzinfo=utc).astimezone(z)
            self.assertEqual((13, 0), (loc_i.hour, loc_i.minute))
            self.assertEqual(datetime.timedelta(hours=1), loc_i.utcoffset())

            ante = datetime.datetime(2026, 10, 25, 0, 30,
                                     tzinfo=utc).astimezone(z)
            desp = datetime.datetime(2026, 10, 25, 1, 30,
                                     tzinfo=utc).astimezone(z)
            self.assertEqual((2, 30), (ante.hour, ante.minute))
            self.assertEqual(0, ante.fold)
            self.assertEqual((2, 30), (desp.hour, desp.minute))
            self.assertEqual(1, desp.fold)
        finally:
            if viejo_tz is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = viejo_tz
            if hasattr(time, "tzset"):
                time.tzset()


class TestNotifierReal(unittest.TestCase):

    @unittest.skipUnless(sys.version_info >= (3, 12),
                         "la libreria exige Python 3.12")
    def test_libreria_real_sin_arrancar_hilo(self):
        tmp = tempfile.mkdtemp(prefix="ftpstalker-avisos-real-")
        self.addCleanup(shutil.rmtree, tmp, True)
        store = Store(tmp)
        self.addCleanup(store.cerrar)
        av = Avisos(store, tmp)
        self.assertTrue(av.disponible, av.motivo)
        self.assertEqual("", av.motivo)
        self.assertTrue(os.path.isfile(os.path.join(tmp,
                                                    "notificaciones.db")))
        estado = av.estado()
        self.assertTrue(estado["disponible"])
        self.assertEqual("", estado["motivo"])
        codigo, cuerpo = av.atender("GET", "/state", None)
        self.assertEqual(200, codigo)
        self.assertEqual("ftpstalker", cuerpo["app_name"])
        # la dirección se cambia sin reiniciar tocando un atributo interno
        # de la librería: si allí se renombra, tiene que saltar aquí
        self.assertIsNone(vars(av._notifier)["_app_url"])
        av.poner_url("http://panel.local:9104")
        self.assertEqual("http://panel.local:9104",
                         vars(av._notifier)["_app_url"])


class TestServidores(BaseAvisos):

    def _ajuste(self):
        crudo = self.store.ajuste("avisos_servidores", "")
        return json.loads(crudo) if crudo else {}

    def test_modo_de_partida_estructura_y_estado(self):
        sid = self._servidor()
        self.assertIsNone(self.store.ajuste("avisos_servidores", None))
        lista = self.avisos.servidores()
        self.assertEqual(1, len(lista))
        e = lista[0]
        self.assertEqual(sid, e["id"])
        self.assertEqual("Debian", e["nombre"])
        self.assertEqual("general", e["modo"])
        c, a = e["cambios"], e["averia"]
        self.assertEqual(0, c["id"])
        self.assertEqual("Avisos propios", c["nombre"])
        self.assertEqual("cambios", c["clase"])
        self.assertFalse(c["todos"])
        self.assertEqual([sid], c["servidores"])
        self.assertTrue(c["activa"])
        self.assertEqual(["N", "B", "M"], c["tipos"])
        self.assertEqual("", c["incluye"])
        self.assertEqual("", c["excluye"])
        self.assertEqual("", c["carpeta"])
        self.assertEqual(1, c["minimo"])
        self.assertEqual("normal", c["nivel"])
        self.assertEqual(0, a["id"])
        self.assertEqual("Avisos propios", a["nombre"])
        self.assertEqual("averia", a["clase"])
        self.assertFalse(a["todos"])
        self.assertEqual([sid], a["servidores"])
        self.assertTrue(a["activa"])
        self.assertEqual(2, a["fallos"])
        self.assertEqual("urgent", a["nivel"])
        self.assertEqual(lista, self.avisos.estado()["servidores"])

    def test_propio_deja_de_recibir_todos_y_recibe_suyas(self):
        sid = self._servidor()
        self._vacio()
        self.avisos.crear({"nombre": "general log", "todos": True,
                           "incluye": "*.log"})
        self.avisos.poner_servidor(sid, {
            "modo": "propio", "cambios": {"incluye": "*.txt"}})
        self._ok(sid, [])
        f_log = self._ok(sid, [Entrada("x.log", "f", 1,
                                       "2026-01-01 00:00")])
        self.avisos.tras_escaneo(f_log)
        self.assertEqual([], self.fake.calls)
        f_txt = self._ok(sid, [Entrada("y.txt", "f", 2,
                                       "2026-01-01 00:00")])
        self.avisos.tras_escaneo(f_txt)
        self.assertEqual(1, len(self.fake.calls))
        self.assertEqual("Debian: 1 nuevo", self.fake.calls[0]["titulo"])
        self.assertIn("+ y.txt", self.fake.calls[0]["cuerpo"])
        self.assertEqual("cambios:%s:0" % f_txt["id"],
                         self.fake.calls[0]["dedupe_key"])
        self.assertEqual("normal", self.fake.calls[0]["level"])

    def test_propio_regla_que_lo_nombra_sigue_valiendo(self):
        sid = self._servidor()
        self._vacio()
        r = self.avisos.crear({"nombre": "nombrada", "todos": False,
                               "servidores": [sid], "incluye": "*.log"})
        self.avisos.poner_servidor(sid, {
            "modo": "propio", "cambios": {"activa": False}})
        self._ok(sid, [])
        f = self._ok(sid, [Entrada("a.log", "f", 1,
                                   "2026-01-01 00:00")])
        self.avisos.tras_escaneo(f)
        self.assertEqual(1, len(self.fake.calls))
        self.assertEqual("cambios:%s:%s" % (f["id"], r["id"]),
                         self.fake.calls[0]["dedupe_key"])

    def test_propio_averia_sale_la_suya_y_no_la_de_todos(self):
        sid = self._servidor()
        self._vacio()
        self.avisos.crear({"nombre": "de todos", "todos": True,
                           "clase": "averia", "fallos": 1})
        self.avisos.poner_servidor(sid, {
            "modo": "propio", "averia": {"fallos": 2, "nivel": "info"}})
        self.avisos.tras_escaneo(self._error(sid, "caido"))
        self.assertEqual([], self.fake.calls)
        self.avisos.tras_escaneo(self._error(sid, "caido"))
        self.assertEqual(1, len(self.fake.calls))
        self.assertEqual("info", self.fake.calls[0]["level"])

    def test_bloque_nulo_cuenta_como_corrupto(self):
        sid = self._servidor()
        self.store.poner_ajuste("avisos_servidores", json.dumps(
            {str(sid): {"modo": "silencio", "cambios": None, "averia": {}}}))
        self.assertEqual("general", self.avisos.servidores()[0]["modo"])

    def test_silencio_calla_todo_incluida_nombrada(self):
        sid = self._servidor()
        self._vacio()
        self.avisos.crear({"nombre": "nombrada", "todos": False,
                           "servidores": [sid], "clase": "cambios"})
        self.avisos.crear({"nombre": "nombrada averia", "todos": False,
                           "servidores": [sid], "clase": "averia",
                           "fallos": 1, "nivel": "urgent"})
        self.avisos.poner_servidor(sid, {"modo": "silencio"})
        self._ok(sid, [])
        f_ok = self._ok(sid, [Entrada("a.txt", "f", 1,
                                      "2026-01-01 00:00")])
        self.avisos.tras_escaneo(f_ok)
        e1 = self._error(sid, "e1")
        e2 = self._error(sid, "e2")
        self.avisos.tras_escaneo(e1)
        self.avisos.tras_escaneo(e2)
        f_vuelta = self._ok(sid, [])
        self.avisos.tras_escaneo(f_vuelta)
        self.assertEqual([], self.fake.calls)

    def test_otro_servidor_no_se_entera_del_modo(self):
        sid = self._servidor("Uno")
        otro = self._servidor("Dos")
        self._vacio()
        self.avisos.crear({"nombre": "todos", "todos": True})
        self.avisos.poner_servidor(sid, {"modo": "silencio"})
        self._ok(sid, [])
        self._ok(otro, [])
        f_sid = self._ok(sid, [Entrada("a.txt", "f", 1,
                                       "2026-01-01 00:00")])
        self.avisos.tras_escaneo(f_sid)
        self.assertEqual([], self.fake.calls)
        f_otro = self._ok(otro, [Entrada("b.txt", "f", 1,
                                         "2026-01-01 00:00")])
        self.avisos.tras_escaneo(f_otro)
        self.assertEqual(1, len(self.fake.calls))
        self.assertIn("Dos", self.fake.calls[0]["titulo"])

    def test_propia_y_nombrada_mismo_cambio_una_sola_vez(self):
        sid = self._servidor()
        self._vacio()
        self.avisos.crear({"nombre": "nombrada", "todos": False,
                           "servidores": [sid], "incluye": "*.txt"})
        self.avisos.poner_servidor(sid, {"modo": "propio"})
        self._ok(sid, [])
        fila = self._ok(sid, [Entrada("a.txt", "f", 1,
                                      "2026-01-01 00:00")])
        self.avisos.tras_escaneo(fila)
        self.assertEqual(1, len(self.fake.calls))
        self.assertEqual("cambios:%s:0" % fila["id"],
                         self.fake.calls[0]["dedupe_key"])

    def test_volver_conserva_propio_y_campos_ausentes(self):
        sid = self._servidor()
        otro = self._servidor("Otro")
        self._vacio()
        e = self.avisos.poner_servidor(sid, {
            "modo": "propio",
            "cambios": {"incluye": "*.jpg", "nivel": "info",
                        "minimo": 5, "id": 99, "nombre": "otro",
                        "clase": "averia", "todos": True,
                        "servidores": [otro]},
            "averia": {"fallos": 7, "nivel": "normal"},
        })
        self.assertEqual(0, e["cambios"]["id"])
        self.assertEqual("Avisos propios", e["cambios"]["nombre"])
        self.assertEqual("cambios", e["cambios"]["clase"])
        self.assertFalse(e["cambios"]["todos"])
        self.assertEqual([sid], e["cambios"]["servidores"])
        self.assertEqual("*.jpg", e["cambios"]["incluye"])
        self.assertEqual("info", e["cambios"]["nivel"])
        self.assertEqual(5, e["cambios"]["minimo"])
        self.assertEqual(7, e["averia"]["fallos"])
        e2 = self.avisos.poner_servidor(sid, {
            "modo": "propio", "cambios": {"activa": False}})
        self.assertFalse(e2["cambios"]["activa"])
        self.assertEqual("*.jpg", e2["cambios"]["incluye"])
        self.assertEqual(5, e2["cambios"]["minimo"])
        self.assertEqual(7, e2["averia"]["fallos"])
        for modo in ("general", "silencio", "propio"):
            e3 = self.avisos.poner_servidor(sid, {"modo": modo})
            self.assertEqual(modo, e3["modo"])
            self.assertFalse(e3["cambios"]["activa"])
            self.assertEqual("*.jpg", e3["cambios"]["incluye"])
            self.assertEqual(7, e3["averia"]["fallos"])

    def test_validacion_modo_apagado_y_nombrada(self):
        sid = self._servidor()
        self._vacio()
        self.assertIsNone(self.avisos.poner_servidor(
            999, {"modo": "general"}))
        self.assertIsNone(self.avisos.ensayar_servidor(
            999, {"modo": "general"}))
        for malo in ("raro", None, 3):
            with self.assertRaises(ReglaInvalida):
                self.avisos.poner_servidor(sid, {"modo": malo})
        with self.assertRaises(ReglaInvalida):
            self.avisos.poner_servidor(sid, {})
        with self.assertRaises(ReglaInvalida) as ctx:
            self.avisos.poner_servidor(sid, {
                "modo": "propio",
                "cambios": {"activa": False},
                "averia": {"activa": False}})
        self.assertEqual("Enciende al menos un aviso o silencia el servidor.",
                         str(ctx.exception))
        r = self.avisos.crear({"nombre": "apagada", "todos": False,
                               "servidores": [sid], "activa": False})
        with self.assertRaises(ReglaInvalida):
            self.avisos.poner_servidor(sid, {
                "modo": "propio", "cambios": {"activa": False},
                "averia": {"activa": False}})
        self.avisos.editar(r["id"], {"nombre": "activa", "todos": False,
                                     "servidores": [sid], "activa": True})
        e = self.avisos.poner_servidor(sid, {
            "modo": "propio", "cambios": {"activa": False},
            "averia": {"activa": False}})
        self.assertFalse(e["cambios"]["activa"])
        self.assertFalse(e["averia"]["activa"])
        with self.assertRaises(ReglaInvalida):
            self.avisos.ensayar_servidor(sid, {"modo": "raro"})

    def test_borrar_servidor_borra_su_entrada(self):
        sid = self._servidor()
        self.avisos.poner_servidor(sid, {"modo": "propio"})
        self.assertIn(str(sid), self._ajuste())
        self.avisos.olvidar_servidor(sid)
        self.assertNotIn(str(sid), self._ajuste())
        self.assertEqual("propio",
                         self.avisos.poner_servidor(sid, {
                             "modo": "propio"})["modo"])

    def test_json_corrupto_cuenta_ausente_y_no_reescribe(self):
        sid = self._servidor()
        salida = io.StringIO()
        for crudo in ("{mal", "[]"):
            self.store.poner_ajuste("avisos_servidores", crudo)
            with contextlib.redirect_stdout(salida):
                lista = self.avisos.servidores()
            self.assertEqual("general", lista[0]["modo"])
            self.assertIn("avisos:", salida.getvalue())
            self.assertEqual(crudo,
                             self.store.ajuste("avisos_servidores", ""))
        sid2 = self._servidor("Otro")
        self.avisos.poner_servidor(sid2, {
            "modo": "propio", "cambios": {"incluye": "*.md"}})
        crudo = self._ajuste()
        crudo[str(sid)] = {"modo": "raro"}
        crudo[str(sid2 + 100)] = {"modo": "propio"}
        texto = json.dumps(crudo)
        self.store.poner_ajuste("avisos_servidores", texto)
        salida = io.StringIO()
        with contextlib.redirect_stdout(salida):
            lista = dict((e["id"], e) for e in self.avisos.servidores())
        self.assertEqual("general", lista[sid]["modo"])
        self.assertEqual("propio", lista[sid2]["modo"])
        self.assertEqual("*.md", lista[sid2]["cambios"]["incluye"])
        self.assertIn("avisos:", salida.getvalue())
        self.assertEqual(texto,
                         self.store.ajuste("avisos_servidores", ""))
        self.avisos.poner_servidor(sid, {"modo": "silencio"})
        guardado = self._ajuste()
        self.assertEqual("silencio", guardado[str(sid)]["modo"])
        self.assertEqual("propio", guardado[str(sid2)]["modo"])
        self.assertNotIn(str(sid2 + 100), guardado)

    def test_recuento_por_modo(self):
        sid1 = self._servidor("Gen")
        sid2 = self._servidor("Pro")
        sid3 = self._servidor("Sil")
        self._vacio()
        self.avisos.crear({"nombre": "todos", "todos": True})
        self.avisos.crear({"nombre": "nombra propio", "todos": False,
                           "servidores": [sid2]})
        self.avisos.crear({"nombre": "nombra sil", "todos": False,
                           "servidores": [sid3]})
        self.avisos.poner_servidor(sid2, {"modo": "propio"})
        self.avisos.poner_servidor(sid3, {"modo": "silencio"})
        cuentas = self.avisos.activas_por_servidor()
        self.assertEqual(1, cuentas[sid1])
        self.assertEqual(3, cuentas[sid2])
        self.assertEqual(0, cuentas[sid3])
        self.avisos.poner_servidor(sid2, {
            "modo": "propio", "cambios": {"activa": False}})
        self.assertEqual(2, self.avisos.activas_por_servidor()[sid2])

    def test_ensayo_general_sin_exceptuados(self):
        gen = self._servidor("Gen")
        pro = self._servidor("Pro")
        sil = self._servidor("Sil")
        self._vacio()
        self.avisos.poner_servidor(pro, {"modo": "propio"})
        self.avisos.poner_servidor(sil, {"modo": "silencio"})
        for sid in (gen, pro, sil):
            self._ok(sid, [])
            self._ok(sid, [Entrada("a.txt", "f", 1,
                                   "2026-01-01 00:00")])
        r = self.avisos.ensayar({"nombre": "todos", "todos": True})
        self.assertEqual(1, r["avisos"])
        self.assertEqual("Gen: 1 nuevo", r["ejemplo"]["titulo"])
        r = self.avisos.ensayar({
            "nombre": "nombrados", "todos": False,
            "servidores": [gen, pro, sil]})
        self.assertEqual(2, r["avisos"])

    def test_ensayar_servidor_tres_modos_y_suma(self):
        sid = self._servidor()
        self._vacio()
        self.avisos.crear({"nombre": "g txt", "todos": True,
                           "incluye": "*.txt"})
        self.avisos.crear({"nombre": "n log", "todos": False,
                           "servidores": [sid], "incluye": "*.log"})
        self._ok(sid, [])
        ahora = int(time.time())
        a = Entrada("a.txt", "f", 1, "2026-01-01 00:00")
        b = Entrada("b.log", "f", 2, "2026-01-01 00:00")
        c = Entrada("c.txt", "f", 3, "2026-01-01 00:00")
        fa = self._ok(sid, [a])
        fb = self._ok(sid, [a, b])
        fc = self._ok(sid, [a, b, c])
        e1 = self._error(sid, "e1")
        e2 = self._error(sid, "e2")
        self._fecha_escaneo(fa["id"], ahora - 300, ahora - 300)
        self._fecha_escaneo(fb["id"], ahora - 200, ahora - 200)
        self._fecha_escaneo(fc["id"], ahora - 150, ahora - 150)
        self._fecha_escaneo(e1["id"], ahora - 100, ahora - 100)
        self._fecha_escaneo(e2["id"], ahora - 50, ahora - 50)
        r = self.avisos.ensayar_servidor(sid, {"modo": "general"})
        self.assertEqual(3, r["avisos"])
        self.assertEqual(30, r["dias"])
        self.assertEqual(ahora - 150, r["ejemplo"]["cuando"])
        self.assertEqual("Debian: 1 nuevo", r["ejemplo"]["titulo"])
        r = self.avisos.ensayar_servidor(sid, {
            "modo": "propio", "cambios": {"activa": False}})
        self.assertEqual(2, r["avisos"])
        self.assertEqual(ahora - 50, r["ejemplo"]["cuando"])
        self.assertEqual("Debian: 2 escaneos fallidos seguidos",
                         r["ejemplo"]["titulo"])
        r = self.avisos.ensayar_servidor(sid, {"modo": "silencio"})
        self.assertEqual({"dias": 30, "avisos": 0, "ejemplo": None}, r)
        self.assertEqual("general", self.avisos.servidores()[0]["modo"])


def _pedir(opener, base, metodo, ruta, datos=None, cabeceras=None):
    cuerpo = None
    cab = dict(cabeceras or {})
    if datos is not None:
        cuerpo = json.dumps(datos).encode("utf-8")
        cab.setdefault("Content-Type", "application/json")
    elif metodo != "GET":
        cuerpo = b""
        cab.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(base + ruta, data=cuerpo, headers=cab,
                                 method=metodo)
    try:
        with opener.open(req, timeout=10) as resp:
            return resp.getcode(), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


class _PlanVacio(object):
    def estado(self):
        return {}

    def ejecutar_ahora(self, sid):
        pass


class TestHttp(unittest.TestCase):

    def setUp(self):
        if sys.version_info < (3, 12):
            self.skipTest("la libreria de notificaciones exige Python 3.12")
        self.tmp = tempfile.mkdtemp(prefix="ftpstalker-avisos-http-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = Store(self.tmp)
        self.addCleanup(self.store.cerrar)
        self.auth = Auth(self.tmp)

    def _levantar(self, avisos=None, hosts_extra=None, configurar=True):
        httpd = server.servir("127.0.0.1", 0, self.store, self.auth,
                              _PlanVacio(), hosts_extra=hosts_extra,
                              avisos=avisos)
        hilo = threading.Thread(target=httpd.serve_forever, daemon=True)
        hilo.start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        base = "http://127.0.0.1:%d" % httpd.server_address[1]
        jar = CookieJar()
        opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(jar))
        if configurar:
            codigo, _ = _pedir(opener, base, "POST", "/api/setup",
                               {"usuario": "admin",
                                "clave": "secretisima1"})
            self.assertEqual(200, codigo)
        anonimo = urllib.request.build_opener()
        return base, opener, anonimo

    def _avisos_falsos(self):
        self.fake = None

        def crear(ruta, **kw):
            self.fake = FakeNotifier(ruta, **kw)
            return self.fake
        return Avisos(self.store, self.tmp, crear_notifier=crear)

    def test_sin_avisos_404_y_estado_omite(self):
        base, opener, anonimo = self._levantar(avisos=None)
        for metodo, ruta in (("GET", "/api/avisos"),
                             ("GET", "/api/notificaciones/state"),
                             ("POST", "/api/avisos/reglas"),
                             ("POST", "/api/avisos/ensayo"),
                             ("PUT", "/api/avisos/reglas/1"),
                             ("DELETE", "/api/avisos/reglas/1"),
                             ("POST", "/api/notificaciones/inbox/test")):
            codigo, _ = _pedir(opener, base, metodo, ruta,
                               {} if metodo != "GET" else None)
            self.assertEqual(404, codigo, (metodo, ruta))
        codigo, cuerpo = _pedir(opener, base, "GET", "/api/estado")
        self.assertEqual(200, codigo)
        datos = json.loads(cuerpo.decode("utf-8"))
        self.assertNotIn("avisos", datos)
        for fila in datos["servidores"]:
            self.assertNotIn("avisos", fila)
            self.assertNotIn("avisos_modo", fila)

    def test_rutas_con_y_sin_sesion_y_estaticos(self):
        av = self._avisos_falsos()
        base, opener, anonimo = self._levantar(
            avisos=av, hosts_extra=["ftp.ejemplo.test"])

        # todo exige sesion
        for metodo, ruta in (
                ("GET", "/api/avisos"),
                ("PUT", "/api/avisos"),
                ("POST", "/api/avisos/reglas"),
                ("PUT", "/api/avisos/reglas/1"),
                ("DELETE", "/api/avisos/reglas/1"),
                ("POST", "/api/avisos/ensayo"),
                ("GET", "/api/notificaciones/state"),
                ("POST", "/api/notificaciones/inbox/test")):
            codigo, _ = _pedir(anonimo, base, metodo, ruta,
                               {} if metodo != "GET" else None)
            self.assertEqual(401, codigo, (metodo, ruta))

        # estaticos de notificaciones sin sesion; solo esos dos
        for ruta in ("/notificaciones/notificaciones.js",
                     "/notificaciones/notificaciones.css"):
            codigo, cuerpo = _pedir(anonimo, base, "GET", ruta)
            self.assertEqual(200, codigo, ruta)
            self.assertTrue(len(cuerpo) > 0)
        for ruta in ("/notificaciones/api.py",
                     "/notificaciones/store.py",
                     "/notificaciones/__init__.py",
                     "/notificaciones/otro.js"):
            codigo, _ = _pedir(anonimo, base, "GET", ruta)
            self.assertEqual(404, codigo, ruta)
        # sin escapes con .. hacia los ficheros permitidos
        puerto = int(base.rsplit(":", 1)[1])
        for ruta in ("/notificaciones/../notificaciones.js",
                     "/notificaciones/../notificaciones.css"):
            conn = http.client.HTTPConnection("127.0.0.1", puerto, timeout=10)
            try:
                conn.request("GET", ruta)
                resp = conn.getresponse()
                resp.read()
                self.assertEqual(404, resp.status, ruta)
            finally:
                conn.close()

        # GET /api/avisos -> estado
        codigo, cuerpo = _pedir(opener, base, "GET", "/api/avisos")
        self.assertEqual(200, codigo)
        estado = json.loads(cuerpo.decode("utf-8"))
        self.assertTrue(estado["disponible"])
        self.assertEqual(2, len(estado["reglas"]))

        # PUT url_panel
        codigo, cuerpo = _pedir(opener, base, "PUT", "/api/avisos",
                                {"url_panel": "http://panel.local:9104"})
        self.assertEqual(200, codigo)
        self.assertEqual("http://panel.local:9104",
                         json.loads(cuerpo.decode("utf-8"))["url_panel"])
        codigo, cuerpo = _pedir(opener, base, "PUT", "/api/avisos",
                                {"url_panel": "ftp://mal"})
        self.assertEqual(400, codigo)
        self.assertIn("error", json.loads(cuerpo.decode("utf-8")))

        # crear regla con id nuevo, invalidar y editar/borrar
        regla = {"nombre": "HTTP regla", "clase": "cambios",
                 "nivel": "normal", "todos": True}
        codigo, cuerpo = _pedir(opener, base, "POST",
                                "/api/avisos/reglas", regla)
        self.assertEqual(200, codigo)
        creada = json.loads(cuerpo.decode("utf-8"))["regla"]
        self.assertEqual(3, creada["id"])
        codigo, cuerpo = _pedir(opener, base, "POST",
                                "/api/avisos/reglas",
                                {"nombre": "mala", "todos": False})
        self.assertEqual(400, codigo)
        self.assertEqual("Elige al menos un servidor",
                         json.loads(cuerpo.decode("utf-8"))["error"])
        codigo, cuerpo = _pedir(opener, base, "PUT",
                                "/api/avisos/reglas/3",
                                {"nombre": "HTTP editada"})
        self.assertEqual(200, codigo)
        self.assertEqual("HTTP editada",
                         json.loads(cuerpo.decode("utf-8"))["regla"]["nombre"])
        codigo, _ = _pedir(opener, base, "PUT",
                           "/api/avisos/reglas/999", {"nombre": "x"})
        self.assertEqual(404, codigo)
        codigo, _ = _pedir(opener, base, "DELETE",
                           "/api/avisos/reglas/3")
        self.assertEqual(200, codigo)
        codigo, _ = _pedir(opener, base, "DELETE",
                           "/api/avisos/reglas/3")
        self.assertEqual(404, codigo)

        # ensayo
        codigo, cuerpo = _pedir(opener, base, "POST",
                                "/api/avisos/ensayo",
                                {"nombre": "e", "clase": "cambios"})
        self.assertEqual(200, codigo)
        self.assertEqual(30, json.loads(cuerpo.decode("utf-8"))["dias"])
        codigo, _ = _pedir(opener, base, "POST", "/api/avisos/ensayo",
                           {"nombre": ""})
        self.assertEqual(400, codigo)

        # API de notificaciones con sesion
        codigo, cuerpo = _pedir(opener, base, "GET",
                                "/api/notificaciones/state")
        self.assertEqual(200, codigo)
        self.assertEqual("ftpstalker",
                         json.loads(cuerpo.decode("utf-8"))["app_name"])
        codigo, cuerpo = _pedir(opener, base, "POST",
                                "/api/notificaciones/inbox/test", {})
        self.assertEqual(200, codigo)
        self.assertTrue(json.loads(cuerpo.decode("utf-8"))["ok"])

        # Origin no loopback se recuerda en un POST de regla si esta vacio
        self.assertEqual(200, _pedir(
            opener, base, "PUT", "/api/avisos", {"url_panel": ""})[0])
        codigo, _ = _pedir(
            opener, base, "POST", "/api/avisos/reglas", regla,
            cabeceras={"Origin": "http://ftp.ejemplo.test:9104"})
        self.assertEqual(200, codigo)
        codigo, cuerpo = _pedir(opener, base, "GET", "/api/avisos")
        self.assertEqual("http://ftp.ejemplo.test:9104",
                         json.loads(cuerpo.decode("utf-8"))["url_panel"])

        # estado: recuento por servidor y arriba disponible/activo
        sid = self.store.crear_servidor({
            "nombre": "NAS", "host": "ftp.ejemplo.test", "prog": {},
        })
        codigo, cuerpo = _pedir(opener, base, "GET", "/api/estado")
        self.assertEqual(200, codigo)
        datos = json.loads(cuerpo.decode("utf-8"))
        self.assertEqual({"disponible": True, "activo": False},
                         datos["avisos"])
        fila = [s for s in datos["servidores"] if s["id"] == sid][0]
        # fabrica (2) + la regla activa creada con Origin = 3
        self.assertEqual(3, fila["avisos"])

        # un fallo de avisos no puede dar 500 en /api/estado
        av_roto = self._avisos_falsos()
        av_roto.estado = lambda: (_ for _ in ()).throw(RuntimeError("x"))
        av_roto.activas_por_servidor = \
            lambda: (_ for _ in ()).throw(RuntimeError("x"))
        base2, _, _ = self._levantar(
            avisos=av_roto, hosts_extra=["ftp.ejemplo.test"],
            configurar=False)
        codigo, cuerpo = _pedir(opener, base2, "GET", "/api/estado")
        self.assertEqual(200, codigo)
        datos2 = json.loads(cuerpo.decode("utf-8"))
        self.assertNotIn("avisos", datos2)
        for fila in datos2["servidores"]:
            self.assertNotIn("avisos", fila)
            self.assertNotIn("avisos_modo", fila)

    def test_servidores_http_y_estado_modo(self):
        av = self._avisos_falsos()
        base, opener, anonimo = self._levantar(
            avisos=av, hosts_extra=["ftp.ejemplo.test"])
        sid = self.store.crear_servidor({
            "nombre": "NAS", "host": "ftp.ejemplo.test", "prog": {},
        })
        for metodo, ruta, datos in (
                ("PUT", "/api/avisos/servidores/%d" % sid,
                 {"modo": "propio"}),
                ("POST", "/api/avisos/servidores/%d/ensayo" % sid,
                 {"modo": "propio"})):
            codigo, _ = _pedir(anonimo, base, metodo, ruta, datos)
            self.assertEqual(401, codigo, (metodo, ruta))
        codigo, cuerpo = _pedir(opener, base, "GET", "/api/estado")
        self.assertEqual(200, codigo)
        fila = [s for s in json.loads(cuerpo.decode("utf-8"))["servidores"]
                if s["id"] == sid][0]
        self.assertEqual("general", fila["avisos_modo"])
        codigo, cuerpo = _pedir(
            opener, base, "PUT", "/api/avisos/servidores/%d" % sid,
            {"modo": "propio"},
            cabeceras={"Origin": "http://ftp.ejemplo.test:9104"})
        self.assertEqual(200, codigo)
        servidor = json.loads(cuerpo.decode("utf-8"))["servidor"]
        self.assertEqual("propio", servidor["modo"])
        self.assertEqual(sid, servidor["id"])
        codigo, cuerpo = _pedir(opener, base, "GET", "/api/avisos")
        self.assertEqual("http://ftp.ejemplo.test:9104",
                         json.loads(cuerpo.decode("utf-8"))["url_panel"])
        codigo, cuerpo = _pedir(opener, base, "GET", "/api/estado")
        self.assertEqual(200, codigo)
        fila = [s for s in json.loads(cuerpo.decode("utf-8"))["servidores"]
                if s["id"] == sid][0]
        self.assertEqual("propio", fila["avisos_modo"])
        codigo, cuerpo = _pedir(
            opener, base, "PUT", "/api/avisos/servidores/%d" % sid,
            {"modo": "raro"})
        self.assertEqual(400, codigo)
        self.assertIn("error", json.loads(cuerpo.decode("utf-8")))
        codigo, cuerpo = _pedir(
            opener, base, "PUT", "/api/avisos/servidores/%d" % sid,
            {"modo": "propio", "cambios": {"activa": False},
             "averia": {"activa": False}})
        self.assertEqual(400, codigo)
        self.assertEqual(
            "Enciende al menos un aviso o silencia el servidor.",
            json.loads(cuerpo.decode("utf-8"))["error"])
        codigo, _ = _pedir(
            opener, base, "PUT", "/api/avisos/servidores/999",
            {"modo": "propio"})
        self.assertEqual(404, codigo)
        codigo, cuerpo = _pedir(
            opener, base, "POST",
            "/api/avisos/servidores/%d/ensayo" % sid,
            {"modo": "silencio"})
        self.assertEqual(200, codigo)
        self.assertEqual(
            {"dias": 30, "avisos": 0, "ejemplo": None},
            json.loads(cuerpo.decode("utf-8")))
        codigo, _ = _pedir(
            opener, base, "POST",
            "/api/avisos/servidores/%d/ensayo" % sid,
            {"modo": "raro"})
        self.assertEqual(400, codigo)
        codigo, _ = _pedir(
            opener, base, "POST", "/api/avisos/servidores/999/ensayo",
            {"modo": "silencio"})
        self.assertEqual(404, codigo)
        self.assertEqual(200, _pedir(
            opener, base, "DELETE", "/api/servidores/%d" % sid)[0])
        guardado = json.loads(
            self.store.ajuste("avisos_servidores", "{}"))
        self.assertNotIn(str(sid), guardado)

    def test_borrar_servidor_llama_olvidar(self):
        av = self._avisos_falsos()
        base, opener, _ = self._levantar(avisos=av)
        sid = self.store.crear_servidor({
            "nombre": "NAS", "host": "h", "prog": {},
        })
        self.store.poner_ajuste("avisos_reglas", "[]")
        codigo, cuerpo = _pedir(
            opener, base, "POST", "/api/avisos/reglas",
            {"nombre": "solo NAS", "todos": False, "servidores": [sid]})
        self.assertEqual(200, codigo)
        self.assertEqual(200, _pedir(
            opener, base, "DELETE", "/api/servidores/%d" % sid)[0])
        codigo, cuerpo = _pedir(opener, base, "GET", "/api/avisos")
        reglas = json.loads(cuerpo.decode("utf-8"))["reglas"]
        self.assertFalse(reglas[0]["todos"])
        self.assertEqual([], reglas[0]["servidores"])

    def test_no_disponible_en_http_503(self):
        def boom(ruta, **kw):
            raise RuntimeError("base rota")
        av = Avisos(self.store, self.tmp, crear_notifier=boom)
        base, opener, _ = self._levantar(avisos=av)
        codigo, cuerpo = _pedir(opener, base, "GET", "/api/avisos")
        self.assertEqual(200, codigo)
        estado = json.loads(cuerpo.decode("utf-8"))
        self.assertFalse(estado["disponible"])
        self.assertIn("base rota", estado["motivo"])
        codigo, cuerpo = _pedir(opener, base, "GET",
                                "/api/notificaciones/state")
        self.assertEqual(503, codigo)
        self.assertEqual({"error": estado["motivo"]},
                         json.loads(cuerpo.decode("utf-8")))


if __name__ == "__main__":
    unittest.main()
