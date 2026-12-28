#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Orquesta un escaneo completo de un servidor y lo persiste.

Es el pegamento fino entre el store y el cliente FTP: abre el escaneo, conecta,
recorre el árbol y cierra en ok o en error. Toda la lógica pesada (diff,
snapshots, retención) vive en ``store.cerrar_escaneo_ok``; aquí solo se captura
cualquier fallo y se guarda con un mensaje humano corto. Un escaneo nunca debe
tumbar el proceso.
"""

from __future__ import annotations

from .cifrado import ErrorCifrado, MENSAJE_SIN_LLAVE
from .ftpcliente import ClienteFtp, mensaje_error


def escanear(store, servidor_id, motivo, progreso=None):
    """Ejecuta un escaneo y devuelve la fila del escaneo (dict JSON-ready).

    `progreso`, si se pasa, se invoca con un dict de estado
    ``{"fase": "listando", "dirs": n, "entradas": n}`` durante el recorrido.

    La persistencia va DENTRO del try: si ``cerrar_escaneo_ok`` revienta (el
    disco del NAS lleno, por ejemplo) el escaneo se cierra en error; si no, la
    fila se quedaria en 'corriendo' para siempre y ademas taparia el catch-up.
    """
    try:
        srv = store.servidor_con_clave(servidor_id)
    except ErrorCifrado:
        # El escaneo consta en el historico con el motivo, no se pierde la
        # fila ni se manda un 500: el usuario ve que clave hay que reescribir.
        if store.servidor(servidor_id) is None:
            return {"error": "servidor inexistente"}
        escaneo_id = store.abrir_escaneo(servidor_id, motivo)
        try:
            store.cerrar_escaneo_error(escaneo_id, MENSAJE_SIN_LLAVE)
        except Exception as fallo:
            print("escaner: no se pudo guardar el error del escaneo %s: %s"
                  % (escaneo_id, fallo), flush=True)
            return {"id": escaneo_id, "servidor_id": servidor_id,
                    "estado": "error", "error": MENSAJE_SIN_LLAVE}
        fila = store.escaneo(escaneo_id)
        return fila if fila is not None else {
            "id": escaneo_id, "servidor_id": servidor_id,
            "estado": "error", "error": MENSAJE_SIN_LLAVE}
    if srv is None:
        return {"error": "servidor inexistente"}

    escaneo_id = store.abrir_escaneo(servidor_id, motivo)
    cli = None
    try:
        cli = ClienteFtp(
            host=srv.get("host", ""),
            puerto=srv.get("puerto"),
            cifrado=srv.get("cifrado", "ninguno"),
            usuario=srv.get("usuario", ""),
            clave=srv.get("clave", ""),
            anonimo=bool(srv.get("anonimo", 1)),
            verificar_tls=bool(srv.get("verificar_tls", 0)),
            timeout=30,
        )
        cli.conectar()

        def _prog(dirs, entradas):
            if progreso:
                _publicar(progreso, {
                    "fase": "listando", "dirs": dirs, "entradas": entradas})

        # `ilistables`: carpetas que existian pero no se pudieron listar; el
        # store decide con ellas si el diff es fiable o hay que descartarlo.
        entradas, metodo, ilistables = cli.listar_arbol(
            srv.get("ruta") or "/", progreso=_prog)
        try:
            cli.cerrar()   # un adios torcido no invalida un listado bueno
        except Exception:
            pass
        cli = None
        return store.cerrar_escaneo_ok(escaneo_id, entradas, metodo,
                                       ilistables=ilistables)
    except Exception as e:
        if cli is not None:
            try:
                cli.cerrar()
            except Exception:
                pass
        mensaje = mensaje_error(e)
        try:
            store.cerrar_escaneo_error(escaneo_id, mensaje)
        except Exception as fallo:  # p. ej. disco lleno: tampoco se propaga
            print("escaner: no se pudo guardar el error del escaneo %s: %s"
                  % (escaneo_id, fallo), flush=True)
            return {"id": escaneo_id, "servidor_id": servidor_id,
                    "estado": "error", "error": mensaje}
        fila = store.escaneo(escaneo_id)
        return fila if fila is not None else {"id": escaneo_id,
                                              "estado": "error"}


def _publicar(progreso, info):
    try:
        progreso(info)
    except Exception:
        pass
