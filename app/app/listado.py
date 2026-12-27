#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Parsers de listados FTP: MLSD y LIST (unix y dos).

Por qué existe: cada servidor FTP escupe el directorio de una forma distinta.
Los modernos hablan MLSD (facts máquina-legibles); los clásicos sueltan la
salida de `ls -l` (unix) o el listado estilo IIS/DOS. Aquí se normaliza todo a
la misma tupla y a la NamedTuple ``Entrada``.

Regla de oro de este módulo: **tolerancia total**. Una línea que no casa
devuelve ``None`` (el walk la cuenta como ignorada); nunca se lanza excepción.
Las fechas se dejan como texto normalizado ("YYYY-MM-DD HH:MM[:SS]" o solo
"YYYY-MM-DD"); las de MLSD son UTC del servidor y se guardan tal cual.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import NamedTuple


class Entrada(NamedTuple):
    ruta: str          # relativa a la raíz vigilada, sin '/' inicial
    tipo: str          # 'f' | 'd' | 'l'
    tam: int | None
    fecha: str | None  # "YYYY-MM-DD HH:MM[:SS]" o "YYYY-MM-DD"


# Meses en inglés (locale C, lo habitual) y algún abreviado en español por si
# el servidor está localizado. 'mar/may/jun/jul/sep' coinciden en ambos idiomas.
_MESES = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
    "ene": 1, "abr": 4, "ago": 8, "set": 9, "dic": 12,
}

# Línea estilo DOS/IIS: "MM-DD-YY[YY]  HH:MM[AM|PM]  <DIR>|tamaño  nombre".
# IGNORECASE porque hay servidores que emiten "<dir>" en minúsculas: sin eso la
# línea no casaba, el directorio se perdía y con él todo su subárbol.
_DOS = re.compile(
    r"^(\d{2})-(\d{2})-(\d{2,4})\s+"
    r"(\d{1,2}):(\d{2})\s*([AaPp][Mm])?\s+"
    r"(<DIR>|[\d.,]+)\s+"
    r"(.+)$", re.IGNORECASE)

# Cabecera de permisos unix (10 caracteres, con posible marca de ACL/xattr).
_PERMS = re.compile(r"^[dlbcpsD\-][\-rwxsStT]{9}[.+@]?$")
_HORA = re.compile(r"^\d{1,2}:\d{2}$")
_ANIO = re.compile(r"^\d{4}$")


# ----------------------------------------------------------------------- MLSD
def parsear_mlsd(nombre, facts):
    """Traduce una entrada MLSD (nombre + dict de facts) a (tipo, tam, fecha).

    Devuelve ``None`` para las entradas que hay que saltar (cdir, pdir, '.',
    '..'). ``type=file`` -> 'f', ``type=dir`` -> 'd'; los enlaces
    (``type=link`` o ``OS.unix=slink:...``) -> 'l'. ``modify`` se reformatea a
    "YYYY-MM-DD HH:MM:SS" (se guarda tal cual, es UTC del servidor).
    """
    if nombre in (".", ".."):
        return None
    # las claves de los facts vienen en minúsculas desde ftplib, pero se
    # normaliza igual por si nos las pasan a mano (tests).
    f = {}
    for clave, valor in facts.items():
        f[str(clave).lower()] = valor

    crudo = str(f.get("type", "") or "").strip()
    bajo = crudo.lower()
    if bajo in ("cdir", "pdir"):
        return None
    if bajo == "dir":
        tipo = "d"
    elif bajo == "file":
        tipo = "f"
    elif bajo == "link" or "slink" in bajo or "symlink" in bajo:
        tipo = "l"
    else:
        # sin type reconocible: se asume archivo (lo más inocuo)
        tipo = "f"

    tam = None
    for clave in ("size", "sizd"):
        valor = f.get(clave)
        if valor is not None and str(valor).strip().isdigit():
            tam = int(str(valor).strip())
            break

    fecha = _fecha_mlsd(f.get("modify"))
    return (tipo, tam, fecha)


def _fecha_mlsd(valor):
    """'YYYYMMDDHHMMSS[.frac]' -> 'YYYY-MM-DD HH:MM:SS'. Tolerante."""
    if not valor:
        return None
    s = str(valor).strip()
    if "." in s:                     # descartar la fracción de segundo
        s = s.split(".", 1)[0]
    if not s.isdigit():
        return None
    if len(s) >= 14:
        return "%s-%s-%s %s:%s:%s" % (
            s[0:4], s[4:6], s[6:8], s[8:10], s[10:12], s[12:14])
    if len(s) == 12:                 # sin segundos
        return "%s-%s-%s %s:%s" % (s[0:4], s[4:6], s[6:8], s[8:10], s[10:12])
    if len(s) == 8:                  # solo fecha
        return "%s-%s-%s" % (s[0:4], s[4:6], s[6:8])
    return None


# ----------------------------------------------------------------------- LIST
def parsear_linea_list(linea, ahora=None):
    """Parsea una línea de LIST (unix o dos) a (nombre, tipo, tam, fecha).

    Devuelve ``None`` para líneas que no son entradas de archivo: vacías,
    "total N", y las entradas '.' y '..'. `ahora` (datetime) sirve para
    resolver el año en las fechas unix sin año explícito; si es None se usa la
    hora local actual.
    """
    if linea is None:
        return None
    s = linea.strip()
    if not s:
        return None
    if s.lower().startswith("total "):
        return None

    # El formato DOS es muy determinado (empieza por dígitos): se prueba antes.
    m = _DOS.match(s)
    if m:
        return _parsear_dos(m)
    return _parsear_unix(s, ahora)


def _parsear_dos(m):
    mes = int(m.group(1))
    dia = int(m.group(2))
    anio = int(m.group(3))
    if anio < 100:                   # año de 2 dígitos
        anio += 2000 if anio < 70 else 1900
    hh = int(m.group(4))
    mm = int(m.group(5))
    ampm = m.group(6)
    if ampm:
        ampm = ampm.upper()
        if ampm == "PM" and hh != 12:
            hh += 12
        elif ampm == "AM" and hh == 12:
            hh = 0
    tercero = m.group(7)
    nombre = m.group(8).strip()
    if not nombre or nombre in (".", ".."):
        return None

    if tercero.upper() == "<DIR>":
        tipo, tam = "d", None
    else:
        tipo = "f"
        try:
            tam = int(tercero.replace(",", "").replace(".", ""))
        except ValueError:
            tam = None

    if _fecha_valida(anio, mes, dia) and 0 <= hh <= 23 and 0 <= mm <= 59:
        fecha = "%04d-%02d-%02d %02d:%02d" % (anio, mes, dia, hh, mm)
    else:
        fecha = None                 # fecha rara: se tolera dejándola vacía
    return (nombre, tipo, tam, fecha)


def _parsear_unix(s, ahora):
    # Se trabaja con posiciones de token para poder recortar el nombre exacto
    # (puede llevar espacios) del final de la línea original.
    piezas = list(re.finditer(r"\S+", s))
    if len(piezas) < 4:
        return None
    toks = [p.group() for p in piezas]
    if not _PERMS.match(toks[0]):
        return None
    tipo = "d" if toks[0][0] == "d" else ("l" if toks[0][0] == "l" else "f")

    # Se busca el trío mes/día/(hora|año) de izquierda a derecha. Un falso
    # positivo (p.ej. un dueño llamado "Jan") se auto-descarta porque el día o
    # el campo hora/año no validan.
    for i in range(1, len(toks) - 2):
        mes = _MESES.get(toks[i][:3].lower())
        if mes is None:
            continue
        dia_tok, hora_tok = toks[i + 1], toks[i + 2]
        if not dia_tok.isdigit():
            continue
        dia = int(dia_tok)
        if not (1 <= dia <= 31):
            continue
        if _HORA.match(hora_tok):
            anio, hora = None, hora_tok
        elif _ANIO.match(hora_tok):
            anio, hora = int(hora_tok), None
        else:
            continue

        tam = int(toks[i - 1]) if (i >= 2 and toks[i - 1].isdigit()) else None
        nombre = s[piezas[i + 2].end():].strip()
        if not nombre:
            continue
        if tipo == "l" and " -> " in nombre:    # enlace: solo la parte izquierda
            nombre = nombre.split(" -> ", 1)[0].strip()
        if nombre in (".", ".."):
            return None
        fecha = _fecha_unix(mes, dia, hora, anio, ahora)
        return (nombre, tipo, tam, fecha)
    return None


def _fecha_unix(mes, dia, hora, anio, ahora):
    """Resuelve la fecha unix a texto normalizado.

    Con año explícito ("Mmm dd  yyyy") se devuelve solo la fecha. Con hora
    ("Mmm dd HH:MM") se deduce el año: el actual, salvo que la fecha quede a
    más de un día en el futuro respecto a `ahora`, en cuyo caso es el anterior.
    """
    if ahora is None:
        ahora = datetime.now()

    if anio is not None:
        if not _fecha_valida(anio, mes, dia):
            return None
        return "%04d-%02d-%02d" % (anio, mes, dia)

    hh = int(hora[:hora.index(":")])
    mm = int(hora[hora.index(":") + 1:])
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None

    anio_c = ahora.year
    cand = _construir(anio_c, mes, dia, hh, mm)
    if cand is None:
        # p.ej. 29-feb en un año no bisiesto: probar el año anterior
        anio_c -= 1
        cand = _construir(anio_c, mes, dia, hh, mm)
        if cand is None:
            return None
    elif cand - ahora > timedelta(days=1):
        anio_c -= 1
    return "%04d-%02d-%02d %02d:%02d" % (anio_c, mes, dia, hh, mm)


def _fecha_valida(anio, mes, dia):
    try:
        datetime(anio, mes, dia)
        return True
    except ValueError:
        return False


def _construir(anio, mes, dia, hh, mm):
    try:
        return datetime(anio, mes, dia, hh, mm)
    except ValueError:
        return None
