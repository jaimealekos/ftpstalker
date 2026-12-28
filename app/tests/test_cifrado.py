#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pruebas de app.cifrado y de su uso en app.store."""

import base64
import os
import shutil
import sqlite3
import stat
import sys
import tempfile
import unittest
from unittest import mock

from app import avisos, cifrado  # noqa: E402
from app.cifrado import (Cifrador, ErrorCifrado, MENSAJE_SIN_LLAVE, PREFIJO,
                         abrir, esta_cifrado, ruta_llave)
from app.escaner import escanear
from app.store import Store

LLAVE = bytes(range(32))
LLAVE_2 = bytes(range(32, 64))
CTX = "servidores.clave:1"
PROG = {}


def _base64(crudo):
    return base64.b64encode(crudo).decode("ascii")


class TestCifrador(unittest.TestCase):

    def test_vector_conocido_aes_256_gcm(self):
        # Caso 14 de NIST/McGrew & Viega: llave y nonce a cero, 16 bytes a
        # cero, sin AAD. Comprueba que se descifra el resultado esperado.
        nonce = b"\x00" * 12
        cifrado = bytes.fromhex("cea7403d4d606b6e074ec5d3baf39d18")
        etiqueta = bytes.fromhex("d0d1c8a799996bf0265b98b5d48ab919")
        valor = PREFIJO + _base64(nonce + cifrado + etiqueta)
        c = Cifrador(b"\x00" * 32)
        self.assertEqual(c.descifrar(valor, ""), "\x00" * 16)

    def test_ida_y_vuelta_unicode(self):
        c = Cifrador(LLAVE)
        texto = "contraseña con ñ, tildes, €, 😀🔐 y \x00 nulo"
        a = c.cifrar(texto, CTX)
        b = c.cifrar(texto, CTX)
        self.assertTrue(a.startswith(PREFIJO))
        self.assertTrue(esta_cifrado(a))
        self.assertNotEqual(a, b)  # nonce nuevo en cada cifrado
        self.assertEqual(c.descifrar(a, CTX), texto)
        self.assertEqual(c.descifrar(b, CTX), texto)
        vacio = c.cifrar("", CTX)
        self.assertEqual(c.descifrar(vacio, CTX), "")

    def test_manipulacion_de_cada_parte(self):
        c = Cifrador(LLAVE)
        valor = c.cifrar("texto de prueba", CTX)
        crudo = base64.b64decode(valor[len(PREFIJO):])
        nonce, cifrado, etiqueta = crudo[:12], crudo[12:-16], crudo[-16:]
        self.assertTrue(cifrado)
        manipulados = [
            bytes([nonce[0] ^ 1]) + nonce[1:] + cifrado + etiqueta,
            nonce + bytes([cifrado[0] ^ 1]) + cifrado[1:] + etiqueta,
            nonce + cifrado + bytes([etiqueta[0] ^ 1]) + etiqueta[1:],
        ]
        for crudo_malo in manipulados:
            malo = PREFIJO + _base64(crudo_malo)
            with self.assertRaises(ErrorCifrado):
                c.descifrar(malo, CTX)

    def test_formato_invalido(self):
        c = Cifrador(LLAVE)
        malos = [
            "sin-prefijo",
            PREFIJO,
            PREFIJO + "no es base64",
            PREFIJO + _base64(b"corto"),
            PREFIJO + "A" * 5,
            None,
            123,
        ]
        for valor in malos:
            with self.assertRaises(ErrorCifrado):
                c.descifrar(valor, CTX)

    def test_contexto_distinto_no_autentica(self):
        c = Cifrador(LLAVE)
        valor = c.cifrar("secreto", "servidores.clave:1")
        with self.assertRaises(ErrorCifrado):
            c.descifrar(valor, "servidores.clave:2")

    def test_llave_distinta_no_autentica(self):
        valor = Cifrador(LLAVE).cifrar("secreto", CTX)
        with self.assertRaises(ErrorCifrado):
            Cifrador(LLAVE_2).descifrar(valor, CTX)

    def test_llave_invalida(self):
        for mala in (b"", b"x" * 31, b"x" * 33, "x" * 32, bytearray(32),
                     None, 32):
            with self.assertRaises(ErrorCifrado):
                Cifrador(mala)

    def test_repr_no_muestra_la_llave(self):
        llave = b"\xab" * 32
        texto = repr(Cifrador(llave))
        self.assertNotIn("ab" * 32, texto)
        self.assertNotIn(llave.hex(), texto)

    def test_esta_cifrado(self):
        self.assertTrue(esta_cifrado(PREFIJO + "x"))
        self.assertFalse(esta_cifrado("texto"))
        self.assertFalse(esta_cifrado(PREFIJO[:-1]))
        self.assertFalse(esta_cifrado(None))


class TestRutaYAbridor(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ftpstalker_cifrado_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_orden_de_ruta_llave(self):
        xdg = os.path.join(self.tmp, "xdg")
        own = os.path.join(xdg, "ftpstalker", "llave")
        self.assertEqual(ruta_llave({"XDG_CONFIG_HOME": xdg}), (own, True))

        casa = os.path.join(self.tmp, "casa")
        self.assertEqual(
            ruta_llave({"HOME": casa}),
            (os.path.join(casa, ".config", "ftpstalker", "llave"), True))

        ruta_env = os.path.join(self.tmp, "llave-env")
        self.assertEqual(
            ruta_llave({"FTPSTALKER_LLAVE": ruta_env,
                        "CREDENTIALS_DIRECTORY": self.tmp,
                        "XDG_CONFIG_HOME": xdg}),
            (ruta_env, False))

        cred = os.path.join(self.tmp, "credenciales")
        os.makedirs(cred)
        credencial = os.path.join(cred, "ftpstalker-llave")
        with open(credencial, "wb") as f:
            f.write(b"0" * 64 + b"\n")
        self.assertEqual(
            ruta_llave({"CREDENTIALS_DIRECTORY": cred,
                        "XDG_CONFIG_HOME": xdg}),
            (credencial, False))
        # si la credencial no existe, se sigue bajando al fichero propio
        otro = os.path.join(self.tmp, "vacia")
        os.makedirs(otro)
        self.assertEqual(
            ruta_llave({"CREDENTIALS_DIRECTORY": otro,
                        "XDG_CONFIG_HOME": xdg}),
            (own, True))

    def test_creacion_de_la_llave_y_permisos(self):
        xdg = os.path.join(self.tmp, "xdg")
        entorno = {"XDG_CONFIG_HOME": xdg}
        c1 = abrir(entorno)
        carpeta = os.path.join(xdg, "ftpstalker")
        ruta = os.path.join(carpeta, "llave")
        self.assertTrue(os.path.isfile(ruta))
        with open(ruta, "rb") as f:
            datos = f.read()
        self.assertEqual(len(datos), 65)
        self.assertTrue(datos.endswith(b"\n"))
        self.assertEqual(len(datos[:-1]), 64)
        self.assertTrue(all(c in b"0123456789abcdef" for c in datos[:-1]))
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat(carpeta).st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(os.stat(ruta).st_mode), 0o600)
        # se reutiliza la misma llave, no se reescribe
        c2 = abrir(entorno)
        with open(ruta, "rb") as f:
            self.assertEqual(f.read(), datos)
        valor = c1.cifrar("hola", CTX)
        self.assertEqual(c2.descifrar(valor, CTX), "hola")

    @unittest.skipUnless(os.name == "posix", "permisos POSIX")
    def test_permisos_de_llave_propia_se_corrige(self):
        xdg = os.path.join(self.tmp, "xdg")
        entorno = {"XDG_CONFIG_HOME": xdg}
        abrir(entorno)
        ruta = os.path.join(xdg, "ftpstalker", "llave")
        os.chmod(ruta, 0o644)
        abrir(entorno)
        self.assertEqual(stat.S_IMODE(os.stat(ruta).st_mode), 0o600)

    def test_llave_invalida_propia_no_se_pisa(self):
        xdg = os.path.join(self.tmp, "xdg")
        carpeta = os.path.join(xdg, "ftpstalker")
        os.makedirs(carpeta)
        ruta = os.path.join(carpeta, "llave")
        original = b"esto no es una llave valida\n"
        with open(ruta, "wb") as f:
            f.write(original)
        with self.assertRaises(ErrorCifrado):
            abrir({"XDG_CONFIG_HOME": xdg})
        with open(ruta, "rb") as f:
            self.assertEqual(f.read(), original)

    def test_llave_de_entorno_invalida_y_ausente(self):
        ruta = os.path.join(self.tmp, "mala")
        with open(ruta, "wb") as f:
            f.write(b"1234\n")
        with self.assertRaises(ErrorCifrado):
            abrir({"FTPSTALKER_LLAVE": ruta})
        with open(ruta, "rb") as f:
            self.assertEqual(f.read(), b"1234\n")

        falta = os.path.join(self.tmp, "no-existe")
        with self.assertRaises(ErrorCifrado):
            abrir({"FTPSTALKER_LLAVE": falta})
        self.assertFalse(os.path.exists(falta))


class _ConexionSinEspera(object):
    """Conexion SQLite que ignora busy_timeout: la prueba no espera 60 s."""

    def __init__(self, con):
        object.__setattr__(self, "_con", con)

    def execute(self, sql, *args):
        if "busy_timeout" in sql:
            sql = "PRAGMA busy_timeout=50"
        return self._con.execute(sql, *args)

    def __getattr__(self, nombre):
        return getattr(self._con, nombre)

    def __setattr__(self, nombre, valor):
        setattr(self._con, nombre, valor)

    def __enter__(self):
        return self._con.__enter__()

    def __exit__(self, *args):
        return self._con.__exit__(*args)


class TestSinOpenSSL(unittest.TestCase):

    def test_sin_libcrypto_hay_un_error_propio(self):
        with mock.patch.object(cifrado, "_LIB", None), \
                mock.patch.object(cifrado, "_candidatas",
                                  lambda: ["/no/existe.so"]):
            with self.assertRaises(cifrado.SinOpenSSL):
                Cifrador(LLAVE)

    def test_avisos_apagados_no_tocan_el_disco(self):
        carpeta = tempfile.mkdtemp(prefix="ftpstalker_apagado_")
        self.addCleanup(shutil.rmtree, carpeta, True)
        a = avisos.Avisos(None, carpeta, apagado="sin OpenSSL")
        self.assertFalse(a.disponible)
        self.assertEqual(a.motivo, "sin OpenSSL")
        self.assertEqual(os.listdir(carpeta), [])


@unittest.skipIf(sys.version_info < (3, 12), "los avisos piden Python 3.12")
class TestAvisosCifrados(unittest.TestCase):
    """Con la libreria de verdad: su copia tiene que admitir el cifrador."""

    SECRETO = "clave-smtp-en-claro-0123456789"

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ftpstalker_avisos_cifrados_")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def _avisos(self, llave):
        s = Store(self.dir, Cifrador(llave))
        self.addCleanup(s.cerrar)
        return avisos.Avisos(s, self.dir, cifrador=Cifrador(llave))

    def test_ni_un_byte_en_claro_y_motivo_con_otra_llave(self):
        a = self._avisos(LLAVE)
        self.assertTrue(a.disponible, a.motivo)
        almacen = a._notifier._store
        almacen.set_config("channel:email", {"password": self.SECRETO})
        self.assertEqual(almacen.get_config("channel:email"),
                         {"password": self.SECRETO})
        almacen.close()
        for nombre in os.listdir(self.dir):
            with open(os.path.join(self.dir, nombre), "rb") as f:
                self.assertNotIn(self.SECRETO.encode("utf-8"), f.read())
        otra = self._avisos(LLAVE_2)
        self.assertFalse(otra.disponible)
        self.assertIn("falta la llave", otra.motivo)


class TestStoreCifrado(unittest.TestCase):

    SECRETO1 = "S3cr3t0-pl4n0-migracion-alfa-0123456789"
    SECRETO2 = "S3cr3t0-pl4n0-migracion-beta-9876543210"
    SECRETO_U = "contraseña-ñ-€-única-para-migrar"

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ftpstalker_store_cifrado_")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def _bytes_ficheros(self):
        resultado = []
        for sufijo in ("", "-wal"):
            ruta = os.path.join(self.dir, "ftpstalker.db") + sufijo
            if os.path.exists(ruta):
                with open(ruta, "rb") as f:
                    resultado.append(f.read())
        return resultado

    def _sin_aguja(self, aguja):
        buscada = aguja.encode("utf-8")
        for datos in self._bytes_ficheros():
            self.assertNotIn(buscada, datos)

    def _legacy(self, claves):
        """Crea una BD de la version vieja con claves en claro (bypass)."""
        s = Store(self.dir)
        ids = []
        for nombre, host, clave in claves:
            sid = s.crear_servidor({
                "nombre": nombre, "host": host, "prog": PROG, "clave": ""})
            if clave:
                with s._con:
                    s._con.execute(
                        "UPDATE servidores SET clave=? WHERE id=?",
                        (clave, sid))
            ids.append(sid)
        s.cerrar()
        return ids

    def test_guardar_y_leer_cifradas(self):
        c = Cifrador(LLAVE)
        s = Store(self.dir, c)
        self.addCleanup(s.cerrar)
        sid = s.crear_servidor({
            "nombre": "nas", "host": "ftp.ejemplo.test", "prog": PROG,
            "clave": "secreta con ñ"})
        fila = s._con.execute(
            "SELECT clave FROM servidores WHERE id=?", (sid,)).fetchone()
        self.assertTrue(esta_cifrado(fila["clave"]))
        self.assertNotIn("secreta", fila["clave"])
        self.assertEqual(c.descifrar(fila["clave"],
                                     "servidores.clave:%d" % sid),
                         "secreta con ñ")
        self.assertEqual(s.servidor_con_clave(sid)["clave"], "secreta con ñ")
        self.assertNotIn("clave", s.servidor(sid))

        s.editar_servidor(sid, {"clave": "otra"})
        self.assertEqual(s.servidor_con_clave(sid)["clave"], "otra")
        s.editar_servidor(sid, {"clave": "", "nombre": "renombrado"})
        self.assertEqual(s.servidor_con_clave(sid)["clave"], "otra")

        sid_vacio = s.crear_servidor({
            "nombre": "vacio", "host": "h", "prog": PROG, "clave": ""})
        fila = s._con.execute(
            "SELECT clave FROM servidores WHERE id=?", (sid_vacio,)
        ).fetchone()
        self.assertEqual(fila["clave"], "")
        self.assertEqual(s.servidor_con_clave(sid_vacio)["clave"], "")

    def test_clave_que_empieza_por_el_prefijo_se_cifra_igual(self):
        c = Cifrador(LLAVE)
        s = Store(self.dir, c)
        self.addCleanup(s.cerrar)
        clave = PREFIJO + "esto-es-una-clave-de-verdad"
        sid = s.crear_servidor({
            "nombre": "nas", "host": "h", "prog": PROG, "clave": clave})
        fila = s._con.execute(
            "SELECT clave FROM servidores WHERE id=?", (sid,)).fetchone()
        self.assertNotEqual(fila["clave"], clave)
        self.assertTrue(esta_cifrado(fila["clave"]))
        self.assertEqual(
            c.descifrar(fila["clave"], "servidores.clave:%d" % sid), clave)
        self.assertEqual(s.servidor_con_clave(sid)["clave"], clave)

        s.editar_servidor(sid, {"clave": clave + "-2"})
        fila = s._con.execute(
            "SELECT clave FROM servidores WHERE id=?", (sid,)).fetchone()
        self.assertNotEqual(fila["clave"], clave + "-2")
        self.assertEqual(s.servidor_con_clave(sid)["clave"], clave + "-2")

    def test_clave_movida_a_otra_fila_no_descifra(self):
        s = Store(self.dir, Cifrador(LLAVE))
        self.addCleanup(s.cerrar)
        sid1 = s.crear_servidor({
            "nombre": "uno", "host": "h1", "prog": PROG, "clave": "uno"})
        sid2 = s.crear_servidor({
            "nombre": "dos", "host": "h2", "prog": PROG, "clave": "dos"})
        raw1 = s._con.execute(
            "SELECT clave FROM servidores WHERE id=?", (sid1,)
        ).fetchone()["clave"]
        with s._con:
            s._con.execute(
                "UPDATE servidores SET clave=? WHERE id=?", (raw1, sid2))
        with self.assertRaises(ErrorCifrado):
            s.servidor_con_clave(sid2)
        self.assertEqual(s.servidor_con_clave(sid1)["clave"], "uno")

    def test_sin_cifrador_no_guarda_ni_descifra(self):
        s = Store(self.dir)
        self.addCleanup(s.cerrar)
        sid = s.crear_servidor({
            "nombre": "vacio", "host": "h", "prog": PROG, "clave": ""})
        self.assertEqual(s.servidor_con_clave(sid)["clave"], "")
        with self.assertRaises(ErrorCifrado):
            s.crear_servidor({
                "nombre": "otro", "host": "h", "prog": PROG,
                "clave": "no-debe-guardarse"})
        self.assertEqual(len(s.listar_servidores()), 1)
        with self.assertRaises(ErrorCifrado):
            s.editar_servidor(sid, {"clave": "tampoco"})
        self.assertEqual(s.servidor_con_clave(sid)["clave"], "")
        s.cerrar()
        self._sin_aguja("no-debe-guardarse")
        self._sin_aguja("tampoco")

        s2 = Store(self.dir, Cifrador(LLAVE))
        sid2 = s2.crear_servidor({
            "nombre": "con-clave", "host": "h", "prog": PROG,
            "clave": self.SECRETO1})
        s2.cerrar()

        s3 = Store(self.dir)
        try:
            self.assertEqual(len(s3.listar_servidores()), 2)
            with self.assertRaises(ErrorCifrado) as ctx:
                s3.servidor_con_clave(sid2)
            self.assertEqual(str(ctx.exception), MENSAJE_SIN_LLAVE)
        finally:
            s3.cerrar()
        self._sin_aguja(self.SECRETO1)

        s4 = Store(self.dir, Cifrador(LLAVE_2))
        self.addCleanup(s4.cerrar)
        with self.assertRaises(ErrorCifrado) as ctx:
            s4.servidor_con_clave(sid2)
        self.assertEqual(str(ctx.exception), MENSAJE_SIN_LLAVE)

    def test_migracion_y_limpieza_completa(self):
        sid1, sid2, sid3, sid4 = self._legacy([
            ("uno", "h1", self.SECRETO1),
            ("dos", "h2", self.SECRETO2),
            ("tres", "h3", ""),
            ("cuatro", "h4", self.SECRETO_U),
        ])
        # el texto en claro estaba de verdad en el fichero antes de migrar
        datos = b"".join(self._bytes_ficheros())
        self.assertIn(self.SECRETO1.encode("utf-8"), datos)

        c = Cifrador(LLAVE)
        s2 = Store(self.dir, c)
        try:
            self.assertEqual(s2.servidor_con_clave(sid1)["clave"],
                             self.SECRETO1)
            self.assertEqual(s2.servidor_con_clave(sid2)["clave"],
                             self.SECRETO2)
            self.assertEqual(s2.servidor_con_clave(sid3)["clave"], "")
            self.assertEqual(s2.servidor_con_clave(sid4)["clave"],
                             self.SECRETO_U)
            filas = s2._con.execute(
                "SELECT id, clave FROM servidores").fetchall()
            for fila in filas:
                if fila["clave"]:
                    self.assertTrue(esta_cifrado(fila["clave"]))
            self.assertEqual(s2.ajuste("limpieza_claves", None), "hecha")
            self.assertEqual(
                int(s2._con.execute("PRAGMA secure_delete").fetchone()[0]), 1)
            self._sin_aguja(self.SECRETO1)
            self._sin_aguja(self.SECRETO2)
            self._sin_aguja(self.SECRETO_U)
        finally:
            s2.cerrar()
        self._sin_aguja(self.SECRETO1)
        self._sin_aguja(self.SECRETO2)
        self._sin_aguja(self.SECRETO_U)

        # una segunda apertura no vuelve a cifrar lo ya cifrado
        s3 = Store(self.dir, Cifrador(LLAVE))
        raw = s3._con.execute(
            "SELECT clave FROM servidores WHERE id=?", (sid1,)
        ).fetchone()["clave"]
        self.assertEqual(s3.servidor_con_clave(sid1)["clave"],
                         self.SECRETO1)
        s3.cerrar()
        s4 = Store(self.dir, Cifrador(LLAVE))
        raw2 = s4._con.execute(
            "SELECT clave FROM servidores WHERE id=?", (sid1,)
        ).fetchone()["clave"]
        self.assertEqual(raw, raw2)
        s4.cerrar()

    def _rastro_en_paginas_libres(self):
        """Deja SECRETO1 solo en paginas libres, como una 1.1.0 real."""
        self._legacy([("queda", "h0", "")])
        con = sqlite3.connect(os.path.join(self.dir, "ftpstalker.db"))
        con.execute("PRAGMA secure_delete=OFF")
        with con:
            con.execute("DELETE FROM ajustes WHERE clave='limpieza_claves'")
            for i in range(200):
                con.execute(
                    "INSERT INTO servidores (id, nombre, host, clave, creado, prog)"
                    " VALUES (?,?,?,?,0,'{}')",
                    (1000 + i, "x" * 300, "h", self.SECRETO1))
        with con:
            con.execute("DELETE FROM servidores WHERE id >= 1000")
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        con.close()
        self.assertIn(self.SECRETO1.encode("utf-8"),
                      b"".join(self._bytes_ficheros()))

    def test_limpia_claves_de_servidores_ya_borrados(self):
        self._rastro_en_paginas_libres()
        s = Store(self.dir, Cifrador(LLAVE))
        self.addCleanup(s.cerrar)
        self._sin_aguja(self.SECRETO1)
        self.assertEqual(s.ajuste("limpieza_claves", None), "hecha")

    def test_limpieza_imposible_no_impide_arrancar(self):
        self._rastro_en_paginas_libres()
        # un lector con una foto abierta impide vaciar el WAL
        lector = sqlite3.connect(os.path.join(self.dir, "ftpstalker.db"))
        lector.execute("BEGIN")
        lector.execute("SELECT COUNT(*) FROM servidores").fetchone()
        real = sqlite3.connect

        def sin_espera(*args, **kw):
            con = real(*args, **kw)
            return _ConexionSinEspera(con)

        with mock.patch("app.store.sqlite3.connect", sin_espera):
            s = Store(self.dir, Cifrador(LLAVE))
        self.assertNotEqual(s.ajuste("limpieza_claves", None), "hecha")
        s.cerrar()
        lector.close()
        s2 = Store(self.dir, Cifrador(LLAVE))
        self.addCleanup(s2.cerrar)
        self.assertEqual(s2.ajuste("limpieza_claves", None), "hecha")
        self._sin_aguja(self.SECRETO1)

    def test_escaner_sin_llave_cierra_en_error_con_mensaje(self):
        s = Store(self.dir, Cifrador(LLAVE))
        sid = s.crear_servidor({
            "nombre": "uno", "host": "h1", "prog": PROG,
            "clave": self.SECRETO1})
        s.cerrar()
        s2 = Store(self.dir)
        try:
            fila = escanear(s2, sid, "manual")
            self.assertEqual(fila["estado"], "error")
            self.assertEqual(fila["error"], MENSAJE_SIN_LLAVE)
            self.assertEqual(s2.ultimo_escaneo(sid)["error"],
                             MENSAJE_SIN_LLAVE)
        finally:
            s2.cerrar()

    def test_corte_entre_migracion_y_limpieza(self):
        sid, = self._legacy([("uno", "h1", self.SECRETO1)])

        with mock.patch.object(Store, "_limpiar_claves",
                               side_effect=RuntimeError("corte")):
            with self.assertRaises(RuntimeError):
                Store(self.dir, Cifrador(LLAVE))

        # Quedo la marca pendiente y la fila ya cifrada, sin limpiar.
        con = sqlite3.connect(os.path.join(self.dir, "ftpstalker.db"))
        try:
            marca = con.execute(
                "SELECT valor FROM ajustes WHERE clave='limpieza_claves'"
            ).fetchone()
            clave = con.execute(
                "SELECT clave FROM servidores WHERE id=?", (sid,)
            ).fetchone()[0]
        finally:
            con.close()
        self.assertEqual(marca[0], "pendiente")
        self.assertTrue(esta_cifrado(clave))

        # La apertura siguiente ve la marca y repite la limpieza.
        s2 = Store(self.dir, Cifrador(LLAVE))
        try:
            self.assertEqual(s2.servidor_con_clave(sid)["clave"],
                             self.SECRETO1)
            self.assertEqual(s2.ajuste("limpieza_claves", None), "hecha")
            self._sin_aguja(self.SECRETO1)
        finally:
            s2.cerrar()
        self._sin_aguja(self.SECRETO1)


if __name__ == "__main__":
    unittest.main()
