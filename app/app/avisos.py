#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Avisos de ftpstalker: reglas, redacción y disparo tras cada escaneo.

El envío (vías, ritmos, reintentos, campana) vive en la librería copiada en
``app/_vendor/notificaciones``, que no se edita. Aquí solo se decide si toca
avisar, a quién y con qué texto. La librería se importa dentro de ``__init__``
porque exige Python 3.12 y el resto del programa funciona desde 3.8.
"""

from __future__ import annotations

import bisect
import calendar
import copy
import datetime
import fnmatch
import ipaddress
import json
import os
import re
import sys
import threading
import time
import urllib.parse

from .cifrado import ErrorCifrado


class ReglaInvalida(ValueError):
    """Regla de aviso que no cumple el contrato."""


TIPOS = ("N", "B", "M")
CLASES = ("cambios", "averia")
MODOS = ("general", "propio", "silencio")
NIVELES = ("urgent", "normal", "info")
PRIORIDAD_NIVEL = {"urgent": 0, "normal": 1, "info": 2}
MAX_PATRON = 500
MAX_NOMBRE = 80
DIAS_ENSAYO = 30
MAX_ESCANEOS_ENSAYO = 100
MAX_CAMBIOS_ENSAYO = 5000

_DF = datetime.datetime

_FABRICA = [
    {
        "id": 1,
        "nombre": "Cambios en cualquier servidor",
        "activa": True,
        "clase": "cambios",
        "todos": True,
        "servidores": [],
        "tipos": ["N", "B", "M"],
        "incluye": "",
        "excluye": "",
        "carpeta": "",
        "minimo": 1,
        "fallos": 2,
        "nivel": "normal",
    },
    {
        "id": 2,
        "nombre": "Un servidor deja de responder",
        "activa": True,
        "clase": "averia",
        "todos": True,
        "servidores": [],
        "tipos": ["N", "B", "M"],
        "incluye": "",
        "excluye": "",
        "carpeta": "",
        "minimo": 1,
        "fallos": 2,
        "nivel": "urgent",
    },
]


def _entero_en_rango(valor, campo, minimo, maximo, defecto):
    if valor is None:
        valor = defecto
    if isinstance(valor, bool) or not isinstance(valor, int):
        raise ReglaInvalida("«%s» debe ser un número entero." % campo)
    if valor < minimo or valor > maximo:
        raise ReglaInvalida(
            "«%s» tiene que estar entre %d y %d." % (campo, minimo, maximo))
    return valor


def _booleano(valor, campo, defecto):
    if valor is None:
        valor = defecto
    if not isinstance(valor, bool):
        raise ReglaInvalida("«%s» debe ser verdadero o falso." % campo)
    return valor


def validar_regla(datos, ids_servidores):
    """Normaliza una regla; los campos ausentes toman su valor por defecto."""
    if not isinstance(datos, dict):
        raise ReglaInvalida("Los datos de la regla deben ser un objeto.")

    nombre = datos.get("nombre")
    if not isinstance(nombre, str):
        raise ReglaInvalida("El nombre es obligatorio.")
    nombre = nombre.strip()
    if not nombre:
        raise ReglaInvalida("El nombre es obligatorio.")
    if len(nombre) > MAX_NOMBRE:
        raise ReglaInvalida(
            "El nombre no puede superar %d caracteres." % MAX_NOMBRE)

    ident = datos.get("id", 0)
    if isinstance(ident, bool) or not isinstance(ident, int) or ident < 0:
        raise ReglaInvalida("El id de la regla no es válido.")

    activa = _booleano(datos.get("activa"), "activa", True)

    clase = datos.get("clase", "cambios")
    if not isinstance(clase, str) or clase not in CLASES:
        raise ReglaInvalida(
            "La clase debe ser «cambios» o «averia».")

    todos = _booleano(datos.get("todos"), "todos", True)

    crudos_servidores = datos.get("servidores", [])
    if not isinstance(crudos_servidores, list):
        raise ReglaInvalida("«servidores» debe ser una lista de números.")
    permitidos = set(ids_servidores or ())
    servidores = []
    for sid in crudos_servidores:
        if isinstance(sid, bool) or not isinstance(sid, int):
            raise ReglaInvalida(
                "«servidores» debe ser una lista de números.")
        if sid not in permitidos:
            raise ReglaInvalida("El servidor %s no existe." % sid)
        if sid not in servidores:
            servidores.append(sid)
    if not todos and not servidores:
        raise ReglaInvalida("Elige al menos un servidor")

    crudos_tipos = datos.get("tipos", list(TIPOS))
    if not isinstance(crudos_tipos, list) or not crudos_tipos:
        raise ReglaInvalida(
            "«tipos» debe ser una lista no vacía con N, B o M.")
    elegidos = set()
    for tipo in crudos_tipos:
        if not isinstance(tipo, str) or tipo not in TIPOS:
            raise ReglaInvalida(
                "«tipos» debe ser una lista no vacía con N, B o M.")
        elegidos.add(tipo)
    tipos = [t for t in TIPOS if t in elegidos]

    incluye = datos.get("incluye", "")
    excluye = datos.get("excluye", "")
    for campo, valor in (("incluye", incluye), ("excluye", excluye)):
        if not isinstance(valor, str):
            raise ReglaInvalida("«%s» debe ser texto." % campo)
        if len(valor) > MAX_PATRON:
            raise ReglaInvalida(
                "«%s» no puede superar %d caracteres." % (campo, MAX_PATRON))

    carpeta = datos.get("carpeta", "")
    if not isinstance(carpeta, str):
        raise ReglaInvalida("«carpeta» debe ser texto.")
    carpeta = carpeta.strip().strip("/")

    minimo = _entero_en_rango(
        datos.get("minimo"), "minimo", 1, 100000, 1)
    fallos = _entero_en_rango(
        datos.get("fallos"), "fallos", 1, 50, 2)

    nivel = datos.get("nivel", "normal")
    if not isinstance(nivel, str) or nivel not in NIVELES:
        raise ReglaInvalida(
            "El nivel debe ser «urgent», «normal» o «info».")

    return {
        "id": ident,
        "nombre": nombre,
        "activa": activa,
        "clase": clase,
        "todos": todos,
        "servidores": servidores,
        "tipos": tipos,
        "incluye": incluye,
        "excluye": excluye,
        "carpeta": carpeta,
        "minimo": minimo,
        "fallos": fallos,
        "nivel": nivel,
    }


def _patrones(texto):
    return [p.strip() for p in re.split(r"[,\r\n]+", texto or "")
            if p.strip()]


def _coincide_patron(patron, nombre, ruta):
    patron_cf = patron.casefold()
    nombre_cf = nombre.casefold()
    ruta_cf = ruta.casefold()
    if any(c in patron_cf for c in "*?["):
        return (fnmatch.fnmatchcase(nombre_cf, patron_cf) or
                fnmatch.fnmatchcase(ruta_cf, patron_cf))
    return patron_cf in ruta_cf


def encaja(regla, cambio):
    """True si el cambio entra en la regla (tipo, carpeta y patrones)."""
    tipo = cambio.get("tipo")
    if tipo not in (regla.get("tipos") or TIPOS):
        return False

    ruta = cambio.get("ruta") or ""
    carpeta = (regla.get("carpeta") or "").strip().strip("/")
    if carpeta and ruta != carpeta and not ruta.startswith(carpeta + "/"):
        return False

    nombre = cambio.get("nombre")
    if nombre is None:
        nombre = ruta.rsplit("/", 1)[-1]

    incluye = _patrones(regla.get("incluye"))
    if incluye and not any(_coincide_patron(p, nombre, ruta)
                           for p in incluye):
        return False
    excluye = _patrones(regla.get("excluye"))
    if any(_coincide_patron(p, nombre, ruta) for p in excluye):
        return False
    return True


def _miles(n):
    return "{:,}".format(int(n)).replace(",", ".")


def _tamano(valor):
    """Tamaño legible en base 1024 con coma decimal; None si no se conoce."""
    if valor is None:
        return None
    try:
        n = float(valor)
    except (TypeError, ValueError):
        return None
    if n < 0:
        n = 0.0
    unidades = ("B", "KB", "MB", "GB", "TB")
    indice = 0
    while n >= 1024.0 and indice < len(unidades) - 1:
        n /= 1024.0
        indice += 1
    # 1.048.575 B redondea a 1024,0 KB: se enseña como 1,0 MB
    if indice < len(unidades) - 1 and round(n, 1) >= 1024.0:
        n /= 1024.0
        indice += 1
    if indice == 0:
        return "%d B" % int(round(n))
    texto = ("%.1f" % n).replace(".", ",")
    return "%s %s" % (texto, unidades[indice])


def _ruta_linea(cambio):
    ruta = cambio.get("ruta") or ""
    if cambio.get("es_dir"):
        ruta = ruta.rstrip("/") + "/"
    return ruta


def redactar(nombre_servidor, cambios):
    """(título, cuerpo) de un aviso de cambios; O(n log n)."""
    cambios = list(cambios or ())
    cuenta_n = sum(1 for c in cambios if c.get("tipo") == "N")
    cuenta_b = sum(1 for c in cambios if c.get("tipo") == "B")
    cuenta_m = sum(1 for c in cambios if c.get("tipo") == "M")
    partes = []
    if cuenta_n:
        partes.append("%s %s" % (
            _miles(cuenta_n), "nuevo" if cuenta_n == 1 else "nuevos"))
    if cuenta_b:
        partes.append("%s %s" % (
            _miles(cuenta_b), "borrado" if cuenta_b == 1 else "borrados"))
    if cuenta_m:
        partes.append("%s %s" % (
            _miles(cuenta_m), "modificado" if cuenta_m == 1 else "modificados"))
    titulo = ("%s: %s" % (nombre_servidor, ", ".join(partes))
              if partes else str(nombre_servidor))

    orden = sorted(cambios, key=lambda c: (
        c.get("ruta") or "", c.get("tipo") or ""))
    rutas = [c.get("ruta") or "" for c in orden]
    n = len(orden)
    pref_n = [0] * (n + 1)
    pref_b = [0] * (n + 1)
    for i, c in enumerate(orden):
        pref_n[i + 1] = pref_n[i] + (1 if c.get("tipo") == "N" else 0)
        pref_b[i + 1] = pref_b[i] + (1 if c.get("tipo") == "B" else 0)

    lineas = []
    consumido = [False] * n
    maximo = "\U0010ffff"
    for i, c in enumerate(orden):
        if consumido[i]:
            continue
        tipo = c.get("tipo")
        ruta = c.get("ruta") or ""
        es_dir = bool(c.get("es_dir"))
        if es_dir and tipo in ("N", "B"):
            prefijo = ruta + "/"
            lo = bisect.bisect_left(rutas, prefijo)
            hi = bisect.bisect_left(rutas, prefijo + maximo)
            pref = pref_n if tipo == "N" else pref_b
            dentro = pref[hi] - pref[lo]
            if dentro > 0:
                signo = "+" if tipo == "N" else "−"
                lineas.append("%s %s (carpeta, %s dentro)" % (
                    signo, _ruta_linea(c), _miles(dentro)))
                for j in range(lo, hi):
                    if orden[j].get("tipo") == tipo:
                        consumido[j] = True
                consumido[i] = True
                continue

        signo = {"N": "+", "B": "−", "M": "~"}.get(tipo, "?")
        if tipo == "N":
            tam = _tamano(c.get("tam_despues"))
            sufijo = " (%s)" % tam if tam else ""
        elif tipo == "B":
            tam = _tamano(c.get("tam_antes"))
            sufijo = " (%s)" % tam if tam else ""
        elif tipo == "M":
            antes = _tamano(c.get("tam_antes"))
            despues = _tamano(c.get("tam_despues"))
            if antes is not None and despues is not None:
                if antes == despues:
                    sufijo = " (%s)" % antes
                else:
                    sufijo = " (%s → %s)" % (antes, despues)
            elif antes is not None:
                sufijo = " (%s)" % antes
            elif despues is not None:
                sufijo = " (%s)" % despues
            else:
                sufijo = ""
        else:
            sufijo = ""
        lineas.append("%s %s%s" % (signo, _ruta_linea(c), sufijo))

    if len(lineas) > 10:
        cuerpo = "\n".join(lineas[:10] +
                           ["…y %s más" % _miles(len(lineas) - 10)])
    else:
        cuerpo = "\n".join(lineas)
    return titulo, cuerpo


def _duracion(segundos):
    segundos = max(0, int(segundos))
    if segundos < 60:
        return "%d segundo%s" % (segundos, "" if segundos == 1 else "s")
    if segundos < 3600:
        n = segundos // 60
        return "%d minuto%s" % (n, "" if n == 1 else "s")
    if segundos < 86400:
        n = segundos // 3600
        return "%d hora%s" % (n, "" if n == 1 else "s")
    n = segundos // 86400
    return "%d día%s" % (n, "" if n == 1 else "s")


def _momento(fila):
    """Cuándo acabó un escaneo; si no consta, cuándo empezó."""
    return fila["fin"] if fila.get("fin") is not None else fila.get("inicio")


def _titulo_averia(nombre, n):
    if n == 1:
        return "%s no responde" % nombre
    return "%s: %d escaneos fallidos seguidos" % (nombre, n)


def _cuerpo_vuelta(n, desde, hasta):
    segundos = 0
    if desde is not None and hasta is not None:
        segundos = int(hasta) - int(desde)
    veces = "1 vez seguida" if n == 1 else "%d veces seguidas" % n
    return "Falló %s, desde hace %s." % (veces, _duracion(segundos))


class HoraLocal(datetime.tzinfo):
    """Zona local del sistema con horario de verano, sin zoneinfo."""

    @staticmethod
    def _offset_en(ts):
        lt = time.localtime(ts)
        pared = calendar.timegm((lt.tm_year, lt.tm_mon, lt.tm_mday,
                                 lt.tm_hour, lt.tm_min, lt.tm_sec, 0, 0, 0))
        return int(round(pared - ts))

    def _candidatos(self, dt):
        campos = (dt.year, dt.month, dt.day,
                  dt.hour, dt.minute, dt.second)
        utc_pared = calendar.timegm(campos + (0, 0, 0))
        offsets = []
        for isdst in (0, 1):
            try:
                ts = time.mktime(campos + (-1, -1, isdst))
            except (OverflowError, OSError, ValueError):
                continue
            lt = time.localtime(ts)
            if (lt.tm_year, lt.tm_mon, lt.tm_mday,
                    lt.tm_hour, lt.tm_min, lt.tm_sec) == campos:
                off = int(round(utc_pared - ts))
                if off not in offsets:
                    offsets.append(off)
        offsets.sort()
        return offsets

    def _offset(self, dt):
        offsets = self._candidatos(dt)
        if offsets:
            if len(offsets) > 1:
                return offsets[-1] if getattr(dt, "fold", 0) == 0 \
                    else offsets[0]
            return offsets[0]
        campos = (dt.year, dt.month, dt.day,
                  dt.hour, dt.minute, dt.second)
        try:
            ts = time.mktime(campos + (-1, -1, -1))
        except (OverflowError, OSError, ValueError):
            return 0
        antes = self._offset_en(ts - 86400)
        despues = self._offset_en(ts + 86400)
        if antes == despues:
            antes = self._offset_en(ts - 3600)
            despues = self._offset_en(ts + 3600)
        return antes if getattr(dt, "fold", 0) == 0 else despues

    def utcoffset(self, dt):
        if dt is None:
            return None
        return datetime.timedelta(seconds=self._offset(dt))

    def dst(self, dt):
        if dt is None:
            return None
        estandar = -int(time.timezone)
        diferencia = self._offset(dt) - estandar
        if diferencia == 0:
            return datetime.timedelta(0)
        return datetime.timedelta(seconds=diferencia)

    def tzname(self, dt):
        if dt is None:
            return time.tzname[0] if time.tzname else "local"
        if self.dst(dt):
            return time.tzname[1] if len(time.tzname) > 1 else time.tzname[0]
        return time.tzname[0] if time.tzname else "local"

    def fromutc(self, dt):
        if dt.tzinfo is not self:
            raise ValueError("fromutc: dt.tzinfo no es esta zona")
        ts = calendar.timegm((dt.year, dt.month, dt.day,
                              dt.hour, dt.minute, dt.second, 0, 0, 0))
        lt = time.localtime(ts)
        local = _DF(lt.tm_year, lt.tm_mon, lt.tm_mday,
                    lt.tm_hour, lt.tm_min, lt.tm_sec, dt.microsecond)
        offsets = self._candidatos(local)
        fold = 0
        if len(offsets) > 1 and self._offset_en(ts) == offsets[0]:
            fold = 1
        return local.replace(tzinfo=self, fold=fold)


class _AdaptadorCifrador(object):
    """Adapta app.cifrado.Cifrador al protocolo encrypt/decrypt de la librería."""

    def __init__(self, cifrador):
        self._cifrador = cifrador

    def encrypt(self, text, context):
        return self._cifrador.cifrar(text, context)

    def decrypt(self, value, context):
        return self._cifrador.descifrar(value, context)


class Avisos(object):
    """Reglas de aviso del usuario y puente con la librería de envío."""

    def __init__(self, store, datadir, cifrador=None, crear_notifier=None,
                 apagado=""):
        self.store = store
        self.datadir = datadir
        self._lock = threading.RLock()
        self._notifier = None
        self._handle = None
        self.disponible = False
        self.motivo = ""

        if apagado:
            self.motivo = apagado
            return

        if sys.version_info < (3, 12):
            self.motivo = (
                "Las notificaciones necesitan Python 3.12 o más nuevo; "
                "este servidor tiene %d.%d. El resto del programa funciona "
                "igual." % (sys.version_info[0], sys.version_info[1]))
            return

        try:
            from ._vendor.notificaciones import Notifier, handle
            ruta = os.path.join(datadir, "notificaciones.db")
            url_panel = (store.ajuste("avisos_url_panel", "") or "").strip()

            def _evento(nivel, texto):
                print("avisos: [%s] %s" % (nivel, texto), flush=True)

            opciones = {
                "app_name": "ftpstalker",
                "tz": HoraLocal(),
                "app_url": url_panel or None,
                "on_event": _evento,
            }
            if cifrador is not None:
                if not (callable(getattr(cifrador, "cifrar", None)) and
                        callable(getattr(cifrador, "descifrar", None))):
                    raise TypeError(
                        "el cifrador de avisos no tiene cifrar/descifrar")
                opciones["cipher"] = _AdaptadorCifrador(cifrador)
            if crear_notifier is not None:
                self._notifier = crear_notifier(ruta, **opciones)
            else:
                self._notifier = Notifier(ruta, **opciones)
            if self._notifier is None:
                raise RuntimeError("no se pudo crear el notificador")
            self._handle = handle
            self.disponible = True
            self.motivo = ""
        except ErrorCifrado:
            self._notifier = None
            self._handle = None
            self.disponible = False
            self.motivo = (
                "No se puede descifrar la configuración de las notificaciones: "
                "falta la llave con la que se guardó. Recupera esa llave o "
                "borra notificaciones.db de la carpeta de datos, reinicia y "
                "configura las vías otra vez.")
        except Exception as exc:
            self._notifier = None
            self._handle = None
            self.disponible = False
            self.motivo = (
                "No se pudieron preparar las notificaciones: %s" % exc)

    # ------------------------------------------------------------- ciclo
    def arrancar(self):
        if not self.disponible or self._notifier is None:
            return
        self._notifier.start()

    def parar(self):
        if not self.disponible or self._notifier is None:
            return
        self._notifier.stop()

    def hay_via(self):
        if not self.disponible or self._notifier is None:
            return False
        return bool(self._notifier.is_active())

    def _url_panel(self):
        return (self.store.ajuste("avisos_url_panel", "") or "").strip()

    def _url_servidor(self, sid):
        base = self._url_panel()
        if not base:
            return None
        return "%s/#/srv/%s" % (base.rstrip("/"), sid)

    # -------------------------------------------------------- servidores
    def _regla_propia(self, sid, clase, datos=None, actual=None):
        """Regla fija de un servidor en modo propio, normalizada."""
        if actual is not None:
            base = copy.deepcopy(actual)
        else:
            base = copy.deepcopy(_FABRICA[0 if clase == "cambios" else 1])
        if datos is not None:
            if not isinstance(datos, dict):
                raise ReglaInvalida(
                    "Los datos de la regla deben ser un objeto.")
            for campo, valor in datos.items():
                if campo in ("id", "nombre", "clase", "todos", "servidores"):
                    continue
                base[campo] = valor
        base["id"] = 0
        base["nombre"] = "Avisos propios"
        base["clase"] = clase
        base["todos"] = False
        base["servidores"] = [sid]
        return validar_regla(base, [sid])

    def _entrada_base(self, sid):
        return {
            "modo": "general",
            "cambios": self._regla_propia(sid, "cambios"),
            "averia": self._regla_propia(sid, "averia"),
        }

    def _leer_servidores(self):
        with self._lock:
            crudo = self.store.ajuste("avisos_servidores", None)
            if crudo is None:
                return {}
            try:
                datos = json.loads(crudo)
                if not isinstance(datos, dict):
                    raise ValueError("no es un objeto")
            except (TypeError, ValueError) as exc:
                print("avisos: avisos_servidores guardados corruptos: %s"
                      % exc, flush=True)
                return {}
            resultado = {}
            for clave, valor in datos.items():
                try:
                    sid = int(clave)
                except (TypeError, ValueError):
                    print("avisos: clave corrupta en avisos_servidores: %r"
                          % (clave,), flush=True)
                    continue
                try:
                    if not isinstance(valor, dict):
                        raise ReglaInvalida("la entrada no es un objeto")
                    modo = valor.get("modo")
                    if modo not in MODOS:
                        raise ReglaInvalida("el modo no es valido")
                    if not isinstance(valor.get("cambios"), dict) or \
                            not isinstance(valor.get("averia"), dict):
                        raise ReglaInvalida("faltan reglas")
                    cambios = self._regla_propia(
                        sid, "cambios", valor["cambios"])
                    averia = self._regla_propia(
                        sid, "averia", valor["averia"])
                except ReglaInvalida as exc:
                    print("avisos: entrada de avisos_servidores corrupta "
                          "para %s: %s" % (clave, exc), flush=True)
                    continue
                resultado[str(sid)] = {
                    "modo": modo, "cambios": cambios, "averia": averia}
            return resultado

    def _escribir_servidores(self, entradas):
        self.store.poner_ajuste(
            "avisos_servidores", json.dumps(entradas, ensure_ascii=False))

    def _entrada_servidor(self, sid, entradas):
        entrada = entradas.get(str(sid))
        if entrada is None:
            return self._entrada_base(sid)
        return entrada

    def _normalizar_servidor(self, sid, datos, entradas, reglas):
        if not isinstance(datos, dict):
            raise ReglaInvalida("Los datos del servidor deben ser un objeto.")
        modo = datos.get("modo")
        if not isinstance(modo, str) or modo not in MODOS:
            raise ReglaInvalida(
                "El modo debe ser «general», «propio» o «silencio».")
        actual = self._entrada_servidor(sid, entradas)
        bloques = {}
        for clave in ("cambios", "averia"):
            if clave not in datos:
                bloques[clave] = None
                continue
            if not isinstance(datos[clave], dict):
                raise ReglaInvalida("«%s» debe ser un objeto." % clave)
            bloques[clave] = datos[clave]
        cambios = self._regla_propia(
            sid, "cambios", bloques["cambios"], actual["cambios"])
        averia = self._regla_propia(
            sid, "averia", bloques["averia"], actual["averia"])
        if modo == "propio" and not cambios["activa"] \
                and not averia["activa"]:
            nombrado = any(
                isinstance(r, dict) and r.get("activa")
                and not r.get("todos")
                and sid in (r.get("servidores") or [])
                for r in reglas)
            if not nombrado:
                raise ReglaInvalida(
                    "Enciende al menos un aviso o silencia el servidor.")
        return {"modo": modo, "cambios": cambios, "averia": averia}

    def _entrada_salida(self, srv, entrada):
        nombre = srv.get("nombre") or ("Servidor %s" % srv["id"])
        return {
            "id": srv["id"],
            "nombre": nombre,
            "modo": entrada["modo"],
            "cambios": copy.deepcopy(entrada["cambios"]),
            "averia": copy.deepcopy(entrada["averia"]),
        }

    def _reglas_activas(self, sid, reglas, entradas, entrada=None):
        """Reglas activas que de verdad valen a un servidor según su modo."""
        if entrada is None:
            entrada = self._entrada_servidor(sid, entradas)
        modo = entrada["modo"]
        if modo == "silencio":
            return []
        activas = []
        for regla in reglas:
            if not isinstance(regla, dict) or not regla.get("activa"):
                continue
            if regla.get("todos"):
                if modo == "general":
                    activas.append(regla)
            elif sid in (regla.get("servidores") or []):
                activas.append(regla)
        if modo == "propio":
            for clave in ("cambios", "averia"):
                propia = entrada.get(clave)
                if isinstance(propia, dict) and propia.get("activa"):
                    activas.append(propia)
        return activas

    def servidores(self):
        with self._lock:
            entradas = self._leer_servidores()
            salida = []
            for srv in self.store.listar_servidores():
                entrada = self._entrada_servidor(srv["id"], entradas)
                salida.append(self._entrada_salida(srv, entrada))
            return salida

    def poner_servidor(self, sid, datos):
        with self._lock:
            srv = self.store.servidor(sid)
            if srv is None:
                return None
            entradas = self._leer_servidores()
            reglas = self._leer_reglas()
            entrada = self._normalizar_servidor(sid, datos, entradas, reglas)
            entradas[str(sid)] = entrada
            self._escribir_servidores(entradas)
            return self._entrada_salida(srv, entrada)

    def ensayar_servidor(self, sid, datos):
        with self._lock:
            if self.store.servidor(sid) is None:
                return None
            entradas = self._leer_servidores()
            reglas = self._leer_reglas()
            entrada = self._normalizar_servidor(sid, datos, entradas, reglas)
            activas = self._reglas_activas(sid, reglas, entradas, entrada)
        # el histórico se recorre sin candado: /api/estado no debe esperar
        ensayos = [self._ensayar_regla(regla, [sid]) for regla in activas]
        ejemplos = [e["ejemplo"] for e in ensayos if e["ejemplo"] is not None]
        return {
            "dias": min([e["dias"] for e in ensayos] or [DIAS_ENSAYO]),
            "avisos": sum(e["avisos"] for e in ensayos),
            "ejemplo": max(ejemplos, key=lambda e: e["cuando"], default=None),
        }

    def estado(self):
        return {
            "disponible": self.disponible,
            "motivo": self.motivo,
            "activo": self.hay_via(),
            "url_panel": self._url_panel(),
            "reglas": self._leer_reglas(),
            "servidores": self.servidores(),
        }

    def activas_por_servidor(self):
        with self._lock:
            reglas = self._leer_reglas()
            entradas = self._leer_servidores()
            cuenta = {}
            for srv in self.store.listar_servidores():
                sid = srv["id"]
                cuenta[sid] = len(self._reglas_activas(
                    sid, reglas, entradas))
            return cuenta

    # ------------------------------------------------------------- reglas
    def _leer_reglas(self):
        with self._lock:
            crudo = self.store.ajuste("avisos_reglas", None)
            if crudo is None:
                return copy.deepcopy(_FABRICA)
            try:
                datos = json.loads(crudo)
                if not isinstance(datos, list) or \
                        not all(isinstance(r, dict) for r in datos):
                    raise ValueError("no es una lista de reglas")
            except (TypeError, ValueError) as exc:
                print("avisos: reglas guardadas corruptas: %s" % exc,
                      flush=True)
                return []
            return datos

    def _escribir_reglas(self, reglas):
        self.store.poner_ajuste(
            "avisos_reglas", json.dumps(reglas, ensure_ascii=False))

    def _ids_servidores(self):
        return [s["id"] for s in self.store.listar_servidores()]

    def crear(self, datos):
        with self._lock:
            regla = validar_regla(datos, self._ids_servidores())
            reglas = self._leer_reglas()
            crudo = self.store.ajuste("avisos_ultimo_id", "2")
            try:
                ultimo = int(crudo)
            except (TypeError, ValueError):
                print("avisos: el ajuste avisos_ultimo_id está corrupto "
                      "(%r); se sigue desde el mayor id en uso" % (crudo,),
                      flush=True)
                ultimo = 2
            if ultimo < 2:
                ultimo = 2
            for r in reglas:
                try:
                    rid = int(r.get("id"))
                except (TypeError, ValueError):
                    rid = 0
                if rid > ultimo:
                    ultimo = rid
            nuevo_id = ultimo + 1
            regla["id"] = nuevo_id
            reglas.append(regla)
            self._escribir_reglas(reglas)
            self.store.poner_ajuste("avisos_ultimo_id", str(nuevo_id))
            return dict(regla)

    def editar(self, ident, datos):
        with self._lock:
            reglas = self._leer_reglas()
            indice = None
            for i, regla in enumerate(reglas):
                if isinstance(regla, dict) and regla.get("id") == ident:
                    indice = i
                    break
            if indice is None:
                return None
            regla = validar_regla(datos, self._ids_servidores())
            regla["id"] = ident
            reglas[indice] = regla
            self._escribir_reglas(reglas)
            return dict(regla)

    def borrar(self, ident):
        with self._lock:
            reglas = self._leer_reglas()
            nuevas = [r for r in reglas
                      if not (isinstance(r, dict) and r.get("id") == ident)]
            if len(nuevas) == len(reglas):
                return False
            self._escribir_reglas(nuevas)
            return True

    def olvidar_servidor(self, sid):
        with self._lock:
            reglas = self._leer_reglas()
            cambio = False
            for regla in reglas:
                if not isinstance(regla, dict):
                    continue
                servidores = regla.get("servidores")
                if isinstance(servidores, list) and sid in servidores:
                    regla["servidores"] = [s for s in servidores if s != sid]
                    cambio = True
            if cambio:
                self._escribir_reglas(reglas)
            entradas = self._leer_servidores()
            clave = str(sid)
            if clave in entradas:
                del entradas[clave]
                self._escribir_servidores(entradas)

    # ---------------------------------------------------------------- url
    def poner_url(self, url):
        if url is None:
            url = ""
        if not isinstance(url, str):
            raise ReglaInvalida("La URL del panel debe ser texto.")
        url = url.strip()
        if url:
            try:
                partes = urllib.parse.urlsplit(url)
            except ValueError:
                raise ReglaInvalida(
                    "La URL del panel debe empezar por http:// o https://.")
            if partes.scheme.lower() not in ("http", "https") or \
                    not partes.netloc:
                raise ReglaInvalida(
                    "La URL del panel debe empezar por http:// o https://.")
        with self._lock:
            self._guardar_url(url)

    def _guardar_url(self, url):
        self.store.poner_ajuste("avisos_url_panel", url)
        if self._notifier is not None:
            # La librería solo admite la dirección al construirse, y rehacer el
            # Notifier cortaría envíos en curso. Lo vigila TestNotifierReal.
            self._notifier._app_url = url or None

    @staticmethod
    def _es_loopback(host):
        if not host:
            return True
        host = host.lower().rstrip(".")
        if host == "localhost" or host.endswith(".localhost"):
            return True
        try:
            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            return False

    def recordar_origen(self, origen):
        if not isinstance(origen, str):
            return
        origen = origen.strip()
        if not origen:
            return
        with self._lock:
            if self._url_panel():
                return
            try:
                partes = urllib.parse.urlsplit(origen)
            except ValueError:
                return
            if partes.scheme.lower() not in ("http", "https") or \
                    not partes.netloc:
                return
            if self._es_loopback(partes.hostname):
                return
            self._guardar_url(origen)

    # ------------------------------------------------------------ avisos
    def _avisar(self, titulo, cuerpo, nivel, url, kind, dedupe_key):
        if not self.disponible or self._notifier is None:
            return
        try:
            self._notifier.notify(
                titulo, cuerpo, level=nivel, url=url,
                kind=kind, dedupe_key=dedupe_key)
        except Exception as exc:
            print("avisos: no se pudo registrar el aviso: %s" % exc,
                  flush=True)

    def _nombre_servidor(self, sid):
        srv = self.store.servidor(sid)
        if srv is None:
            return None
        return srv.get("nombre") or ("Servidor %s" % sid)

    def tras_escaneo(self, fila):
        """Dispara los avisos de un escaneo; jamás lanza."""
        try:
            self._tras_escaneo(fila)
        except Exception as exc:
            print("avisos: fallo al procesar el escaneo: %s" % exc,
                  flush=True)

    def _tras_escaneo(self, fila):
        if not isinstance(fila, dict):
            return
        sid = fila.get("servidor_id")
        if sid is None:
            return
        if not self.disponible or self._notifier is None:
            return
        scan_id = fila.get("id")
        estado = fila.get("estado")
        nombre = self._nombre_servidor(sid)
        if nombre is None:
            return
        url = self._url_servidor(sid)

        if scan_id is not None and estado in ("ok", "primero", "error"):
            self._avisos_averia(fila, sid, scan_id, estado, nombre, url)

        if scan_id is not None and estado == "ok":
            self._avisos_cambios(fila, sid, scan_id, nombre, url)

    def _avisos_averia(self, fila, sid, scan_id, estado, nombre, url):
        reglas = self._reglas_activas(
            sid, self._leer_reglas(), self._leer_servidores())
        if estado == "error":
            error = fila.get("error") or ""
            if str(error).startswith("interrumpido:"):
                return
            racha = self.store.racha_errores(sid, scan_id)
            n = racha["n"]
            candidatas = [r for r in reglas
                          if isinstance(r, dict)
                          and r.get("clase") == "averia"
                          and r.get("fallos") == n]
            if not candidatas:
                return
            nivel = min((r.get("nivel", "normal") for r in candidatas),
                        key=lambda x: PRIORIDAD_NIVEL.get(x, 1))
            self._avisar(_titulo_averia(nombre, n), str(error), nivel, url,
                         "averia", "averia:%s" % scan_id)
            return

        # ok o primero: ¿vuelve de una racha de errores?
        racha = self.store.racha_errores(sid, scan_id - 1)
        n = racha["n"]
        if n <= 0:
            return
        candidatas = [r for r in reglas
                      if isinstance(r, dict)
                      and r.get("clase") == "averia"
                      and r.get("fallos") <= n]
        if not candidatas:
            return
        nivel = min((r.get("nivel", "normal") for r in candidatas),
                    key=lambda x: PRIORIDAD_NIVEL.get(x, 1))
        if nivel == "urgent":
            nivel = "normal"
        cuerpo = _cuerpo_vuelta(n, racha["desde"], _momento(fila))
        self._avisar("%s vuelve a funcionar" % nombre, cuerpo, nivel, url,
                     "averia", "vuelta:%s" % scan_id)

    def _avisos_cambios(self, fila, sid, scan_id, nombre, url):
        if ("nuevos" in fila or "borrados" in fila or "modificados" in fila):
            total = ((fila.get("nuevos") or 0) +
                     (fila.get("borrados") or 0) +
                     (fila.get("modificados") or 0))
            if total <= 0:
                return
        reglas = [r for r in self._reglas_activas(
            sid, self._leer_reglas(), self._leer_servidores())
            if isinstance(r, dict) and r.get("clase") == "cambios"]
        if not reglas:
            return
        reglas.sort(key=lambda r: (
            PRIORIDAD_NIVEL.get(r.get("nivel", "normal"), 1),
            r.get("id", 0)))
        cambios = self.store.cambios_de_escaneo(scan_id)
        if not cambios:
            return
        llevados = set()
        for regla in reglas:
            encajan = [c for c in cambios if encaja(regla, c)]
            if len(encajan) < int(regla.get("minimo", 1)):
                continue
            nuevos = [c for c in encajan if c.get("id") not in llevados]
            if not nuevos:
                continue
            for c in nuevos:
                llevados.add(c.get("id"))
            titulo, cuerpo = redactar(nombre, nuevos)
            self._avisar(titulo, cuerpo, regla.get("nivel", "normal"),
                         url, "cambios",
                         "cambios:%s:%s" % (scan_id, regla.get("id")))

    # ----------------------------------------------------------- ensayo
    def ensayar(self, datos):
        with self._lock:
            regla = validar_regla(datos, self._ids_servidores())
            entradas = self._leer_servidores()
            if regla["todos"]:
                ids = [
                    s["id"] for s in self.store.listar_servidores()
                    if self._entrada_servidor(s["id"], entradas)["modo"]
                    == "general"
                ]
            else:
                ids = [
                    sid for sid in regla["servidores"]
                    if self._entrada_servidor(sid, entradas)["modo"]
                    != "silencio"
                ]
        # el histórico se recorre sin candado: /api/estado no debe esperar
        return self._ensayar_regla(regla, ids)

    def _ensayar_regla(self, regla, ids):
        """Ensaya una regla ya validada sobre una lista de servidores."""
        ahora = int(time.time())
        dias = DIAS_ENSAYO
        desde = ahora - dias * 86400
        if not ids:
            return {"dias": dias, "avisos": 0, "ejemplo": None}
        nombres = dict((s["id"], s.get("nombre") or ("Servidor %s" % s["id"]))
                       for s in self.store.listar_servidores())
        avisos_total = 0
        ejemplo = None

        def apuntar(titulo, cuerpo, cuando):
            nonlocal avisos_total, ejemplo
            avisos_total += 1
            cuando = int(cuando or 0)
            if ejemplo is None or cuando > ejemplo["cuando"]:
                ejemplo = {"titulo": titulo, "cuerpo": cuerpo,
                           "cuando": cuando}

        if regla.get("clase") == "cambios":
            filas = self.store.escaneos_cambios_ensayo(
                ids, desde, limite=MAX_ESCANEOS_ENSAYO)
            if len(filas) == MAX_ESCANEOS_ENSAYO:
                # no se ha mirado el mes entero: se dice lo que sí se ha mirado
                segundos = ahora - int(_momento(filas[-1]))
                dias = min(dias, max(1, -(-segundos // 86400)))
            minimo = int(regla.get("minimo", 1))
            for fila in filas:
                cambios = self.store.cambios_de_escaneo(
                    fila["id"], limite=MAX_CAMBIOS_ENSAYO)
                encajan = [c for c in cambios if encaja(regla, c)]
                if len(encajan) < minimo:
                    continue
                nombre = nombres.get(fila["servidor_id"],
                                     "Servidor %s" % fila["servidor_id"])
                titulo, cuerpo = redactar(nombre, encajan)
                apuntar(titulo, cuerpo, _momento(fila))
        else:
            fallos = int(regla.get("fallos", 2))
            for sid in ids:
                self._ensayar_averias(
                    sid, nombres.get(sid, "Servidor %s" % sid),
                    fallos, desde, apuntar)

        return {"dias": dias, "avisos": avisos_total, "ejemplo": ejemplo}

    def _ensayar_averias(self, sid, nombre, fallos, desde, apuntar):
        """Recorre los escaneos de un servidor llevando la racha en la mano.

        Preguntar la racha a la base por cada escaneo sería cuadrático: un
        servidor caído un mes son miles de errores seguidos.
        """
        filas = sorted(self.store.escaneos_averia_ensayo([sid], desde),
                       key=lambda f: f["id"])
        if not filas:
            return
        # la avería pudo empezar antes de la ventana
        previa = self.store.racha_errores(sid, filas[0]["id"] - 1)
        n, inicio = previa["n"], previa["desde"]
        for fila in filas:
            cuando = _momento(fila)
            if fila["estado"] == "error":
                n += 1
                if n == 1:
                    inicio = fila["inicio"]
                if n == fallos:
                    apuntar(_titulo_averia(nombre, n),
                            str(fila.get("error") or ""), cuando)
                continue
            if n >= fallos:
                apuntar("%s vuelve a funcionar" % nombre,
                        _cuerpo_vuelta(n, inicio, cuando), cuando)
            n, inicio = 0, None

    # -------------------------------------------------------------- API
    def atender(self, metodo, camino, cuerpo):
        if not self.disponible or self._handle is None:
            return 503, {"error": self.motivo}
        try:
            return self._handle(self._notifier, metodo, camino, cuerpo)
        except Exception as exc:
            print("avisos: fallo en la API de notificaciones: %s" % exc,
                  flush=True)
            return 500, {"error": "error interno"}
