#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Planificador: hilo demonio que dispara los escaneos programados.

- La rejilla de disparos de cada servidor es `ancla + n*intervalo` (n >= 0).
  Para `meses` se suman meses de calendario conservando dia y hora del ancla,
  recortando al ultimo dia del mes cuando no exista (31-ene + 1 mes = 28-feb).
- `dias_semana` (0=lunes .. 6=domingo): un disparo que caiga en dia no
  marcado se SALTA (no se mueve al siguiente dia valido).
- El hilo da una vuelta cada 15 s y relee los servidores del store en cada
  una, asi los cambios de programacion desde el panel surten efecto sin
  reiniciar.
- Una programacion cuya aritmetica se sale de rango (cada=999999 semanas, un
  ancla con zona horaria, meses mas alla del anio 9999) es un prog invalido:
  `proximo_disparo` devuelve None y `estado()` sigue respondiendo. El panel
  entero cuelga de /api/estado y no puede caerse por esto.
- Cola FIFO, maximo 3 escaneos simultaneos y nunca dos del mismo servidor.
- Recuperacion (catch-up): al arrancar y al reprogramar, si el ultimo disparo
  de la rejilla quedo sin escaneo posterior, se dispara una sola vez con
  motivo 'recuperado'.
"""

import calendar
import inspect
import threading
import time
from datetime import datetime, timedelta

# retroceso del reloj a partir del cual se recalculan los disparos
SALTO_RELOJ = timedelta(minutes=1)
INTERVALO_BUCLE = 15      # segundos entre vueltas del hilo
MAX_CONCURRENTES = 3      # escaneos simultaneos como mucho
MAX_SALTOS = 5000         # tope de saltos buscando dia de semana valido

# Lo que puede reventar al hacer aritmetica con fechas absurdas ('cada'
# gigante, meses que se salen del anio 9999, anclas con zona horaria...).
# Una programacion imposible NO es un fallo: es un prog invalido -> None.
_ROTURAS_FECHA = (OverflowError, ValueError, TypeError, OSError)

# Duracion en segundos de las unidades de paso fijo ('meses' va aparte)
_SEGUNDOS = {
    "minutos": 60,
    "horas": 3600,
    "dias": 86400,
    "semanas": 7 * 86400,
}


# ------------------------------------------------------ calculo de la rejilla

def _leer_prog(prog):
    """Valida el JSON de programacion y lo descompone.

    Devuelve (cada, unidad, ancla, dias) o None si es invalido o si
    dias_semana esta vacio. Sin dias_semana se asumen todos los dias.
    """
    if not isinstance(prog, dict):
        return None
    try:
        cada = int(prog.get("cada"))
        unidad = prog.get("unidad")
        ancla = datetime.fromisoformat(str(prog.get("ancla")))
    except (TypeError, ValueError, OverflowError):
        return None
    if ancla.tzinfo is not None:
        # Aqui se trabaja en hora local naive (la de la maquina): un ancla con
        # zona horaria mezclada con datetime.now() reventaria al comparar.
        return None
    if cada < 1 or unidad not in ("minutos", "horas", "dias", "semanas",
                                  "meses"):
        return None
    dias = prog.get("dias_semana")
    if dias is None:
        dias = (0, 1, 2, 3, 4, 5, 6)
    try:
        dias = frozenset(int(d) for d in dias)
    except (TypeError, ValueError):
        return None
    if not dias:
        return None
    return cada, unidad, ancla, dias


def _sumar_meses(ancla, n):
    """ancla + n meses de calendario, recortando al ultimo dia si no existe."""
    meses = ancla.year * 12 + (ancla.month - 1) + n
    anio, mes = meses // 12, meses % 12 + 1
    dia = min(ancla.day, calendar.monthrange(anio, mes)[1])
    return ancla.replace(year=anio, month=mes, day=dia)


def proximo_disparo(prog, despues):
    """Primer punto de la rejilla estrictamente posterior a `despues` cuyo
    dia de semana este marcado.

    None si la programacion es invalida, si dias_semana esta vacio o si la
    rejilla no cae nunca en un dia marcado (p. ej. semanal anclada en lunes
    pidiendo solo sabados).

    El calculo va envuelto: un prog que el panel acepta pero cuya aritmetica
    se sale de rango (cada=999999 semanas, meses mas alla del anio 9999...)
    es un prog invalido, no una excepcion que tumbe /api/estado.
    """
    try:
        return _proximo_disparo_crudo(prog, despues)
    except _ROTURAS_FECHA:
        return None


def _proximo_disparo_crudo(prog, despues):
    """El calculo de verdad; puede reventar con fechas fuera de rango."""
    leido = _leer_prog(prog)
    if leido is None:
        return None
    cada, unidad, ancla, dias = leido

    if unidad == "meses":
        # De mes en mes esta bien: la estimacion inicial deja pocos saltos.
        i = 0
        if despues > ancla:
            meses = (despues.year - ancla.year) * 12 + \
                (despues.month - ancla.month)
            i = max(0, meses // cada - 1)
        for _ in range(MAX_SALTOS):
            cand = _sumar_meses(ancla, i * cada)
            if cand > despues and cand.weekday() in dias:
                return cand
            i += 1
        return None

    # Paso fijo: salto directo por aritmetica, nada de iterar minuto a minuto
    paso = timedelta(seconds=_SEGUNDOS[unidad] * cada)
    if despues < ancla:
        cand = ancla
    else:
        n = (despues - ancla) // paso + 1  # primer n con ancla+n*paso > despues
        cand = ancla + paso * n
    for _ in range(MAX_SALTOS):
        if cand.weekday() in dias:
            return cand
        # Dia no marcado: el resto de puntos de ese dia tampoco vale.
        # Saltar al primer punto de la rejilla del dia siguiente o posterior.
        manana = datetime(cand.year, cand.month, cand.day) + timedelta(days=1)
        n = (manana - ancla) // paso
        if ancla + paso * n < manana:
            n += 1
        cand = ancla + paso * n
    return None


def _ultimo_disparo(prog, antes):
    """Ultimo punto de la rejilla <= `antes` con dia de semana marcado.

    Lo usa la recuperacion para saber que disparo deberia haber ocurrido ya.
    None si no hay ninguno (ancla futura o programacion invalida) o si la
    aritmetica se sale de rango (mismo envoltorio que `proximo_disparo`).
    """
    try:
        return _ultimo_disparo_crudo(prog, antes)
    except _ROTURAS_FECHA:
        return None


def _ultimo_disparo_crudo(prog, antes):
    """El calculo de verdad; puede reventar con fechas fuera de rango."""
    leido = _leer_prog(prog)
    if leido is None:
        return None
    cada, unidad, ancla, dias = leido
    if ancla > antes:
        return None

    if unidad == "meses":
        meses = (antes.year - ancla.year) * 12 + (antes.month - ancla.month)
        i = max(0, meses // cada)
        while i >= 0 and _sumar_meses(ancla, i * cada) > antes:
            i -= 1
        for _ in range(MAX_SALTOS):
            if i < 0:
                return None
            cand = _sumar_meses(ancla, i * cada)
            if cand.weekday() in dias:
                return cand
            i -= 1
        return None

    paso = timedelta(seconds=_SEGUNDOS[unidad] * cada)
    n = (antes - ancla) // paso  # mayor n con ancla + n*paso <= antes
    cand = ancla + paso * n
    for _ in range(MAX_SALTOS):
        if n < 0:
            return None
        if cand.weekday() in dias:
            return cand
        # Dia no marcado: buscar el ultimo punto anterior al inicio de ese dia
        dia = datetime(cand.year, cand.month, cand.day)
        delta = dia - ancla
        if delta <= timedelta(0):
            return None
        n = delta // paso
        if ancla + paso * n >= dia:
            n -= 1
        cand = ancla + paso * n
    return None


def _a_epoch(dt):
    """datetime local naive -> epoch (int), o None si no cabe.

    `time.mktime` no admite cualquier anio (en Windows se queda en el 3000);
    una fecha desmadrada vale None, nunca una excepcion.
    """
    try:
        return int(time.mktime(dt.timetuple()))
    except (OverflowError, ValueError, OSError):
        return None


def _acepta_progreso(fn):
    """True si `fn` admite el parametro 'progreso'.

    Se mira UNA sola vez (al construir el planificador): si se probara a
    llamar y se cazara el TypeError, cualquier TypeError salido del escaneo
    de verdad pasaria por 'firma corta' y relanzaria el escaneo entero.
    Si no se puede inspeccionar (callable exotico), se asume que si.
    """
    try:
        firma = inspect.signature(fn)
    except (TypeError, ValueError):
        return True
    for p in firma.parameters.values():
        if p.kind == p.VAR_KEYWORD:
            return True
        if p.name == "progreso" and p.kind in (p.POSITIONAL_OR_KEYWORD,
                                               p.KEYWORD_ONLY):
            return True
    return False


# ----------------------------------------------------------------- el hilo

class Planificador(object):
    """Bucle demonio de 15 s que encola y lanza los escaneos."""

    def __init__(self, store, escaner_fn):
        # escaner_fn(servidor_id, motivo) o (servidor_id, motivo, progreso=fn)
        self.store = store
        self.escaner_fn = escaner_fn
        # La firma se mira aqui y no en cada escaneo (ver _acepta_progreso)
        self._con_progreso = _acepta_progreso(escaner_fn)
        self._lock = threading.Lock()
        self._parando = threading.Event()
        self._hilo = None
        self._cola = []          # [(servidor_id, motivo)] en orden FIFO
        self._corriendo = {}     # servidor_id -> {"motivo", "progreso"}
        self._proximos = {}      # servidor_id -> datetime del proximo disparo
        self._prog_visto = {}    # servidor_id -> prog de la ultima vuelta
        self._vuelta_ant = None  # hora de la ultima vuelta (reloj atrasado)
        self._recuperados = {}   # servidor_id -> epoch del disparo recuperado

    # ------------------------------------------------------------ ciclo vida
    def arrancar(self):
        """Arranca el hilo demonio (da la primera vuelta de inmediato)."""
        if self._hilo is not None and self._hilo.is_alive():
            return
        self._parando.clear()
        self._hilo = threading.Thread(
            target=self._bucle, name="planificador", daemon=True)
        self._hilo.start()
        print("planificador: en marcha (vuelta cada %d s)" % INTERVALO_BUCLE,
              flush=True)

    def parar(self):
        """Para el bucle; los escaneos en curso (hilos demonio) siguen."""
        self._parando.set()
        if self._hilo is not None:
            self._hilo.join(timeout=INTERVALO_BUCLE + 5)
            self._hilo = None

    def _bucle(self):
        while not self._parando.is_set():
            try:
                self._vuelta()
            except Exception as e:  # el planificador jamas tumba el proceso
                print("planificador: error en la vuelta: %s" % e, flush=True)
            self._parando.wait(INTERVALO_BUCLE)

    # -------------------------------------------------------------- interfaz
    def ejecutar_ahora(self, servidor_id):
        """Encola un escaneo manual del servidor y lo lanza si hay hueco."""
        encolado = self._encolar(servidor_id, "manual")
        self._despachar()
        return encolado

    def estado(self):
        """Estado por servidor para /api/estado.

        {servidor_id: {"proximo": epoch|None, "corriendo": bool,
                       "en_cola": bool, "progreso": dict|None}}
        `progreso` (solo con escaneo en curso) es el dict compartido que va
        publicando el escaner: {"fase": "listando", "dirs": 123,
        "entradas": 4567}.

        Pase lo que pase devuelve un dict: /api/estado es la vida entera del
        panel y no puede caerse en 500 por una programacion imposible.
        """
        try:
            return self._estado_crudo()
        except Exception as e:  # jamas propagar hacia server.py
            print("planificador: no se pudo componer el estado: %s" % e,
                  flush=True)
            return {}

    def _estado_crudo(self):
        """El estado de verdad (lo envuelve `estado`)."""
        with self._lock:
            en_cola = set(sid for sid, _m in self._cola)
            corriendo = dict((sid, dict(info.get("progreso") or {}))
                             for sid, info in self._corriendo.items())
            proximos = dict(self._proximos)
        try:
            servidores = self.store.listar_servidores()
        except Exception as e:
            print("planificador: no se pudieron leer los servidores: %s" % e,
                  flush=True)
            servidores = []
        ahora = datetime.now()
        res = {}
        for srv in servidores:
            sid = srv.get("id")
            prox = proximos.get(sid)
            if prox is None and srv.get("activo"):
                # aun sin vuelta del hilo (o rejilla agotada): calcular aqui
                prox = proximo_disparo(srv.get("prog") or {}, ahora)
            res[sid] = {
                "proximo": _a_epoch(prox) if prox is not None else None,
                "corriendo": sid in corriendo,
                "en_cola": sid in en_cola,
                "progreso": corriendo.get(sid),
            }
        for sid in en_cola | set(corriendo):
            if sid not in res:  # justo borrado del store pero aun en danza
                res[sid] = {"proximo": None, "corriendo": sid in corriendo,
                            "en_cola": sid in en_cola,
                            "progreso": corriendo.get(sid)}
        return res

    # ---------------------------------------------------------------- vuelta
    def _vuelta(self):
        """Una pasada: relee servidores, dispara lo vencido y despacha."""
        ahora = datetime.now()
        # Cambio a hora de invierno o correccion del reloj: los proximos ya
        # calculados quedarian lejos en el futuro. Solo minutos y horas: un
        # diario recalculado se repetiria.
        atrasado = (self._vuelta_ant is not None and
                    self._vuelta_ant - ahora > SALTO_RELOJ)
        self._vuelta_ant = ahora
        servidores = self.store.listar_servidores()
        vivos = set()
        for srv in servidores:
            sid = srv.get("id")
            vivos.add(sid)
            prog = srv.get("prog") or {}
            if not srv.get("activo"):
                # En pausa: sin proximo; al reanudar contara como nuevo
                self._prog_visto.pop(sid, None)
                with self._lock:
                    self._proximos.pop(sid, None)
                    self._cola = [(s, m) for s, m in self._cola
                                  if s != sid or m == "manual"]
                continue
            if atrasado and prog.get("unidad") in ("minutos", "horas"):
                with self._lock:
                    self._proximos[sid] = proximo_disparo(prog, ahora)
            if self._prog_visto.get(sid) != prog:
                # Servidor nuevo o reprogramado: catch-up y recalculo
                self._prog_visto[sid] = prog
                self._recuperar(sid, prog, ahora)
                with self._lock:
                    self._proximos[sid] = proximo_disparo(prog, ahora)
                continue
            prox = self._proximos.get(sid)
            if prox is not None and prox <= ahora:
                self._encolar(sid, "programado")
                with self._lock:
                    self._proximos[sid] = proximo_disparo(prog, ahora)
        # Olvidar los servidores borrados
        for sid in list(self._prog_visto):
            if sid not in vivos:
                self._prog_visto.pop(sid, None)
                self._recuperados.pop(sid, None)
                with self._lock:
                    self._proximos.pop(sid, None)
        self._despachar()

    def _recuperar(self, servidor_id, prog, ahora):
        """Catch-up: si el ultimo disparo de la rejilla quedo sin escaneo
        posterior, dispara una sola vez con motivo 'recuperado'."""
        disparo = _ultimo_disparo(prog, ahora)
        if disparo is None:
            return
        t = _a_epoch(disparo)
        if t is None:
            return  # fecha fuera de rango: no hay nada que recuperar
        if self._recuperados.get(servidor_id) == t:
            return  # este disparo perdido ya se recupero una vez
        try:
            ultimo = self.store.ultimo_escaneo(servidor_id)
        except Exception as e:
            print("planificador: sin ultimo escaneo del servidor %s: %s"
                  % (servidor_id, e), flush=True)
            return
        if ultimo is not None and (ultimo.get("inicio") or 0) >= t:
            # Un escaneo cortado por un reinicio no cubre el disparo, salvo
            # que ya fuera la recuperacion: si es el escaneo lo que tumba el
            # programa, repetirlo siempre seria un bucle de reinicios.
            cortado = (ultimo.get("error") or "").startswith("interrumpido:")
            if not cortado or ultimo.get("motivo") == "recuperado":
                return  # ya hubo un escaneo posterior al disparo
        self._recuperados[servidor_id] = t
        if self._encolar(servidor_id, "recuperado"):
            print("planificador: servidor %s con disparo perdido, se recupera"
                  % servidor_id, flush=True)

    # ------------------------------------------------------- cola y escaneos
    def _encolar(self, servidor_id, motivo):
        """Mete el servidor en la cola FIFO. Nada de duplicados: si ya corre
        o ya espera, no se encola otra vez. True si quedo encolado."""
        with self._lock:
            if servidor_id in self._corriendo:
                return False
            for sid, _m in self._cola:
                if sid == servidor_id:
                    return False
            self._cola.append((servidor_id, motivo))
        return True

    def _despachar(self):
        """Lanza escaneos de la cola mientras haya hueco (max 3)."""
        while True:
            with self._lock:
                if len(self._corriendo) >= MAX_CONCURRENTES or not self._cola:
                    return
                servidor_id, motivo = self._cola.pop(0)
                if servidor_id in self._corriendo:
                    continue  # no deberia pasar: la cola no admite repetidos
                info = {"motivo": motivo,
                        "progreso": {"fase": "conectando",
                                     "dirs": 0, "entradas": 0}}
                self._corriendo[servidor_id] = info
            hilo = threading.Thread(
                target=self._trabajador, args=(servidor_id, motivo, info),
                name="escaneo-%s" % servidor_id, daemon=True)
            try:
                hilo.start()
            except Exception as e:
                # El NAS puede quedarse sin hilos ('can't start new thread'):
                # devolver el servidor a la cabeza de la cola y liberar su
                # hueco, o ese servidor no se escanearia nunca mas.
                with self._lock:
                    self._corriendo.pop(servidor_id, None)
                    self._cola.insert(0, (servidor_id, motivo))
                print("planificador: no se pudo lanzar el escaneo del "
                      "servidor %s (%s); vuelve a la cola"
                      % (servidor_id, e), flush=True)
                return  # sin salir se entraria en un bucle cerrado

    def _trabajador(self, servidor_id, motivo, info):
        """Corre un escaneo en su propio hilo y publica su progreso."""

        def progreso(*a):
            """Publica el avance. Admite las dos formas: el dict del escaner
            (`progreso({"fase":..., "dirs":..., "entradas":...})`) y el par
            posicional `progreso(dirs, entradas)`."""
            if len(a) == 1 and isinstance(a[0], dict):
                info["progreso"] = dict(a[0])
            elif len(a) == 2:
                info["progreso"] = {"fase": "listando",
                                    "dirs": a[0], "entradas": a[1]}

        try:
            if self._con_progreso:
                self.escaner_fn(servidor_id, motivo, progreso=progreso)
            else:
                # escaner_fn con la firma corta, sin callback de progreso
                self.escaner_fn(servidor_id, motivo)
        except Exception as e:  # ultimo salvavidas: jamas tumbar el proceso
            print("planificador: escaneo del servidor %s fallido: %s"
                  % (servidor_id, e), flush=True)
        finally:
            with self._lock:
                self._corriendo.pop(servidor_id, None)
            self._despachar()  # el hueco libre tira de la cola
