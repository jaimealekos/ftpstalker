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

import os
import signal
import sys

from . import __version__
from . import auth as auth_mod
from . import avisos as avisos_mod
from . import escaner, planificador, server, store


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

    # El puerto, lo primero: abrir la BD da por interrumpidos los escaneos en
    # curso, y una segunda instancia que va a morir por puerto ocupado no
    # puede tocar los de la primera. Nadie atiende hasta serve_forever().
    try:
        srv = server.servir(bind, puerto, None, None, None,
                            hosts_extra=hosts_extra)
    except (OSError, OverflowError) as e:
        print("no se puede escuchar en %s:%d: %s" % (bind, puerto, e),
              file=sys.stderr, flush=True)
        sys.exit(1)

    almacen = store.Store(datadir)
    autent = auth_mod.Auth(datadir)
    avisos = avisos_mod.Avisos(almacen, datadir)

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
    print("panel: http://%s:%d  datos: %s" % (visible, puerto, datadir),
          flush=True)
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
