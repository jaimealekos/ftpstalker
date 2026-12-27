#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests de los parsers de listado (app/listado.py) y del walk (ftpcliente).

Muestras realistas de vsftpd/proftpd (LIST unix), IIS (LIST dos) y MLSD.
Sin red: son cadenas fijas. La hora de referencia se fija para que la
resolución de año en las fechas unix sea determinista. El walk se prueba con
un ClienteFtp al que se le sustituye el canal FTP por un árbol en memoria.
"""

import ftplib
import unittest
from datetime import datetime

from app.ftpcliente import ClienteFtp, ErrorRuta
from app.listado import Entrada, parsear_linea_list, parsear_mlsd

# 25-ago-2026 09:00 local: sirve de "ahora" para resolver años sin año.
AHORA = datetime(2026, 8, 25, 9, 0, 0)


class TestEntrada(unittest.TestCase):
    def test_entrada_es_namedtuple(self):
        e = Entrada("sub/f.txt", "f", 10, "2026-01-01 00:00")
        self.assertEqual(e.ruta, "sub/f.txt")
        self.assertEqual(e.tipo, "f")
        self.assertEqual(e.tam, 10)
        self.assertEqual(e.fecha, "2026-01-01 00:00")
        # es tupla de verdad
        self.assertEqual(tuple(e), ("sub/f.txt", "f", 10, "2026-01-01 00:00"))


class TestMlsd(unittest.TestCase):
    def test_archivo(self):
        r = parsear_mlsd("readme.txt", {
            "type": "file", "size": "1234", "modify": "20260820140233"})
        self.assertEqual(r, ("f", 1234, "2026-08-20 14:02:33"))

    def test_archivo_size_entero(self):
        r = parsear_mlsd("dato.bin", {"type": "file", "size": 500,
                                      "modify": "20260101000000"})
        self.assertEqual(r, ("f", 500, "2026-01-01 00:00:00"))

    def test_directorio_sin_size(self):
        r = parsear_mlsd("pub", {"type": "dir", "modify": "20240101000000"})
        self.assertEqual(r, ("d", None, "2024-01-01 00:00:00"))

    def test_modify_con_fraccion(self):
        r = parsear_mlsd("f.log", {
            "type": "file", "size": "9", "modify": "20260820140233.123"})
        self.assertEqual(r, ("f", 9, "2026-08-20 14:02:33"))

    def test_slink_os_unix(self):
        r = parsear_mlsd("latest", {
            "type": "OS.unix=slink:/data/2026", "modify": "20260820140233"})
        self.assertEqual(r[0], "l")

    def test_type_link(self):
        r = parsear_mlsd("enlace", {"type": "link"})
        self.assertEqual(r[0], "l")

    def test_facts_claves_mayusculas(self):
        # si nos pasan las claves en mayúsculas también debe funcionar
        r = parsear_mlsd("x", {"Type": "file", "Size": "3"})
        self.assertEqual(r, ("f", 3, None))

    def test_cdir_pdir_se_saltan(self):
        self.assertIsNone(parsear_mlsd("dir", {"type": "cdir"}))
        self.assertIsNone(parsear_mlsd("dir", {"type": "pdir"}))

    def test_punto_y_puntopunto(self):
        self.assertIsNone(parsear_mlsd(".", {"type": "dir"}))
        self.assertIsNone(parsear_mlsd("..", {"type": "dir"}))

    def test_sin_modify(self):
        r = parsear_mlsd("x.txt", {"type": "file", "size": "7"})
        self.assertEqual(r, ("f", 7, None))


class TestListUnix(unittest.TestCase):
    def _p(self, linea):
        return parsear_linea_list(linea, ahora=AHORA)

    def test_archivo_normal(self):
        # vsftpd: dueño/grupo numéricos
        r = self._p("-rw-r--r--    1 0        0             123 Aug 20 14:02 "
                    "readme.txt")
        self.assertEqual(r, ("readme.txt", "f", 123, "2026-08-20 14:02"))

    def test_directorio_nombre_con_espacios(self):
        r = self._p("drwxr-xr-x   2 ftp      ftp          4096 Jan 15 12:33 "
                    "nombre con espacios")
        self.assertEqual(r, ("nombre con espacios", "d", 4096,
                             "2026-01-15 12:33"))

    def test_symlink(self):
        r = self._p("lrwxrwxrwx   1 ftp      ftp             4 Aug 20 12:33 "
                    "latest -> data")
        self.assertEqual(r, ("latest", "l", 4, "2026-08-20 12:33"))

    def test_fecha_con_anio(self):
        r = self._p("-rw-r--r--   1 0        0          123456 Jan 15  2025 "
                    "archivo.zip")
        self.assertEqual(r, ("archivo.zip", "f", 123456, "2025-01-15"))

    def test_fecha_con_hora_cambio_de_anio(self):
        # Dic 31 con hora, estando en agosto: cae >1 día en el futuro -> año
        # anterior (2025).
        r = self._p("-rw-r--r--   1 ftp ftp        10 Dec 31 23:59 "
                    "nochevieja.log")
        self.assertEqual(r, ("nochevieja.log", "f", 10, "2025-12-31 23:59"))

    def test_permisos_con_marca_acl(self):
        r = self._p("drwxr-xr-x+  2 ftp ftp       4096 Feb 10 08:00 acl")
        self.assertEqual(r, ("acl", "d", 4096, "2026-02-10 08:00"))

    def test_entrada_punto_se_salta(self):
        self.assertIsNone(
            self._p("drwxr-xr-x   2 ftp ftp 4096 Aug 20 12:33 ."))
        self.assertIsNone(
            self._p("drwxr-xr-x   2 ftp ftp 4096 Aug 20 12:33 .."))


class TestListDos(unittest.TestCase):
    def _p(self, linea):
        return parsear_linea_list(linea, ahora=AHORA)

    def test_directorio(self):
        r = self._p("08-25-26  09:00AM       <DIR>          nueva carpeta")
        self.assertEqual(r, ("nueva carpeta", "d", None, "2026-08-25 09:00"))

    def test_archivo_pm(self):
        r = self._p("08-25-26  09:01PM               1024 archivo.txt")
        self.assertEqual(r, ("archivo.txt", "f", 1024, "2026-08-25 21:01"))

    def test_medianoche_12am(self):
        r = self._p("01-02-26  12:00AM                  5 medianoche.txt")
        self.assertEqual(r, ("medianoche.txt", "f", 5, "2026-01-02 00:00"))

    def test_mediodia_12pm(self):
        r = self._p("01-02-26  12:30PM                 10 mediodia.txt")
        self.assertEqual(r, ("mediodia.txt", "f", 10, "2026-01-02 12:30"))

    def test_size_con_separador_de_miles(self):
        r = self._p("08-25-26  09:01AM              1,024 grande.bin")
        self.assertEqual(r, ("grande.bin", "f", 1024, "2026-08-25 09:01"))

    def test_directorio_marca_en_minusculas(self):
        # hay servidores que emiten "<dir>"; si la línea no casara, el
        # directorio (y todo su subárbol) desaparecería del escaneo
        r = self._p("08-25-26  09:00am       <dir>          minusculas")
        self.assertEqual(r, ("minusculas", "d", None, "2026-08-25 09:00"))

    def test_directorio_marca_capitalizada(self):
        r = self._p("08-25-26  09:00PM       <Dir>          mixta")
        self.assertEqual(r, ("mixta", "d", None, "2026-08-25 21:00"))


class TestBasura(unittest.TestCase):
    def _p(self, linea):
        return parsear_linea_list(linea, ahora=AHORA)

    def test_total(self):
        self.assertIsNone(self._p("total 8"))

    def test_vacia(self):
        self.assertIsNone(self._p(""))
        self.assertIsNone(self._p("    "))

    def test_texto_cualquiera(self):
        self.assertIsNone(self._p("esto no es un listado valido"))
        self.assertIsNone(self._p("garbage"))

    def test_none(self):
        self.assertIsNone(self._p(None))


class _ClienteFalso(ClienteFtp):
    """ClienteFtp con el canal FTP cambiado por un árbol en memoria.

    Se sustituyen las dos únicas puertas al servidor (`_entrar` y
    `_listar_cwd`), así que el walk de verdad —pila, ciclos, topes, carpetas
    ilistables— se ejecuta tal cual, sin red.
    """

    def __init__(self, arbol, sin_cwd=(), sin_listado=()):
        ClienteFtp.__init__(self, host="ejemplo", cifrado="ninguno")
        self.ftp = object()             # basta con que no sea None
        self.arbol = arbol              # ruta absoluta -> [(nombre, tipo, tam, fecha)]
        self.sin_cwd = set(sin_cwd)     # 550 al entrar
        self.sin_listado = set(sin_listado)   # entra, pero 550 al listar
        self._aqui = "/"

    def _entrar(self, ruta_abs):
        if ruta_abs in self.sin_cwd or ruta_abs not in self.arbol:
            raise ftplib.error_perm("550 Failed to change directory")
        self._aqui = ruta_abs
        return ruta_abs

    def _listar_cwd(self, metodo, tope=None):
        if self._aqui in self.sin_listado:
            raise ftplib.error_perm("550 Permission denied")
        return list(self.arbol[self._aqui])


ARBOL = {
    "/": [("sub", "d", None, None),
          ("raro", "d", None, None),
          ("enlace", "l", 4, None),
          ("leeme.txt", "f", 12, "2026-08-20 14:02")],
    "/sub": [("a.txt", "f", 1, None)],
    "/raro": [("b.txt", "f", 2, None)],
}


class TestWalk(unittest.TestCase):
    def test_devuelve_tres_valores(self):
        cli = _ClienteFalso(ARBOL)
        entradas, metodo, ilistables = cli.listar_arbol("/")
        self.assertEqual(metodo, "list")
        self.assertEqual(ilistables, [])
        self.assertEqual([e.ruta for e in entradas],
                         ["enlace", "leeme.txt", "raro", "raro/b.txt",
                          "sub", "sub/a.txt"])

    def test_carpeta_sin_cwd_va_a_ilistables(self):
        # un 550 pasajero en /raro no puede hacer que el store dé por
        # borrado todo lo que colgaba de ahí
        cli = _ClienteFalso(ARBOL, sin_cwd=["/raro"])
        entradas, _, ilistables = cli.listar_arbol("/")
        self.assertEqual(ilistables, ["raro"])
        self.assertNotIn("raro/b.txt", [e.ruta for e in entradas])
        self.assertIn("raro", [e.ruta for e in entradas])

    def test_carpeta_sin_listado_va_a_ilistables(self):
        cli = _ClienteFalso(ARBOL, sin_listado=["/raro"])
        _, _, ilistables = cli.listar_arbol("/")
        self.assertEqual(ilistables, ["raro"])

    def test_enlace_fallido_no_cuenta_como_ilistable(self):
        # el enlace apunta a un archivo (o está roto): que su CWD falle es lo
        # normal, no una carpeta perdida
        cli = _ClienteFalso(ARBOL)
        _, _, ilistables = cli.listar_arbol("/")
        self.assertEqual(ilistables, [])

    def test_ilistables_relativo_a_la_raiz_vigilada(self):
        arbol = {
            "/pub": [("mirror", "d", None, None)],
            "/pub/mirror": [("x", "d", None, None)],
            "/pub/mirror/x": [],
        }
        cli = _ClienteFalso(arbol, sin_cwd=["/pub/mirror/x"])
        _, _, ilistables = cli.listar_arbol("/pub")
        self.assertEqual(ilistables, ["mirror/x"])

    def test_tope_entradas_marca_truncado(self):
        cli = _ClienteFalso(ARBOL)
        entradas, _, ilistables = cli.listar_arbol("/", tope_entradas=2)
        self.assertEqual(len(entradas), 2)
        self.assertIn("*TRUNCADO*", ilistables)

    def test_raiz_ilistable_es_error(self):
        cli = _ClienteFalso(ARBOL, sin_listado=["/"])
        self.assertRaises(ErrorRuta, cli.listar_arbol, "/")

    def test_raiz_inexistente_es_error(self):
        cli = _ClienteFalso(ARBOL)
        self.assertRaises(ErrorRuta, cli.listar_arbol, "/no-existe")

    def test_tope_profundidad(self):
        arbol = {
            "/": [("a", "d", None, None)],
            "/a": [("b", "d", None, None)],
            "/a/b": [("c.txt", "f", 1, None)],
        }
        cli = _ClienteFalso(arbol)
        entradas, _, ilistables = cli.listar_arbol("/", tope_prof=1)
        self.assertEqual([e.ruta for e in entradas], ["a", "a/b"])
        self.assertEqual(ilistables, [])   # no listada por tope, no por fallo


class _ClienteConTropiezo(_ClienteFalso):
    """Falla una vez al listar /sub y se reconecta con capacidades nuevas.

    `fallo` es la excepción que suelta la primera vez; `al_reconectar` retoca
    las capacidades como haría un servidor que contesta distinto en la sesión
    nueva.
    """

    def __init__(self, arbol, fallo, al_reconectar):
        _ClienteFalso.__init__(self, arbol)
        self.fallo = fallo
        self.al_reconectar = al_reconectar
        self.veces = 0

    def _listar_cwd(self, metodo, tope=None):
        if self.fallo is not None and self._aqui == "/sub":
            fallo, self.fallo = self.fallo, None
            raise fallo
        return _ClienteFalso._listar_cwd(self, metodo)

    def _reconectar(self):
        self.veces += 1
        self.al_reconectar(self)


class TestReconexion(unittest.TestCase):
    def test_nombre_no_utf8_echa_el_cerrojo_y_rehace(self):
        # un solo nombre latin-1 con el canal en utf-8 estricto reventaba el
        # escaneo (y todos los siguientes, porque el fichero sigue ahí)
        def volver_en_latin1(cli):
            cli.utf8 = not cli._sin_utf8

        cli = _ClienteConTropiezo(
            ARBOL,
            UnicodeDecodeError("utf-8", b"\xf1", 0, 1, "invalid start byte"),
            volver_en_latin1)
        cli.utf8 = True
        entradas, metodo, ilistables = cli.listar_arbol("/")

        self.assertTrue(cli._sin_utf8)
        self.assertFalse(cli.utf8)
        self.assertEqual(cli.veces, 1)
        # el walk se rehízo entero: ni duplicados ni mitades en mojibake
        self.assertEqual([e.ruta for e in entradas],
                         ["enlace", "leeme.txt", "raro", "raro/b.txt",
                          "sub", "sub/a.txt"])
        self.assertEqual(metodo, "list")
        self.assertEqual(ilistables, [])

    def test_cambio_de_metodo_reinicia_el_walk(self):
        # si al reconectar el servidor ya ofrece MLSD, seguir donde se quedó
        # dejaría medio snapshot con fechas LIST y medio con fechas MLSD
        def ahora_con_mlsd(cli):
            cli.mlsd_ok = True

        cli = _ClienteConTropiezo(
            ARBOL, ftplib.error_temp("421 Timeout"), ahora_con_mlsd)
        entradas, metodo, _ = cli.listar_arbol("/")

        self.assertEqual(metodo, "mlsd")
        self.assertEqual(cli.veces, 1)
        self.assertEqual([e.ruta for e in entradas],
                         ["enlace", "leeme.txt", "raro", "raro/b.txt",
                          "sub", "sub/a.txt"])

    def test_caida_sin_cambios_continua_donde_estaba(self):
        cli = _ClienteConTropiezo(
            ARBOL, ftplib.error_temp("421 Timeout"), lambda cli: None)
        entradas, metodo, _ = cli.listar_arbol("/")
        self.assertEqual(cli.veces, 1)
        self.assertEqual(metodo, "list")
        self.assertEqual([e.ruta for e in entradas],
                         ["enlace", "leeme.txt", "raro", "raro/b.txt",
                          "sub", "sub/a.txt"])

    def test_mas_de_tres_caidas_propaga(self):
        cli = _ClienteFalso(ARBOL)

        def siempre_falla(metodo, tope=None):
            raise ftplib.error_temp("421 Timeout")

        cli._listar_cwd = siempre_falla
        cli._reconectar = lambda: None
        self.assertRaises(ftplib.error_temp, cli.listar_arbol, "/")


class TestRutas(unittest.TestCase):
    def setUp(self):
        self.cli = ClienteFtp(host="ejemplo")

    def test_norm_raiz(self):
        self.assertEqual(self.cli._norm_raiz(""), "/")
        self.assertEqual(self.cli._norm_raiz("pub"), "/pub")
        self.assertEqual(self.cli._norm_raiz("/pub/"), "/pub")
        self.assertEqual(self.cli._norm_raiz("/"), "/")

    def test_rel_de(self):
        self.assertEqual(self.cli._rel_de("/", "/pub/x"), "pub/x")
        self.assertEqual(self.cli._rel_de("/pub", "/pub/x"), "x")
        self.assertEqual(self.cli._rel_de("/pub", "/pub"), "")

    def test_rel(self):
        self.assertEqual(self.cli._rel("/pub", "/pub/sub", "f.txt"),
                         "sub/f.txt")


if __name__ == "__main__":
    unittest.main()
