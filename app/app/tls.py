#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Configuracion TLS y HTTPS del panel, solo stdlib.

Dos formas excluyentes: certificado y llave PEM para que el propio servidor
termine TLS, o una URL publica cuando delante hay un proxy con HTTPS en esta
misma maquina (Tailscale Serve, Caddy, nginx). Sin ninguna, el panel sigue
sirviendo HTTP como antes.
"""

import os
import ssl
import urllib.parse


class ErrorTLS(Exception):
    """Configuracion TLS/HTTPS invalida o certificado que no se puede usar."""


class Config(object):
    """Lo que el servidor necesita saber: URL publica o par cert/llave."""

    def __init__(self, url="", cert="", llave=""):
        self.url = url
        self.cert = cert
        self.llave = llave

    @property
    def nativo(self):
        return bool(self.cert)

    @property
    def seguro(self):
        return self.nativo or bool(self.url)


def _url_publica(valor):
    """Valida la URL publica y la devuelve sin la barra final."""
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in valor):
        raise ErrorTLS("FTPSTALKER_URL no puede llevar espacios ni controles")
    # Un '?' o '#' vacio tambien es consulta o fragmento, y las barras
    # invertidas cambian de ruta en algunos navegadores.
    if "?" in valor or "#" in valor or "\\" in valor:
        raise ErrorTLS("FTPSTALKER_URL no admite consulta, fragmento ni "
                       "barras invertidas")
    try:
        partes = urllib.parse.urlsplit(valor)
        puerto = partes.port
    except ValueError as e:
        raise ErrorTLS("FTPSTALKER_URL no es una direccion valida: %s" % e)
    if partes.scheme.lower() != "https":
        raise ErrorTLS("FTPSTALKER_URL tiene que empezar por https://")
    if (partes.username is not None or partes.password is not None
            or "@" in partes.netloc):
        raise ErrorTLS("FTPSTALKER_URL no puede llevar usuario ni clave")
    if not partes.hostname:
        raise ErrorTLS("FTPSTALKER_URL necesita un nombre de maquina")
    if partes.path not in ("", "/"):
        raise ErrorTLS("FTPSTALKER_URL solo puede llevar el nombre y, si "
                       "acaso, el puerto; sin ruta")
    if partes.query or partes.fragment:
        raise ErrorTLS("FTPSTALKER_URL no admite consulta ni fragmento")
    if puerto is not None and not 1 <= puerto <= 65535:
        raise ErrorTLS("el puerto de FTPSTALKER_URL va de 1 a 65535")
    if partes.netloc.endswith(":"):
        raise ErrorTLS("falta el puerto despues de los dos puntos")
    # Se reconstruye con esquema minuscula y sin barra final; el nombre se
    # conserva tal cual lo escribio el usuario.
    # El navegador no manda el puerto 443 en Origin: aqui tampoco, para que
    # las dos direcciones se puedan comparar tal cual.
    nombre = partes.netloc
    if puerto == 443:
        nombre = nombre[:-len(":443")]
    return "https://" + nombre


def leer(entorno=os.environ):
    """Lee la configuracion de las variables de entorno (o del dict dado)."""
    cert = (entorno.get("FTPSTALKER_TLS_CERT") or "").strip()
    llave = (entorno.get("FTPSTALKER_TLS_KEY") or "").strip()
    url = (entorno.get("FTPSTALKER_URL") or "").strip()
    if bool(cert) != bool(llave):
        raise ErrorTLS("FTPSTALKER_TLS_CERT y FTPSTALKER_TLS_KEY tienen que "
                       "venir las dos, o ninguna")
    if cert and url:
        raise ErrorTLS("no se pueden usar a la vez el certificado propio "
                       "(FTPSTALKER_TLS_CERT) y FTPSTALKER_URL")
    if url:
        url = _url_publica(url)
    return Config(url=url, cert=cert, llave=llave)


def contexto(config):
    """Contexto SSL del servidor: TLS 1.3 minimo y el par cert/llave."""
    if not getattr(config, "nativo", False):
        raise ErrorTLS("no hay certificado TLS configurado")
    try:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        # No se tocan los grupos: con OpenSSL 3.5+ el de serie ya ofrece
        # X25519MLKEM768 (hibrido poscuantico).
        ctx.load_cert_chain(config.cert, config.llave)
    except (OSError, ssl.SSLError, ValueError) as e:
        raise ErrorTLS("no se pudo cargar el certificado TLS (%s, %s): %s"
                       % (config.cert, config.llave, e))
    return ctx
