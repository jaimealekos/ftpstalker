#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests de app.store: alta, motor de diff, snapshots, arbol y retencion.

Cada test corre sobre un datadir temporal propio. Las entradas de listado
se fabrican con un namedtuple local compatible con listado.Entrada (el
store accede por indice), asi el test no depende de otros modulos.

Al final viven tambien los tests de app.auth (usuario con acentos y
permisos de config.json): son cuatro casos y no merecen fichero propio.
"""

import collections
import os
import shutil
import stat
import tempfile
import unittest

from app.auth import Auth
from app.cifrado import Cifrador
from app.store import Store

E = collections.namedtuple("E", "ruta tipo tam fecha")

PROG = {"cada": 6, "unidad": "horas", "ancla": "2026-08-25T09:00",
        "dias_semana": [0, 1, 2, 3, 4, 5, 6]}
LLAVE_PRUEBA = bytes(range(32))


class TestStore(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ftpstalker_test_")
        self.store = Store(self.dir, Cifrador(LLAVE_PRUEBA))

    def tearDown(self):
        self.store.cerrar()
        shutil.rmtree(self.dir, ignore_errors=True)

    # ------------------------------------------------------------- utilidades
    def _srv(self, **extra):
        campos = {"nombre": "nas", "host": "ftp.ejemplo.com", "prog": PROG,
                  "anonimo": 0, "usuario": "admin", "clave": "secreta"}
        campos.update(extra)
        return self.store.crear_servidor(campos)

    def _escanear(self, sid, entradas, metodo="mlsd", motivo="programado",
                  ilistables=()):
        eid = self.store.abrir_escaneo(sid, motivo)
        return self.store.cerrar_escaneo_ok(eid, entradas, metodo,
                                            ilistables=ilistables)

    def _num_snapshots(self, sid):
        return self.store._con.execute(
            "SELECT COUNT(*) AS n FROM snapshots WHERE servidor_id=?",
            (sid,)).fetchone()["n"]

    # ------------------------------------------------------------- servidores
    def test_alta_edicion_borrado(self):
        sid = self._srv()
        lista = self.store.listar_servidores()
        self.assertEqual(len(lista), 1)
        s = lista[0]
        self.assertNotIn("clave", s)          # la clave FTP jamas sale
        self.assertEqual(s["prog"], PROG)     # prog TEXT devuelto parseado
        self.assertEqual(s["host"], "ftp.ejemplo.com")
        self.assertEqual(s["ruta"], "/")
        self.assertNotIn("clave", self.store.servidor(sid))
        self.assertEqual(self.store.servidor_con_clave(sid)["clave"], "secreta")
        self.assertIsNone(self.store.servidor(999))

        # clave=='' conserva la anterior; el resto se actualiza
        self.store.editar_servidor(sid, {"clave": "", "nombre": "otro",
                                         "puerto": "2121"})
        s = self.store.servidor_con_clave(sid)
        self.assertEqual(s["clave"], "secreta")
        self.assertEqual(s["nombre"], "otro")
        self.assertEqual(s["puerto"], 2121)
        self.store.editar_servidor(sid, {"clave": "nueva"})
        self.assertEqual(self.store.servidor_con_clave(sid)["clave"], "nueva")

        self.store.borrar_servidor(sid)
        self.assertEqual(self.store.listar_servidores(), [])

    # ---------------------------------------------------------------- escaneo
    def test_primer_escaneo(self):
        sid = self._srv()
        fila = self._escanear(sid, [
            E("docs", "d", None, None),
            E("docs/a.txt", "f", 100, "2026-08-01 10:00"),
            E("b.txt", "f", 5, "2026-08-02 09:30")])
        self.assertEqual(fila["estado"], "primero")
        self.assertEqual((fila["nuevos"], fila["borrados"],
                          fila["modificados"]), (0, 0, 0))
        self.assertEqual(fila["num_archivos"], 2)
        self.assertEqual(fila["num_dirs"], 1)
        self.assertEqual(fila["bytes_total"], 105)
        self.assertIsNotNone(fila["snapshot_id"])
        self.assertIsNotNone(fila["fin"])
        r = self.store.cambios(fila["id"])
        self.assertEqual(r, {"total": 0, "filas": []})

    def test_segundo_escaneo_nbm(self):
        sid = self._srv()
        self._escanear(sid, [
            E("docs", "d", None, None),
            E("docs/a.txt", "f", 100, "2026-08-01 10:00"),
            E("b.txt", "f", 5, "2026-08-02 09:30")])
        fila = self._escanear(sid, [
            E("docs", "d", None, None),
            E("docs/a.txt", "f", 200, "2026-08-03 12:00"),
            E("c.txt", "f", 7, "2026-08-03 12:01"),
            E("fotos", "d", None, None)])
        self.assertEqual(fila["estado"], "ok")
        self.assertEqual((fila["nuevos"], fila["borrados"],
                          fila["modificados"]), (2, 1, 1))
        r = self.store.cambios(fila["id"])
        self.assertEqual(r["total"], 4)
        por_ruta = dict((f["ruta"], f) for f in r["filas"])
        self.assertEqual(por_ruta["b.txt"]["tipo"], "B")
        self.assertEqual(por_ruta["b.txt"]["tam_antes"], 5)
        self.assertIsNone(por_ruta["b.txt"]["tam_despues"])
        self.assertEqual(por_ruta["c.txt"]["tipo"], "N")
        self.assertEqual(por_ruta["c.txt"]["carpeta"], "")
        self.assertEqual(por_ruta["c.txt"]["nombre"], "c.txt")
        self.assertEqual(por_ruta["c.txt"]["tam_despues"], 7)
        m = por_ruta["docs/a.txt"]
        self.assertEqual((m["tipo"], m["carpeta"], m["nombre"]),
                         ("M", "docs", "a.txt"))
        self.assertEqual((m["tam_antes"], m["tam_despues"]), (100, 200))
        self.assertEqual(por_ruta["fotos"]["tipo"], "N")
        self.assertEqual(por_ruta["fotos"]["es_dir"], 1)
        # filtros y paginacion
        self.assertEqual(self.store.cambios(fila["id"], tipo="N")["total"], 2)
        self.assertEqual(self.store.cambios(fila["id"], q="a.txt")["total"], 1)
        pag = self.store.cambios(fila["id"], limite=2, desde=0)
        self.assertEqual((pag["total"], len(pag["filas"])), (4, 2))

    def test_snapshot_reutilizado_sin_cambios(self):
        sid = self._srv()
        entradas = [E("docs", "d", None, None),
                    E("docs/a.txt", "f", 100, "2026-08-01 10:00")]
        f1 = self._escanear(sid, entradas)
        f2 = self._escanear(sid, entradas)
        self.assertEqual(f2["estado"], "ok")
        self.assertEqual((f2["nuevos"], f2["borrados"], f2["modificados"]),
                         (0, 0, 0))
        self.assertEqual(f2["snapshot_id"], f1["snapshot_id"])
        n = self.store._con.execute(
            "SELECT COUNT(*) AS n FROM snapshots").fetchone()["n"]
        self.assertEqual(n, 1)

    def test_snapshot_nuevo_si_cambia_el_metodo(self):
        """Sin cambios pero de MLSD a LIST: hay que guardar snapshot nuevo.

        Si se reutilizara el viejo, su metodo se quedaria congelado en
        'mlsd' para siempre y las fechas se ignorarian en todos los
        escaneos siguientes (una modificacion que solo toca la fecha no se
        detectaria nunca mas).
        """
        sid = self._srv()
        f1 = self._escanear(sid, [E("a.txt", "f", 100, "2026-08-01 10:00")],
                            metodo="mlsd")
        f2 = self._escanear(sid, [E("a.txt", "f", 100, "2026-08-01")],
                            metodo="list")
        self.assertEqual((f2["nuevos"], f2["borrados"], f2["modificados"]),
                         (0, 0, 0))        # metodo distinto: fechas ignoradas
        self.assertNotEqual(f2["snapshot_id"], f1["snapshot_id"])
        self.assertEqual(self._num_snapshots(sid), 2)
        # y a partir de aqui, con el mismo metodo, las fechas vuelven a valer
        f3 = self._escanear(sid, [E("a.txt", "f", 100, "2026-08-04")],
                            metodo="list")
        self.assertEqual(f3["modificados"], 1)

    # ----------------------------------------------------- listado incompleto
    def test_ilistables_descartan_el_escaneo(self):
        """550 en un subdirectorio conocido -> escaneo a la basura."""
        sid = self._srv()
        entradas = [E("docs", "d", None, None),
                    E("docs/a.txt", "f", 100, "2026-08-01 10:00"),
                    E("b.txt", "f", 5, "2026-08-02 09:30")]
        f1 = self._escanear(sid, entradas)
        # docs no se pudo listar: llega sin su contenido
        f2 = self._escanear(sid, [E("docs", "d", None, None),
                                  E("b.txt", "f", 5, "2026-08-02 09:30")],
                            ilistables=["docs"])
        self.assertEqual(f2["estado"], "error")
        self.assertIn("no se pudo listar 1 carpeta", f2["error"])
        self.assertIn("descartado", f2["error"])
        self.assertIsNotNone(f2["fin"])
        self.assertIsNone(f2["snapshot_id"])
        # ni un solo cambio grabado ni snapshot nuevo: el historico intacto
        self.assertEqual(self.store.cambios(f2["id"])["total"], 0)
        self.assertEqual(self._num_snapshots(sid), 1)
        # el arbol sigue enseñando el snapshot bueno del escaneo anterior
        arbol = self.store.arbol(sid)
        self.assertEqual(arbol["escaneo"]["id"], f1["id"])
        self.assertEqual([e["nombre"] for e in
                          self.store.arbol(sid, "docs")["entradas"]],
                         ["a.txt"])
        # y el siguiente escaneo completo vuelve a comparar contra el bueno
        f3 = self._escanear(sid, entradas)
        self.assertEqual(f3["estado"], "ok")
        self.assertEqual((f3["nuevos"], f3["borrados"], f3["modificados"]),
                         (0, 0, 0))

    def test_ilistables_primer_escaneo_no_descarta(self):
        """Sin snapshot previo no hay nada que falsear: se guarda igual."""
        sid = self._srv()
        f = self._escanear(sid, [E("docs", "d", None, None),
                                 E("b.txt", "f", 5, "2026-08-02 09:30")],
                           ilistables=["docs"])
        self.assertEqual(f["estado"], "primero")
        self.assertIsNotNone(f["snapshot_id"])
        self.assertEqual(self._num_snapshots(sid), 1)
        # lo mismo con el listado truncado por tope
        sid2 = self._srv(nombre="otro")
        f2 = self._escanear(sid2, [E("b.txt", "f", 5, "2026-08-02 09:30")],
                            ilistables=["*TRUNCADO*"])
        self.assertEqual(f2["estado"], "primero")

    def test_ilistable_sin_contenido_conocido_no_descarta(self):
        """Carpeta nueva (o prefijo que no casa) ilistable: escaneo normal."""
        sid = self._srv()
        self._escanear(sid, [E("fotos", "d", None, None),
                             E("fotos/x.jpg", "f", 9, "2026-08-01")])
        # 'nueva' no existia en el snapshot previo y 'foto' NO es prefijo de
        # 'fotos/x.jpg' (se compara por segmentos, no por texto)
        f2 = self._escanear(sid, [E("fotos", "d", None, None),
                                  E("fotos/x.jpg", "f", 9, "2026-08-01"),
                                  E("nueva", "d", None, None)],
                            ilistables=["nueva", "foto"])
        self.assertEqual(f2["estado"], "ok")
        self.assertEqual(f2["nuevos"], 1)
        self.assertEqual(self._num_snapshots(sid), 2)
        # pero si la ilistable es la propia carpeta conocida, se descarta
        f3 = self._escanear(sid, [E("fotos", "d", None, None),
                                  E("nueva", "d", None, None)],
                            ilistables=["fotos"])
        self.assertEqual(f3["estado"], "error")

    def test_truncado_descarta(self):
        sid = self._srv()
        self._escanear(sid, [E("a.txt", "f", 1, "2026-08-01"),
                             E("b.txt", "f", 2, "2026-08-01")])
        f2 = self._escanear(sid, [E("a.txt", "f", 1, "2026-08-01")],
                            ilistables=["*TRUNCADO*"])
        self.assertEqual(f2["estado"], "error")
        self.assertIn("truncado", f2["error"])
        self.assertIn("descartado", f2["error"])
        self.assertEqual(self._num_snapshots(sid), 1)
        self.assertEqual(self.store.cambios(f2["id"])["total"], 0)

    # --------------------------------------------------------- regla de fechas
    def test_regla_fechas_precision(self):
        sid = self._srv()
        self._escanear(sid, [E("a.txt", "f", 100, "2026-08-01 10:00:00")])
        # misma fecha con menos precision -> se trunca -> no es M
        f2 = self._escanear(sid, [E("a.txt", "f", 100, "2026-08-01 10:00")])
        self.assertEqual(f2["modificados"], 0)
        # solo dia, mismo dia -> tampoco
        f3 = self._escanear(sid, [E("a.txt", "f", 100, "2026-08-01")])
        self.assertEqual(f3["modificados"], 0)
        # dia distinto, mismo tamano -> M
        f4 = self._escanear(sid, [E("a.txt", "f", 100, "2026-08-02")])
        self.assertEqual(f4["modificados"], 1)
        # fecha None en un lado -> se ignoran fechas, mismo tamano -> nada
        f5 = self._escanear(sid, [E("a.txt", "f", 100, None)])
        self.assertEqual(f5["modificados"], 0)

    def test_regla_metodo_distinto(self):
        sid = self._srv()
        self._escanear(sid, [E("a.txt", "f", 100, "2026-08-01 10:00")],
                       metodo="mlsd")
        # metodo distinto: fechas ignoradas aunque difieran
        f2 = self._escanear(sid, [E("a.txt", "f", 100, "2026-08-05")],
                            metodo="list")
        self.assertEqual(f2["modificados"], 0)
        # pero el tamano sigue mandando
        f3 = self._escanear(sid, [E("a.txt", "f", 200, "2026-08-05")],
                            metodo="list")
        self.assertEqual(f3["modificados"], 1)

    # ------------------------------------------------------------------ arbol
    def test_arbol(self):
        sid = self._srv()
        self._escanear(sid, [
            E("docs", "d", None, None),
            E("docs/sub", "d", None, None),
            E("docs/sub/x.bin", "f", 9, "2026-08-01"),
            E("docs/a.txt", "f", 100, "2026-08-01 10:00"),
            E("b.txt", "f", 5, "2026-08-01 09:00")])
        f2 = self._escanear(sid, [
            E("docs", "d", None, None),
            E("docs/sub", "d", None, None),
            E("docs/sub/x.bin", "f", 9, "2026-08-01"),
            E("docs/a.txt", "f", 200, "2026-08-02 10:00"),
            E("c.txt", "f", 7, "2026-08-02 11:00")])
        raiz = self.store.arbol(sid)
        self.assertEqual(raiz["escaneo"]["id"], f2["id"])
        nombres = [e["nombre"] for e in raiz["entradas"]]
        self.assertEqual(nombres, ["docs", "c.txt"])  # dirs primero, sin b.txt
        self.assertEqual(raiz["entradas"][0]["tipo"], "d")
        self.assertEqual(raiz["entradas"][1]["cambio"], "N")
        self.assertIsNone(raiz["entradas"][0]["cambio"])
        docs = self.store.arbol(sid, "docs")
        self.assertEqual([e["nombre"] for e in docs["entradas"]],
                         ["sub", "a.txt"])
        a = [e for e in docs["entradas"] if e["nombre"] == "a.txt"][0]
        self.assertEqual(a["cambio"], "M")
        self.assertEqual(a["tam"], 200)
        sub = self.store.arbol(sid, "docs/sub")
        self.assertEqual([e["nombre"] for e in sub["entradas"]], ["x.bin"])
        self.assertIsNone(sub["entradas"][0]["cambio"])
        # sin escaneos no hay arbol; servidor inexistente tampoco
        self.assertIsNone(self.store.arbol(self._srv(nombre="vacio")))
        self.assertIsNone(self.store.arbol(999))

    # ------------------------------------------------------- fotos del arbol
    def test_fotos_deduplica_snapshot_reutilizado(self):
        """Varios escaneos comparten snapshot: son UNA foto, la que lo creo.

        cerrar_escaneo_ok reutiliza el snapshot anterior cuando no hay
        cambios, asi que sin deduplicar saldrian tres opciones identicas en
        el selector, y dos de ellas con 0/0/0 (los contadores del escaneo
        que no cambio nada no explican la foto que se esta viendo).
        """
        sid = self._srv()
        entradas = [E("docs", "d", None, None),
                    E("docs/a.txt", "f", 100, "2026-08-01 10:00")]
        f1 = self._escanear(sid, entradas)
        f2 = self._escanear(sid, entradas)          # sin cambios: misma foto
        self.assertEqual(f2["snapshot_id"], f1["snapshot_id"])
        self.assertEqual([f["id"] for f in self.store.fotos(sid)], [f1["id"]])

        cambiadas = [E("docs", "d", None, None),
                     E("docs/a.txt", "f", 200, "2026-08-02 10:00")]
        f3 = self._escanear(sid, cambiadas)
        self._escanear(sid, cambiadas)              # otra vez la misma foto
        fotos = self.store.fotos(sid)
        self.assertEqual([f["id"] for f in fotos], [f3["id"], f1["id"]])
        self.assertEqual(fotos[0]["estado"], "ok")
        self.assertEqual(fotos[0]["modificados"], 1)   # contadores del que la creo
        self.assertEqual(fotos[1]["estado"], "primero")
        self.assertEqual(fotos[1]["num_archivos"], 1)
        self.assertEqual(fotos[1]["num_dirs"], 1)
        self.assertIsNotNone(fotos[0]["fin"])
        self.assertEqual([f["id"] for f in self.store.fotos(sid, limite=1)],
                         [f3["id"]])

    def test_fotos_sin_escaneos_ni_errores(self):
        sid = self._srv()
        self.assertEqual(self.store.fotos(sid), [])
        eid = self.store.abrir_escaneo(sid, "manual")
        self.store.cerrar_escaneo_error(eid, "no se pudo conectar: timeout")
        self.assertEqual(self.store.fotos(sid), [])   # un error no es una foto
        f1 = self._escanear(sid, [E("a.txt", "f", 1, "2026-08-01"),
                                  E("b.txt", "f", 2, "2026-08-01")])
        # y un escaneo descartado por listado incompleto, tampoco
        f2 = self._escanear(sid, [E("a.txt", "f", 1, "2026-08-01")],
                            ilistables=["*TRUNCADO*"])
        self.assertEqual(f2["estado"], "error")
        self.assertEqual([f["id"] for f in self.store.fotos(sid)], [f1["id"]])
        self.assertEqual(self.store.fotos(999), [])

    def test_arbol_por_foto(self):
        sid = self._srv()
        f1 = self._escanear(sid, [
            E("docs", "d", None, None),
            E("docs/a.txt", "f", 100, "2026-08-01 10:00"),
            E("b.txt", "f", 5, "2026-08-01 09:00")])
        f2 = self._escanear(sid, [
            E("docs", "d", None, None),
            E("docs/a.txt", "f", 200, "2026-08-02 10:00"),
            E("c.txt", "f", 7, "2026-08-02 11:00")])
        f3 = self._escanear(sid, [
            E("docs", "d", None, None),
            E("docs/a.txt", "f", 200, "2026-08-02 10:00"),
            E("c.txt", "f", 9, "2026-08-03 11:00")])

        # sin escaneo_id se sigue viendo la ultima foto, como siempre
        ahora = self.store.arbol(sid)
        self.assertEqual(ahora["escaneo"]["id"], f3["id"])
        self.assertEqual([e["nombre"] for e in ahora["entradas"]],
                         ["docs", "c.txt"])

        # la foto vieja ensena lo que habia ENTONCES, no lo de ahora
        viejo = self.store.arbol(sid, "", f1["id"])
        self.assertEqual(viejo["escaneo"]["id"], f1["id"])
        self.assertEqual([e["nombre"] for e in viejo["entradas"]],
                         ["docs", "b.txt"])
        docs = self.store.arbol(sid, "docs", f1["id"])
        self.assertEqual(docs["entradas"][0]["tam"], 100)   # antes del M
        # en la primera foto no hay cambios, aunque b.txt se borrara despues
        self.assertEqual([e["cambio"] for e in viejo["entradas"]],
                         [None, None])

        # las marcas son las de ESE escaneo: en f2, c.txt es nuevo; el M que
        # trajo f3 no puede colarse en una foto que no lo conoce
        raiz2 = self.store.arbol(sid, "", f2["id"])
        self.assertEqual(dict((e["nombre"], e["cambio"])
                              for e in raiz2["entradas"]),
                         {"docs": None, "c.txt": "N"})
        self.assertEqual(dict((e["nombre"], e["cambio"])
                              for e in ahora["entradas"]),
                         {"docs": None, "c.txt": "M"})

        # todas las respuestas traen el selector de fotos, el mismo siempre
        self.assertEqual([f["id"] for f in ahora["fotos"]],
                         [f3["id"], f2["id"], f1["id"]])
        self.assertEqual(viejo["fotos"], ahora["fotos"])

        # foto de otro servidor, inexistente o sin snapshot -> None (404)
        otro = self._srv(nombre="otro")
        f_otro = self._escanear(otro, [E("z.txt", "f", 1, "2026-08-01")])
        self.assertIsNone(self.store.arbol(sid, "", f_otro["id"]))
        self.assertIsNone(self.store.arbol(sid, "", 999999))
        eid = self.store.abrir_escaneo(sid, "manual")
        self.store.cerrar_escaneo_error(eid, "no se pudo conectar: timeout")
        self.assertIsNone(self.store.arbol(sid, "", eid))

    # -------------------------------------------------------------- espacio
    def test_espacio_por_servidor(self):
        vacio = self._srv(nombre="vacio")
        lleno = self._srv(nombre="lleno")
        self._escanear(lleno, [E("docs", "d", None, None),
                               E("docs/a.txt", "f", 100, "2026-08-01 10:00"),
                               E("b.txt", "f", 5, "2026-08-02 09:30")])
        self._escanear(lleno, [E("docs", "d", None, None),
                               E("docs/a.txt", "f", 200, "2026-08-03 10:00"),
                               E("c.txt", "f", 7, "2026-08-03 10:01")])
        filas = self.store.espacio_por_servidor()
        # salen todos y de mayor a menor
        self.assertEqual([f["id"] for f in filas], [lleno, vacio])
        por_id = dict((f["id"], f) for f in filas)

        sin_nada = por_id[vacio]
        self.assertEqual(sin_nada["nombre"], "vacio")
        self.assertEqual(sin_nada["bytes"], 0)
        self.assertEqual((sin_nada["n_snapshots"], sin_nada["n_cambios"],
                          sin_nada["n_escaneos"]), (0, 0, 0))

        con_datos = por_id[lleno]
        self.assertEqual(con_datos["n_snapshots"], 2)
        self.assertEqual(con_datos["n_escaneos"], 2)
        self.assertEqual(con_datos["n_cambios"], 3)   # B b.txt, N c.txt, M a.txt
        self.assertGreater(con_datos["snapshots"], 0)
        self.assertGreater(con_datos["cambios"], 0)
        self.assertGreater(con_datos["escaneos"], 0)
        # el total es exactamente la suma de las tres partes
        self.assertEqual(con_datos["bytes"],
                         con_datos["snapshots"] + con_datos["cambios"] +
                         con_datos["escaneos"])
        self.assertGreater(con_datos["bytes"], sin_nada["bytes"])

    # --------------------------------------------------------------- historia
    def test_historia(self):
        sid = self._srv()
        self._escanear(sid, [E("otro.txt", "f", 1, "2026-08-01")])
        self._escanear(sid, [E("otro.txt", "f", 1, "2026-08-01"),
                             E("a.txt", "f", 100, "2026-08-02")])
        self._escanear(sid, [E("otro.txt", "f", 1, "2026-08-01"),
                             E("a.txt", "f", 300, "2026-08-03")])
        h = self.store.historia(sid, "a.txt")
        self.assertEqual([c["tipo"] for c in h], ["M", "N"])  # reciente primero
        self.assertEqual(h[0]["tam_antes"], 100)
        self.assertEqual(h[0]["tam_despues"], 300)
        for c in h:
            self.assertIsInstance(c["fecha"], int)  # fin del escaneo
        self.assertEqual(self.store.historia(sid, "no-existe"), [])

    # --------------------------------------------------------------- comparar
    def test_comparar(self):
        sid = self._srv()
        f1 = self._escanear(sid, [E("a.txt", "f", 100, "2026-08-01"),
                                  E("b.txt", "f", 5, "2026-08-01")])
        self._escanear(sid, [E("a.txt", "f", 200, "2026-08-02"),
                             E("c.txt", "f", 1, "2026-08-02")])
        f3 = self._escanear(sid, [E("a.txt", "f", 200, "2026-08-02"),
                                  E("c.txt", "f", 2, "2026-08-03")])
        r = self.store.comparar(sid, f1["id"], f3["id"])
        self.assertEqual(r["a"]["id"], f1["id"])
        self.assertEqual(r["b"]["id"], f3["id"])
        por_ruta = dict((c["ruta"], c["tipo"]) for c in r["cambios"])
        self.assertEqual(por_ruta,
                         {"a.txt": "M", "b.txt": "B", "c.txt": "N"})
        # el diff acumulado ve el estado final de c.txt
        c = [x for x in r["cambios"] if x["ruta"] == "c.txt"][0]
        self.assertEqual(c["tam_despues"], 2)
        # orden invertido: se normaliza (a el mas viejo) y da lo mismo
        r2 = self.store.comparar(sid, f3["id"], f1["id"])
        self.assertEqual(r2["a"]["id"], f1["id"])
        self.assertEqual(r2["cambios"], r["cambios"])
        # escaneo de otro servidor o inexistente -> None
        self.assertIsNone(self.store.comparar(sid, f1["id"], 999))
        self.assertIsNone(self.store.comparar(999, f1["id"], f3["id"]))

    # ------------------------------------------------------- racha y errores
    def test_racha_errores_y_paginacion(self):
        sid = self._srv()
        f1 = self._escanear(sid, [E("a.txt", "f", 1, "2026-08-01")])
        f2 = self._escanear(sid, [E("a.txt", "f", 2, "2026-08-02")])
        eid = self.store.abrir_escaneo(sid, "manual")
        self.store.cerrar_escaneo_error(eid, "no se pudo conectar: timeout")
        racha = self.store.racha(sid)
        self.assertEqual([r["id"] for r in racha], [f1["id"], f2["id"]])
        self.assertEqual(racha[1]["modificados"], 1)
        ultimo = self.store.ultimo_escaneo(sid)
        self.assertEqual(ultimo["id"], eid)
        self.assertEqual(ultimo["estado"], "error")
        self.assertEqual(ultimo["error"], "no se pudo conectar: timeout")
        self.assertEqual(ultimo["motivo"], "manual")
        # escaneos: descendente, con limite y antes_de
        todos = self.store.escaneos(sid)
        self.assertEqual([e["id"] for e in todos], [eid, f2["id"], f1["id"]])
        self.assertEqual(len(self.store.escaneos(sid, limite=1)), 1)
        antes = self.store.escaneos(sid, antes_de=f2["id"])
        self.assertEqual([e["id"] for e in antes], [f1["id"]])
        self.assertEqual(self.store.escaneo(f1["id"])["id"], f1["id"])
        self.assertIsNone(self.store.escaneo(999))

    # -------------------------------------------------------------- retencion
    def test_retencion(self):
        self.store.poner_ajuste("retencion_snapshots", "1")
        self.assertEqual(self.store.ajuste("retencion_snapshots", "90"), "1")
        sid = self._srv()
        f1 = self._escanear(sid, [E("a.txt", "f", 1, "2026-08-01")])
        f2 = self._escanear(sid, [E("a.txt", "f", 1, "2026-08-01")])  # reutiliza
        f3 = self._escanear(sid, [E("a.txt", "f", 3, "2026-08-03")])
        self.assertEqual(f2["snapshot_id"], f1["snapshot_id"])
        filas = self.store._con.execute(
            "SELECT id FROM snapshots WHERE servidor_id=?", (sid,)).fetchall()
        self.assertEqual([f["id"] for f in filas], [f3["snapshot_id"]])
        # el referenciado por el ultimo escaneo sigue vivo y el arbol funciona
        self.assertEqual(self.store.ultimo_escaneo(sid)["snapshot_id"],
                         f3["snapshot_id"])
        self.assertIsNotNone(self.store.arbol(sid))
        # los escaneos viejos quedan sin snapshot pero no se borran
        self.assertIsNone(self.store.escaneo(f1["id"])["snapshot_id"])
        self.assertEqual(len(self.store.escaneos(sid)), 3)
        # y comparar contra un escaneo podado devuelve None, no revienta
        self.assertIsNone(self.store.comparar(sid, f1["id"], f3["id"]))

    def test_retencion_ilimitada(self):
        self.store.poner_ajuste("retencion_snapshots", "0")
        sid = self._srv()
        self._escanear(sid, [E("a.txt", "f", 1, "2026-08-01")])
        self._escanear(sid, [E("a.txt", "f", 2, "2026-08-02")])
        self._escanear(sid, [E("a.txt", "f", 3, "2026-08-03")])
        n = self.store._con.execute(
            "SELECT COUNT(*) AS n FROM snapshots WHERE servidor_id=?",
            (sid,)).fetchone()["n"]
        self.assertEqual(n, 3)

    # ---------------------------------------------------------------- ajustes
    def test_ajustes(self):
        self.assertEqual(self.store.ajuste("x", "defecto"), "defecto")
        self.store.poner_ajuste("x", "1")
        self.assertEqual(self.store.ajuste("x", "defecto"), "1")
        self.store.poner_ajuste("x", "2")
        self.assertEqual(self.store.ajuste("x", "defecto"), "2")


class TestAuth(unittest.TestCase):
    """app.auth: usuario con acentos, cookies y permisos de config.json."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ftpstalker_test_")
        self.auth = Auth(self.dir)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_usuario_con_acentos(self):
        """Un admin llamado josé dejaba el login muerto para siempre.

        hmac.compare_digest sobre str con caracteres no ASCII lanza
        TypeError: con la contrasena correcta el panel devolvia 500 y no
        habia forma de entrar sin borrar config.json a mano.
        """
        self.assertTrue(self.auth.alta("josé", "contrasena8"))
        self.assertTrue(self.auth.verificar("josé", "contrasena8"))
        self.assertTrue(self.auth.verificar("  josé  ", "contrasena8"))
        self.assertFalse(self.auth.verificar("jose", "contrasena8"))
        self.assertFalse(self.auth.verificar("josé", "otra-clave"))
        # la sesion tambien va (el cuerpo de la cookie lleva el usuario)
        cookie = self.auth.cookie_nueva()
        self.assertTrue(self.auth.cookie_valida(cookie))
        self.assertFalse(self.auth.cookie_valida(cookie + "x"))
        # firma no-ASCII venida del cliente: False, nunca TypeError
        self.assertFalse(self.auth.cookie_valida("josé|99999999999|ñoño"))
        # y el cambio de clave (que reverifica) sigue funcionando
        self.assertTrue(self.auth.cambiar_clave("contrasena8", "otra12345"))
        # y cierra la sesion abierta: hay que entrar con la nueva
        self.assertFalse(self.auth.cookie_valida(cookie))
        self.assertTrue(self.auth.cookie_valida(self.auth.cookie_nueva()))
        self.assertTrue(self.auth.verificar("josé", "otra12345"))
        self.assertFalse(self.auth.verificar("josé", "contrasena8"))
        # el config releido de disco vale igual (json escapa el no-ASCII)
        otro = Auth(self.dir)
        self.assertTrue(otro.verificar("josé", "otra12345"))

    def test_config_permisos_600(self):
        """El secreto de firma no puede pasearse en 644 ni un instante."""
        self.auth.alta("admin", "contrasena8")
        ruta = os.path.join(self.dir, "config.json")
        self.assertFalse(os.path.exists(ruta + ".tmp"))
        if os.name != "posix":
            self.skipTest("los permisos POSIX no aplican en Windows")
        modo = stat.S_IMODE(os.stat(ruta).st_mode)
        self.assertEqual(modo, 0o600)

    def test_cambiar_usuario(self):
        """Renombrar al admin no puede dejarle fuera ni de la sesion abierta."""
        self.assertEqual(self.auth.usuario(), "")   # sin cuenta todavia
        self.assertFalse(self.auth.cambiar_usuario("otro", "contrasena8"))
        self.auth.alta("admin", "contrasena8")
        self.assertEqual(self.auth.usuario(), "admin")
        cookie = self.auth.cookie_nueva()

        self.assertFalse(self.auth.cambiar_usuario("nuevo", "la-que-no-es"))
        self.assertFalse(self.auth.cambiar_usuario("   ", "contrasena8"))
        self.assertFalse(self.auth.cambiar_usuario("x" * 65, "contrasena8"))
        self.assertEqual(self.auth.usuario(), "admin")

        self.assertTrue(self.auth.cambiar_usuario("  josé  ", "contrasena8"))
        self.assertEqual(self.auth.usuario(), "josé")
        self.assertTrue(self.auth.verificar("josé", "contrasena8"))
        self.assertFalse(self.auth.verificar("admin", "contrasena8"))
        # el secreto de firma no se toca: la sesion de antes sigue valiendo
        self.assertTrue(self.auth.cookie_valida(cookie))
        # y lo guardado en disco es lo mismo
        self.assertEqual(Auth(self.dir).usuario(), "josé")

    def test_alta_una_sola_vez(self):
        self.assertFalse(self.auth.configurado())
        self.assertFalse(self.auth.alta("admin", "corta"))     # < 8
        self.assertFalse(self.auth.alta("", "contrasena8"))    # sin usuario
        self.assertTrue(self.auth.alta("admin", "contrasena8"))
        self.assertTrue(self.auth.configurado())
        self.assertFalse(self.auth.alta("otro", "contrasena8"))
        self.assertTrue(self.auth.verificar("admin", "contrasena8"))


if __name__ == "__main__":
    unittest.main()
