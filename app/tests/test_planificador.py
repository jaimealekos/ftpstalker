#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pruebas del planificador: rejilla de disparos, cola y catch-up.

El catch-up y la cola se prueban con un store y un escaner falsos (duck
typing), sin hilo de fondo: se llama a _vuelta() a mano.
"""

import threading
import time
import unittest
from datetime import datetime, timedelta

from app import planificador as planificador_mod
from app.planificador import Planificador, proximo_disparo

TODOS = [0, 1, 2, 3, 4, 5, 6]

# Progs que el panel acepta tal cual pero cuya aritmetica de fechas se sale de
# rango (o mezcla naive y aware). Antes cada uno de estos tumbaba /api/estado
# con un 500 permanente; el contrato dice None si el prog es invalido.
BASE_PROG = {"cada": 6, "unidad": "horas", "ancla": "2026-08-25T09:00",
             "dias_semana": TODOS}
# Ancla en el pasado a proposito: con la rejilla ya empezada la aritmetica se
# dispara de verdad (con un ancla futura el primer disparo es el ancla misma y
# no habria desbordamiento que provocar).
PROG_VIEJO = dict(BASE_PROG, ancla="2020-01-01T09:00")
PROGS_IMPOSIBLES = [
    dict(PROG_VIEJO, cada=999999, unidad="semanas"),     # ancla + paso*n
    dict(PROG_VIEJO, cada=10 ** 9, unidad="semanas"),    # ni el timedelta cabe
    dict(PROG_VIEJO, cada=999999, unidad="meses"),       # year must be in 1..9999
    dict(PROG_VIEJO, cada=100000, unidad="meses"),
    dict(PROG_VIEJO, ancla="2020-01-01T09:00+02:00"),    # naive vs aware
    dict(PROG_VIEJO, ancla="2020-01-01T09:00:00-05:00"),
]


def esperar(condicion, segundos=5):
    """Espera activa (con tope) a que la condicion se cumpla."""
    limite = time.time() + segundos
    while time.time() < limite:
        if condicion():
            return True
        time.sleep(0.01)
    return condicion()


# ------------------------------------------------------------ proximo_disparo

class TestProximoDisparo(unittest.TestCase):

    def test_rejilla_horas(self):
        # ancla 09:00 cada 6 h -> 09, 15, 21, 03, 09...
        p = {"cada": 6, "unidad": "horas", "ancla": "2026-08-25T09:00",
             "dias_semana": TODOS}
        self.assertEqual(proximo_disparo(p, datetime(2026, 8, 25, 10, 0)),
                         datetime(2026, 8, 25, 15, 0))
        # justo sobre un punto de la rejilla: estrictamente posterior
        self.assertEqual(proximo_disparo(p, datetime(2026, 8, 25, 15, 0)),
                         datetime(2026, 8, 25, 21, 0))
        # de noche salta al dia siguiente (21 + 6 = 03)
        self.assertEqual(proximo_disparo(p, datetime(2026, 8, 25, 22, 30)),
                         datetime(2026, 8, 26, 3, 0))
        self.assertEqual(proximo_disparo(p, datetime(2026, 8, 26, 3, 0, 1)),
                         datetime(2026, 8, 26, 9, 0))

    def test_ancla_futura(self):
        p = {"cada": 6, "unidad": "horas", "ancla": "2026-08-25T09:00",
             "dias_semana": TODOS}
        # antes del ancla el primer disparo es el ancla misma
        self.assertEqual(proximo_disparo(p, datetime(2026, 8, 20, 0, 0)),
                         datetime(2026, 8, 25, 9, 0))
        # tambien si su dia de semana esta marcado explicitamente (martes)
        p2 = dict(p, dias_semana=[1])
        self.assertEqual(proximo_disparo(p2, datetime(2026, 8, 20, 0, 0)),
                         datetime(2026, 8, 25, 9, 0))
        # ancla en martes pero solo lunes: se salta hasta el lunes 31
        # (primer punto de la rejilla 09/15/21/03 que cae en lunes: las 03:00)
        p3 = dict(p, dias_semana=[0])
        self.assertEqual(proximo_disparo(p3, datetime(2026, 8, 20, 0, 0)),
                         datetime(2026, 8, 31, 3, 0))

    def test_dias_semana_saltados(self):
        # diario a las 09:00 desde el lunes 24, solo lunes y miercoles:
        # el martes se SALTA (no se mueve)
        p = {"cada": 1, "unidad": "dias", "ancla": "2026-08-24T09:00",
             "dias_semana": [0, 2]}
        self.assertEqual(proximo_disparo(p, datetime(2026, 8, 24, 9, 0)),
                         datetime(2026, 8, 26, 9, 0))
        # tras el miercoles, jue/vie/sab/dom fuera -> lunes 31
        self.assertEqual(proximo_disparo(p, datetime(2026, 8, 26, 9, 0)),
                         datetime(2026, 8, 31, 9, 0))
        # semanal anclada en lunes pidiendo solo sabados: la rejilla no cae
        # nunca en sabado -> None (y sin colgarse)
        p2 = {"cada": 1, "unidad": "semanas", "ancla": "2026-08-24T09:00",
              "dias_semana": [5]}
        self.assertIsNone(proximo_disparo(p2, datetime(2026, 8, 24, 0, 0)))
        # dias_semana vacio -> None
        p3 = dict(p, dias_semana=[])
        self.assertIsNone(proximo_disparo(p3, datetime(2026, 8, 24, 0, 0)))

    def test_meses_con_recorte(self):
        # 31-ene + 1 mes = 28-feb (2026 no bisiesto)...
        p = {"cada": 1, "unidad": "meses", "ancla": "2026-01-31T10:00",
             "dias_semana": TODOS}
        self.assertEqual(proximo_disparo(p, datetime(2026, 1, 31, 10, 0)),
                         datetime(2026, 2, 28, 10, 0))
        # ...y en marzo recupera el dia 31 (el ancla no deriva)
        self.assertEqual(proximo_disparo(p, datetime(2026, 2, 28, 10, 0)),
                         datetime(2026, 3, 31, 10, 0))
        # bisiesto: 31-ene-2028 + 1 mes = 29-feb-2028
        p2 = dict(p, ancla="2028-01-31T10:00")
        self.assertEqual(proximo_disparo(p2, datetime(2028, 2, 1, 0, 0)),
                         datetime(2028, 2, 29, 10, 0))
        # cada 2 meses: ene-31 -> mar-31 (feb ni se toca)
        p3 = dict(p, cada=2)
        self.assertEqual(proximo_disparo(p3, datetime(2026, 2, 15, 0, 0)),
                         datetime(2026, 3, 31, 10, 0))
        # filtro de dias tambien en meses: 28-feb-2026 es sabado -> se salta
        # al 31-mar-2026 (martes)
        p4 = dict(p, dias_semana=[0, 1, 2, 3, 4])
        self.assertEqual(proximo_disparo(p4, datetime(2026, 1, 31, 10, 0)),
                         datetime(2026, 3, 31, 10, 0))

    def test_cada_90_minutos(self):
        p = {"cada": 90, "unidad": "minutos", "ancla": "2026-08-25T09:00",
             "dias_semana": TODOS}
        ancla = datetime(2026, 8, 25, 9, 0)
        self.assertEqual(proximo_disparo(p, ancla),
                         datetime(2026, 8, 25, 10, 30))
        # rejilla 09:00, 10:30, 12:00, 13:30...
        self.assertEqual(proximo_disparo(p, datetime(2026, 8, 25, 13, 0)),
                         datetime(2026, 8, 25, 13, 30))
        # 24 h = 16 pasos de 90': al dia siguiente la rejilla se repite
        self.assertEqual(proximo_disparo(p, datetime(2026, 8, 26, 9, 10)),
                         datetime(2026, 8, 26, 10, 30))
        # salto directo por aritmetica: diez anios mas alla y sigue clavado
        # en la rejilla (esto no puede ir iterando minuto a minuto)
        lejos = datetime(2036, 8, 25, 9, 20)
        d = proximo_disparo(p, lejos)
        self.assertIsNotNone(d)
        self.assertGreater(d, lejos)
        self.assertLessEqual(d - lejos, timedelta(minutes=90))
        self.assertEqual((d - ancla) % timedelta(minutes=90), timedelta(0))

    def test_prog_invalido(self):
        ahora = datetime(2026, 8, 25, 12, 0)
        base = {"cada": 6, "unidad": "horas", "ancla": "2026-08-25T09:00",
                "dias_semana": TODOS}
        rotos = [
            None,                                 # ni siquiera un dict
            "cada 6 horas",
            {},
            dict(base, cada=0),                   # cada < 1
            dict(base, cada=-2),
            dict(base, cada="tres"),
            dict(base, unidad="quincenas"),       # unidad desconocida
            dict(base, unidad=None),
            dict(base, ancla="ayer por la tarde"),  # ancla impresentable
            dict(base, ancla=None),
            dict(base, dias_semana=[]),           # sin dias no hay disparos
            dict(base, dias_semana=7),            # ni iterable siquiera
            dict(base, dias_semana=["lunes"]),
            dict(base, ancla="2026-08-25T09:00+02:00"),  # aqui se va naive
        ]
        for prog in rotos:
            self.assertIsNone(proximo_disparo(prog, ahora),
                              "deberia ser None: %r" % (prog,))

    def test_prog_imposible_devuelve_none(self):
        # Aritmetica fuera de rango = prog invalido, no excepcion suelta.
        ahora = datetime(2026, 8, 25, 12, 0)
        for prog in PROGS_IMPOSIBLES:
            self.assertIsNone(proximo_disparo(prog, ahora),
                              "deberia ser None: %r" % (prog,))
            # el catch-up usa la otra cara de la rejilla: tampoco puede
            # reventar (se llama desde la vuelta del hilo). Aqui el ancla
            # misma suele ser un disparo valido, asi que basta con que no
            # lance: None o datetime.
            ult = planificador_mod._ultimo_disparo(prog, ahora)
            self.assertTrue(ult is None or isinstance(ult, datetime),
                            "ultimo disparo raro: %r" % (ult,))

    def test_fecha_lejana_no_revienta(self):
        # 999.999.999 minutos cae en el anio ~3921: datetime valido, pero
        # fuera del rango de time.mktime en Windows -> epoch None, sin traza.
        prog = dict(PROG_VIEJO, cada=999999999, unidad="minutos")
        d = proximo_disparo(prog, datetime(2026, 8, 25, 12, 0))
        self.assertTrue(d is None or isinstance(d, datetime))
        if d is not None:
            t = planificador_mod._a_epoch(d)
            self.assertTrue(t is None or isinstance(t, int))


# ------------------------------------------------- dobles para el planificador

class StoreFalso(object):
    """Lo minimo que el planificador usa del store (duck typing)."""

    def __init__(self):
        self.servidores = []   # filas: {"id", "activo", "prog"}
        self.ultimos = {}      # servidor_id -> fila de escaneo o None

    def listar_servidores(self):
        return [dict(s) for s in self.servidores]

    def ultimo_escaneo(self, servidor_id):
        return self.ultimos.get(servidor_id)


class EscanerFalso(object):
    """Registra las llamadas; puede bloquearse para simular escaneos largos."""

    def __init__(self):
        self.llamadas = []     # [(servidor_id, motivo)]
        self.bloqueo = None    # threading.Event: si esta, el escaneo espera
        self._lock = threading.Lock()

    def __call__(self, servidor_id, motivo, progreso=None):
        if progreso is not None:
            progreso(3, 42)
        with self._lock:
            self.llamadas.append((servidor_id, motivo))
        if self.bloqueo is not None:
            self.bloqueo.wait(5)


class _ThreadingRoto(object):
    """Sustituto de `threading` para el planificador: hilos que no arrancan.

    Se cambia solo el nombre 'threading' del modulo planificador, nunca el
    modulo de verdad (los Lock/Event ya creados siguen siendo los buenos).
    """

    class Thread(object):
        def __init__(self, *a, **kw):
            pass

        def start(self):
            raise RuntimeError("can't start new thread")


def epoch(dt):
    return int(time.mktime(dt.timetuple()))


def prog_horas(ancla, cada=6):
    return {"cada": cada, "unidad": "horas",
            "ancla": ancla.strftime("%Y-%m-%dT%H:%M"), "dias_semana": TODOS}


# ------------------------------------------------------------------- catch-up

class TestCatchUp(unittest.TestCase):

    def preparar(self, inicio_ultimo):
        """Servidor con ancla hace 26 h cada 6 h: ultimo disparo hace ~2 h."""
        store = StoreFalso()
        ahora = datetime.now()
        store.servidores = [
            {"id": 1, "activo": 1,
             "prog": prog_horas(ahora - timedelta(hours=26))}]
        if inicio_ultimo is not None:
            store.ultimos[1] = {"id": 7, "inicio": epoch(inicio_ultimo)}
        esc = EscanerFalso()
        return store, esc, Planificador(store, esc)

    def test_disparo_perdido_recupera_una_vez(self):
        # ultimo escaneo hace 10 h, muy anterior al disparo de hace ~2 h
        store, esc, plan = self.preparar(datetime.now() - timedelta(hours=10))
        plan._vuelta()
        self.assertTrue(esperar(lambda: esc.llamadas == [(1, "recuperado")]))
        self.assertTrue(esperar(lambda: not plan.estado()[1]["corriendo"]))
        # aunque vuelva a "ver" el servidor como nuevo (pausa y reanuda),
        # el mismo disparo perdido no se recupera dos veces
        plan._prog_visto.pop(1)
        plan._vuelta()
        self.assertEqual(plan._cola, [])
        self.assertNotIn(1, plan._corriendo)
        self.assertEqual(esc.llamadas, [(1, "recuperado")])

    def test_disparo_cubierto_no_recupera(self):
        # ultimo escaneo hace 30 min: posterior al disparo de hace ~2 h
        store, esc, plan = self.preparar(datetime.now() -
                                         timedelta(minutes=30))
        plan._vuelta()
        self.assertEqual(plan._cola, [])
        self.assertNotIn(1, plan._corriendo)
        self.assertEqual(esc.llamadas, [])
        # y el proximo queda calculado hacia el futuro
        self.assertGreater(plan.estado()[1]["proximo"],
                           epoch(datetime.now()))

    def test_sin_escaneos_previos_recupera(self):
        # servidor que nunca se ha escaneado y con el ancla ya vencida
        store, esc, plan = self.preparar(None)
        plan._vuelta()
        self.assertTrue(esperar(lambda: esc.llamadas == [(1, "recuperado")]))

    def test_pausado_ni_dispara_ni_recupera(self):
        store, esc, plan = self.preparar(None)
        store.servidores[0]["activo"] = 0
        plan._vuelta()
        self.assertEqual(esc.llamadas, [])
        self.assertIsNone(plan.estado()[1]["proximo"])


# --------------------------------------------------------------- cola e hilos

class TestCola(unittest.TestCase):

    def preparar(self, n=1):
        """n servidores activos con el primer disparo aun lejos (manana)."""
        store = StoreFalso()
        prog = prog_horas(datetime.now() + timedelta(days=1))
        store.servidores = [{"id": i, "activo": 1, "prog": dict(prog)}
                            for i in range(1, n + 1)]
        esc = EscanerFalso()
        return store, esc, Planificador(store, esc)

    def test_ejecutar_ahora(self):
        store, esc, plan = self.preparar()
        plan.ejecutar_ahora(1)
        self.assertTrue(esperar(lambda: esc.llamadas == [(1, "manual")]))
        self.assertTrue(esperar(lambda: not plan.estado()[1]["corriendo"]))

    def test_disparo_programado(self):
        # primera vuelta: solo toma nota del proximo; cuando el reloj lo pasa
        # (aqui lo adelantamos a mano) encola con motivo 'programado'
        store, esc, plan = self.preparar()
        plan._vuelta()
        self.assertEqual(esc.llamadas, [])
        plan._proximos[1] = datetime.now() - timedelta(seconds=1)
        plan._vuelta()
        self.assertTrue(esperar(lambda: esc.llamadas == [(1, "programado")]))

    def test_progreso_publicado(self):
        store, esc, plan = self.preparar()
        esc.bloqueo = threading.Event()
        plan.ejecutar_ahora(1)
        self.assertTrue(esperar(lambda: len(esc.llamadas) == 1))
        estado = plan.estado()[1]
        self.assertTrue(estado["corriendo"])
        self.assertEqual(estado["progreso"],
                         {"fase": "listando", "dirs": 3, "entradas": 42})
        esc.bloqueo.set()
        self.assertTrue(esperar(lambda: not plan.estado()[1]["corriendo"]))

    def _comprobar_progreso(self, publicar, esperado):
        """Lanza un escaneo que publica progreso con `publicar(progreso)` y
        comprueba lo que ve estado() mientras el escaneo sigue vivo."""
        store, _esc, _plan = self.preparar()
        bloqueo = threading.Event()

        def escaner(servidor_id, motivo, progreso=None):
            publicar(progreso)
            bloqueo.wait(5)

        plan = Planificador(store, escaner)
        try:
            plan.ejecutar_ahora(1)
            self.assertTrue(
                esperar(lambda: plan.estado()[1]["progreso"] == esperado),
                "progreso publicado: %r" % (plan.estado()[1]["progreso"],))
        finally:
            bloqueo.set()
        self.assertTrue(esperar(lambda: not plan.estado()[1]["corriendo"]))

    def test_progreso_como_dict(self):
        # forma real del escaner: progreso({"fase":..., "dirs":..., ...})
        self._comprobar_progreso(
            lambda p: p({"fase": "listando", "dirs": 7, "entradas": 99}),
            {"fase": "listando", "dirs": 7, "entradas": 99})
        # y respeta la fase que venga en el dict
        self._comprobar_progreso(
            lambda p: p({"fase": "guardando", "dirs": 1, "entradas": 2}),
            {"fase": "guardando", "dirs": 1, "entradas": 2})

    def test_progreso_como_dos_posicionales(self):
        # forma corta: progreso(dirs, entradas)
        self._comprobar_progreso(
            lambda p: p(3, 42),
            {"fase": "listando", "dirs": 3, "entradas": 42})

    def test_escaner_sin_parametro_progreso(self):
        # escaner_fn con la firma corta del contrato: (servidor_id, motivo)
        store, _esc, _plan = self.preparar()
        llamadas = []

        def escaner_corto(servidor_id, motivo):
            llamadas.append((servidor_id, motivo))

        plan = Planificador(store, escaner_corto)
        # la firma se mira una vez, al construir: nada de probar y cazar
        self.assertFalse(plan._con_progreso)
        plan.ejecutar_ahora(1)
        self.assertTrue(esperar(lambda: llamadas == [(1, "manual")]))

    def test_escaner_con_kwargs_recibe_progreso(self):
        store, _esc, _plan = self.preparar()
        vistos = []

        def escaner_flexible(servidor_id, motivo, **kw):
            vistos.append(sorted(kw))

        plan = Planificador(store, escaner_flexible)
        self.assertTrue(plan._con_progreso)
        plan.ejecutar_ahora(1)
        self.assertTrue(esperar(lambda: vistos == [["progreso"]]))

    def test_typeerror_del_escaneo_no_relanza(self):
        # Un TypeError salido de dentro del escaneo no es "firma corta": no
        # puede provocar una segunda conexion FTP ni una segunda fila.
        store, _esc, _plan = self.preparar()
        llamadas = []

        def escaner_roto(servidor_id, motivo, progreso=None):
            llamadas.append((servidor_id, motivo))
            raise TypeError("un fallo cualquiera dentro del escaneo")

        plan = Planificador(store, escaner_roto)
        plan.ejecutar_ahora(1)
        # cuando deja de constar como corriendo, ya no hay llamadas pendientes
        self.assertTrue(esperar(lambda: not plan.estado()[1]["corriendo"]))
        self.assertEqual(llamadas, [(1, "manual")])

    def test_hilo_que_no_arranca_reencola(self):
        # En el NAS threading.Thread.start() puede fallar ('can't start new
        # thread'): el hueco debe liberarse y el servidor volver a la cola.
        store, esc, plan = self.preparar()
        real = planificador_mod.threading
        planificador_mod.threading = _ThreadingRoto
        try:
            plan.ejecutar_ahora(1)
        finally:
            planificador_mod.threading = real
        self.assertNotIn(1, plan._corriendo)
        self.assertEqual(plan._cola, [(1, "manual")])
        estado = plan.estado()[1]
        self.assertFalse(estado["corriendo"])
        self.assertTrue(estado["en_cola"])
        # con hilos otra vez disponibles, el siguiente despacho lo ejecuta
        plan._despachar()
        self.assertTrue(esperar(lambda: esc.llamadas == [(1, "manual")]))

    def test_maximo_tres_y_fifo(self):
        store, esc, plan = self.preparar(5)
        esc.bloqueo = threading.Event()
        for sid in (1, 2, 3, 4, 5):
            plan.ejecutar_ahora(sid)
        # solo arrancan 3; los otros 2 esperan en la cola
        self.assertTrue(esperar(lambda: len(esc.llamadas) == 3))
        estado = plan.estado()
        self.assertEqual(sorted(s for s in estado if estado[s]["corriendo"]),
                         [1, 2, 3])
        self.assertEqual(sorted(s for s in estado if estado[s]["en_cola"]),
                         [4, 5])
        # nunca dos del mismo servidor: reencolar uno en danza no hace nada
        plan.ejecutar_ahora(1)
        plan.ejecutar_ahora(4)
        self.assertEqual(len(plan._cola), 2)
        # al soltar el bloqueo se vacia la cola en orden FIFO
        esc.bloqueo.set()
        self.assertTrue(esperar(lambda: len(esc.llamadas) == 5))
        self.assertEqual(sorted(esc.llamadas[:3]),
                         [(1, "manual"), (2, "manual"), (3, "manual")])
        self.assertEqual(sorted(esc.llamadas[3:]),
                         [(4, "manual"), (5, "manual")])
        self.assertTrue(esperar(
            lambda: not any(e["corriendo"] or e["en_cola"]
                            for e in plan.estado().values())))

    def test_arrancar_y_parar(self):
        store, esc, plan = self.preparar()
        plan.arrancar()
        self.assertTrue(plan._hilo.is_alive())
        plan.parar()
        self.assertIsNone(plan._hilo)


# ------------------------------------------------------------ estado() blindado

class TestEstadoRobusto(unittest.TestCase):
    """/api/estado es la vida entera del panel: no puede caerse en 500."""

    def plan_con(self, prog):
        store = StoreFalso()
        store.servidores = [{"id": 1, "activo": 1, "prog": prog}]
        return store, Planificador(store, EscanerFalso())

    def test_prog_imposible_no_tumba_estado(self):
        for prog in PROGS_IMPOSIBLES:
            _store, plan = self.plan_con(prog)
            plan._vuelta()                    # el hilo tampoco puede reventar
            estado = plan.estado()
            self.assertIn(1, estado)
            self.assertIsNone(estado[1]["proximo"], "prog: %r" % (prog,))

    def test_fecha_lejana_no_tumba_estado(self):
        # datetime valido pero quiza fuera del rango de mktime: epoch o None
        _store, plan = self.plan_con(
            dict(PROG_VIEJO, cada=999999999, unidad="minutos"))
        plan._vuelta()
        prox = plan.estado()[1]["proximo"]
        self.assertTrue(prox is None or isinstance(prox, int))

    def test_estado_nunca_propaga(self):
        # store que devuelve basura: estado() se traga el fallo y da un dict
        class StoreLoco(StoreFalso):
            def listar_servidores(self):
                return [None]

        plan = Planificador(StoreLoco(), EscanerFalso())
        self.assertEqual(plan.estado(), {})

    def test_estado_sin_store_devuelve_servidores_en_danza(self):
        # si el store se cae, al menos lo que corre o espera sigue saliendo
        class StoreCaido(StoreFalso):
            def listar_servidores(self):
                raise IOError("disco ocupado")

        store = StoreCaido()
        plan = Planificador(store, EscanerFalso())
        plan._encolar(9, "manual")
        estado = plan.estado()
        self.assertTrue(estado[9]["en_cola"])
        self.assertIsNone(estado[9]["proximo"])


if __name__ == "__main__":
    unittest.main()
