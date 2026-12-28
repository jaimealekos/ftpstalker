#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Arranque de ftpstalker: Store + Auth + Planificador + servidor HTTP.

Uso: python3 -m app.main [bind] [puerto] [datadir]

Defaults: 127.0.0.1, 9104 y ./data (se crea si no existe). El planificador
corre en su hilo demonio y el servidor se queda con el hilo principal;
SIGTERM o Ctrl+C paran las dos cosas limpiamente.

Variable de entorno FTPSTALKER_HOSTS: nombres extra (separados por comas)
que el servidor acepta en la cabecera Host. Solo hace falta si se entra al
panel por un nombre que no resuelve a la IP de bind (un proxy delante, por
ejemplo); por IP, por localhost o por el nombre de la maquina ya vale.
"""

import ipaddress
import os
import signal
import sys

from . import __version__
from . import auth as auth_mod
from . import avisos as avisos_mod
from . import cifrado, escaner, planificador, server, store, tls


def _solo_esta_maquina(bind):
    """True si con ese bind el panel no sale a la red."""
    if bind == "localhost":
        return True
    try:
        return ipaddress.ip_address(bind).is_loopback
    except ValueError:
        return False


def principal():
    bind = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
    try:
        puerto = int(sys.argv[2]) if len(sys.argv) > 2 else 9104
    except ValueError:
        print("uso: python3 -m app.main [bind] [puerto] [datadir]", flush=True)
        sys.exit(2)
    datadir = os.path.abspath(sys.argv[3] if len(sys.argv) > 3 else "data")
    # guarda claves FTP: solo para el usuario que lo corre
    os.makedirs(datadir, mode=0o700, exist_ok=True)
    hosts_extra = [h.strip() for h in
                   (os.environ.get("FTPSTALKER_HOSTS") or "").split(",")
                   if h.strip()]

    # Un certificado o una llave mal puestos paran el arranque: seguir sin
    # ellos sería quedarse sin cifrar creyendo lo contrario.
    sin_cifrado = ""
    try:
        config_tls = tls.leer()
        try:
            cifrador = cifrado.abrir()
        except cifrado.SinOpenSSL as e:
            # Aquí sí se sigue: vigilar servidores anónimos no lo necesita, y
            # sin cifrador nada secreto se llega a guardar.
            cifrador, sin_cifrado = None, str(e)
    except (tls.ErrorTLS, cifrado.ErrorCifrado) as e:
        print("no se puede arrancar: %s" % e, file=sys.stderr, flush=True)
        sys.exit(1)

    # El puerto, lo primero: abrir la BD da por interrumpidos los escaneos en
    # curso, y una segunda instancia que va a morir por puerto ocupado no
    # puede tocar los de la primera. Nadie atiende hasta serve_forever().
    try:
        srv = server.servir(bind, puerto, None, None, None,
                            hosts_extra=hosts_extra, tls=config_tls)
    except tls.ErrorTLS as e:
        print("no se puede arrancar: %s" % e, file=sys.stderr, flush=True)
        sys.exit(1)
    except (OSError, OverflowError) as e:
        print("no se puede escuchar en %s:%d: %s" % (bind, puerto, e),
              file=sys.stderr, flush=True)
        sys.exit(1)

    almacen = store.Store(datadir, cifrador)
    autent = auth_mod.Auth(datadir)
    avisos = avisos_mod.Avisos(
        almacen, datadir, cifrador=cifrador,
        apagado="Las notificaciones guardan claves y aquí no se pueden "
                "cifrar: %s." % sin_cifrado if sin_cifrado else "")

    def escaner_fn(servidor_id, motivo, progreso=None):
        """Lo que dispara el planificador; el callback de progreso es opcional."""
        fila = escaner.escanear(almacen, servidor_id, motivo,
                                progreso=progreso)
        avisos.tras_escaneo(fila)
        return fila

    plan = planificador.Planificador(almacen, escaner_fn)
    srv.ctx = server.Contexto(almacen, autent, plan, avisos=avisos)
    avisos.arrancar()
    plan.arrancar()

    visible = "127.0.0.1" if bind in ("0.0.0.0", "::") else bind
    print("ftpstalker %s" % __version__, flush=True)
    direccion = config_tls.url or "%s://%s:%d" % (
        "https" if config_tls.nativo else "http", visible, puerto)
    print("panel: %s  datos: %s" % (direccion, datadir), flush=True)
    if sin_cifrado:
        print("AVISO: no se pueden guardar contraseñas de FTP ni usar las "
              "notificaciones: %s" % sin_cifrado, flush=True)
    else:
        print("contraseñas cifradas con la llave de %s"
              % cifrado.ruta_llave()[0], flush=True)
    if not config_tls.seguro and not _solo_esta_maquina(bind):
        print("AVISO: el panel sale a la red por HTTP, sin cifrar. Ponle "
              "HTTPS con FTPSTALKER_TLS_CERT y FTPSTALKER_TLS_KEY, o con un "
              "proxy y FTPSTALKER_URL (lo explica el README).", flush=True)
    if hosts_extra:
        print("hosts extra aceptados: %s" % ", ".join(hosts_extra), flush=True)

    def _sigterm(_senal, _marco):
        # el rc.d del NAS para con SIGTERM; lo convertimos en la misma salida
        # limpia que un Ctrl+C
        raise KeyboardInterrupt

    try:
        signal.signal(signal.SIGTERM, _sigterm)
    except (ValueError, OSError):
        pass  # no estamos en el hilo principal (p. ej. en tests)

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    print("parando...", flush=True)
    plan.parar()
    avisos.parar()
    srv.server_close()


if __name__ == "__main__":
    principal()
