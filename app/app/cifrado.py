#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cifrado en disco de los secretos de ftpstalker (AES-256-GCM).

Se llama a la libcrypto que ya usa ``ssl`` mediante ctypes: no se añade
ninguna dependencia ni se implementa cifrado propio. La llave maestra vive
fuera de la carpeta de datos para que una copia de esta no se lleve las dos
cosas. Cada valor se cifra con su propio nonce y el contexto de la fila como
datos autenticados: un valor movido a otra fila no descifra.
"""

import _ssl
import base64
import binascii
import ctypes
import glob
import os
import stat
import sys
import tempfile

PREFIJO = "cifrado:v1:"

# Mensaje que se enseña cuando falta la llave o no es la del valor guardado.
MENSAJE_SIN_LLAVE = (
    "No se puede descifrar la contraseña de este servidor: falta la llave "
    "con la que se guardó. Escríbela otra vez en su ficha.")

_LLAVE_BYTES = 32
_NONCE_BYTES = 12
_ETIQUETA_BYTES = 16

# Constantes de EVP_CIPHER_CTX_ctrl para GCM (openssl/evp.h).
_EVP_CTRL_GCM_SET_IVLEN = 0x9
_EVP_CTRL_GCM_GET_TAG = 0x10
_EVP_CTRL_GCM_SET_TAG = 0x11

# Vector conocido de AES-256-GCM (NIST / McGrew & Viega, caso 14):
# llave y nonce a cero, 16 bytes de texto a cero, sin AAD. Si la libcrypto
# no da exactamente esto, se falla al arrancar y no al guardar un secreto.
_VECTOR_LLAVE = b"\x00" * 32
_VECTOR_NONCE = b"\x00" * 12
_VECTOR_TEXTO = b"\x00" * 16
_VECTOR_CIFRADO = bytes.fromhex("cea7403d4d606b6e074ec5d3baf39d18")
_VECTOR_ETIQUETA = bytes.fromhex("d0d1c8a799996bf0265b98b5d48ab919")

_LIB = None


class ErrorCifrado(Exception):
    """Fallo de cifrado o descifrado con un mensaje apto para enseñar."""


class SinOpenSSL(ErrorCifrado):
    """No hay ninguna libcrypto utilizable: no se puede cifrar nada."""


def _candidatas():
    """Sitios donde buscar libcrypto, por orden de preferencia.

    Lo primero es la que ya usa ``ssl``. Los Python portátiles (uv, pyenv
    precompilado) la llevan incrustada y sin símbolos a la vista: para ellos
    queda la del sistema.
    """
    propia = getattr(_ssl, "__file__", None)
    if os.name == "nt":
        # En Windows _ssl.pyd no reexporta los símbolos de OpenSSL; se abre
        # directamente la DLL de libcrypto que está a su lado.
        carpeta = os.path.dirname(propia or "")
        return [ruta for patron in ("libcrypto-3*.dll", "libcrypto-1_1*.dll")
                for ruta in sorted(glob.glob(os.path.join(carpeta, patron)))]
    # None = los símbolos del propio proceso
    rutas = [propia]
    if sys.platform == "darwin":
        # Solo Homebrew: abrir la libcrypto suelta de macOS mata el proceso.
        rutas += ["/opt/homebrew/opt/openssl@3/lib/libcrypto.3.dylib",
                  "/usr/local/opt/openssl@3/lib/libcrypto.3.dylib"]
    else:
        rutas += ["libcrypto.so.3", "libcrypto.so.1.1"]
    return rutas


def _cargar_libcrypto():
    """Primera libcrypto que se deja abrir y trae AES-256-GCM."""
    for ruta in _candidatas():
        try:
            lib = ctypes.CDLL(ruta)
            _declarar(lib)
        except (OSError, AttributeError):
            continue
        return lib
    raise SinOpenSSL(
        "este Python no deja usar su OpenSSL y no hay otro en el sistema; "
        "instala OpenSSL 3 o usa el Python del sistema")


def _declarar(lib):
    """Fija argtypes y restype de todas las funciones que se usan."""
    funciones = (
        ("EVP_CIPHER_CTX_new", [], ctypes.c_void_p),
        ("EVP_CIPHER_CTX_free", [ctypes.c_void_p], None),
        ("EVP_aes_256_gcm", [], ctypes.c_void_p),
        ("EVP_EncryptInit_ex",
         [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
          ctypes.c_char_p, ctypes.c_char_p], ctypes.c_int),
        ("EVP_EncryptUpdate",
         [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int),
          ctypes.c_char_p, ctypes.c_int], ctypes.c_int),
        ("EVP_EncryptFinal_ex",
         [ctypes.c_void_p, ctypes.c_void_p,
          ctypes.POINTER(ctypes.c_int)], ctypes.c_int),
        ("EVP_DecryptInit_ex",
         [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
          ctypes.c_char_p, ctypes.c_char_p], ctypes.c_int),
        ("EVP_DecryptUpdate",
         [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int),
          ctypes.c_char_p, ctypes.c_int], ctypes.c_int),
        ("EVP_DecryptFinal_ex",
         [ctypes.c_void_p, ctypes.c_void_p,
          ctypes.POINTER(ctypes.c_int)], ctypes.c_int),
        ("EVP_CIPHER_CTX_ctrl",
         [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p],
         ctypes.c_int),
    )
    for nombre, argtypes, restype in funciones:
        fn = getattr(lib, nombre)
        fn.argtypes = argtypes
        fn.restype = restype


def _biblioteca():
    global _LIB
    if _LIB is None:
        _LIB = _cargar_libcrypto()
    return _LIB


def _exigir(resultado, que):
    if resultado != 1:
        raise ErrorCifrado("Fallo interno de OpenSSL al %s." % que)


def _puntero(buf):
    return ctypes.cast(buf, ctypes.c_void_p)


def _cifrar_crudo(lib, llave, nonce, texto, aad):
    """AES-256-GCM -> ciphertext + tag (sin nonce)."""
    ctx = lib.EVP_CIPHER_CTX_new()
    if not ctx:
        raise ErrorCifrado("No se pudo reservar contexto para cifrar.")
    try:
        _exigir(lib.EVP_EncryptInit_ex(
            ctx, lib.EVP_aes_256_gcm(), None, None, None), "preparar")
        _exigir(lib.EVP_CIPHER_CTX_ctrl(
            ctx, _EVP_CTRL_GCM_SET_IVLEN, _NONCE_BYTES, None),
            "fijar el nonce")
        _exigir(lib.EVP_EncryptInit_ex(
            ctx, None, None, llave, nonce), "cargar la llave")
        largo = ctypes.c_int(0)
        if aad:
            _exigir(lib.EVP_EncryptUpdate(
                ctx, None, ctypes.byref(largo), aad, len(aad)),
                "autenticar el contexto")
        salida = ctypes.create_string_buffer(len(texto) + 16)
        total = 0
        if texto:
            _exigir(lib.EVP_EncryptUpdate(
                ctx, _puntero(salida), ctypes.byref(largo),
                texto, len(texto)), "cifrar")
            total = largo.value
        final = ctypes.create_string_buffer(16)
        _exigir(lib.EVP_EncryptFinal_ex(
            ctx, _puntero(final), ctypes.byref(largo)), "cerrar el cifrado")
        total += largo.value
        etiqueta = ctypes.create_string_buffer(_ETIQUETA_BYTES)
        _exigir(lib.EVP_CIPHER_CTX_ctrl(
            ctx, _EVP_CTRL_GCM_GET_TAG, _ETIQUETA_BYTES,
            _puntero(etiqueta)), "obtener la etiqueta")
        return salida.raw[:total] + etiqueta.raw[:_ETIQUETA_BYTES]
    finally:
        lib.EVP_CIPHER_CTX_free(ctx)


def _descifrar_crudo(lib, llave, nonce, cifrado, etiqueta, aad):
    """AES-256-GCM -> texto en claro o ErrorCifrado si no autentica."""
    ctx = lib.EVP_CIPHER_CTX_new()
    if not ctx:
        raise ErrorCifrado("No se pudo reservar contexto para descifrar.")
    try:
        _exigir(lib.EVP_DecryptInit_ex(
            ctx, lib.EVP_aes_256_gcm(), None, None, None), "preparar")
        _exigir(lib.EVP_CIPHER_CTX_ctrl(
            ctx, _EVP_CTRL_GCM_SET_IVLEN, _NONCE_BYTES, None),
            "fijar el nonce")
        _exigir(lib.EVP_DecryptInit_ex(
            ctx, None, None, llave, nonce), "cargar la llave")
        largo = ctypes.c_int(0)
        if aad:
            _exigir(lib.EVP_DecryptUpdate(
                ctx, None, ctypes.byref(largo), aad, len(aad)),
                "autenticar el contexto")
        salida = ctypes.create_string_buffer(max(len(cifrado), 0) + 16)
        total = 0
        if cifrado:
            _exigir(lib.EVP_DecryptUpdate(
                ctx, _puntero(salida), ctypes.byref(largo),
                cifrado, len(cifrado)), "descifrar")
            total = largo.value
        buf_etiqueta = ctypes.create_string_buffer(etiqueta, len(etiqueta))
        _exigir(lib.EVP_CIPHER_CTX_ctrl(
            ctx, _EVP_CTRL_GCM_SET_TAG, _ETIQUETA_BYTES,
            _puntero(buf_etiqueta)), "cargar la etiqueta")
        final = ctypes.create_string_buffer(16)
        if lib.EVP_DecryptFinal_ex(
                ctx, _puntero(final), ctypes.byref(largo)) != 1:
            raise ErrorCifrado(
                "El valor cifrado no es válido o está manipulado.")
        total += largo.value
        return salida.raw[:total] + final.raw[:largo.value]
    finally:
        lib.EVP_CIPHER_CTX_free(ctx)


def esta_cifrado(valor):
    """True si el valor es un texto cifrado por este módulo."""
    return isinstance(valor, str) and valor.startswith(PREFIJO)


class Cifrador(object):
    """AES-256-GCM con una llave de 32 bytes."""

    def __init__(self, llave):
        if not isinstance(llave, bytes) or len(llave) != _LLAVE_BYTES:
            raise ErrorCifrado("La llave de cifrado debe ser de 32 bytes.")
        self._llave = llave
        self._lib = _biblioteca()
        self._comprobar_vector()

    def __repr__(self):
        # Nunca la llave ni un secreto en un repr que pueda acabar en un log.
        return "<Cifrador>"

    def _comprobar_vector(self):
        esperado = _VECTOR_CIFRADO + _VECTOR_ETIQUETA
        obtenido = _cifrar_crudo(
            self._lib, _VECTOR_LLAVE, _VECTOR_NONCE, _VECTOR_TEXTO, b"")
        if obtenido != esperado:
            raise ErrorCifrado(
                "La librería de cifrado no supera la comprobación de "
                "AES-256-GCM.")
        claro = _descifrar_crudo(
            self._lib, _VECTOR_LLAVE, _VECTOR_NONCE, _VECTOR_CIFRADO,
            _VECTOR_ETIQUETA, b"")
        if claro != _VECTOR_TEXTO:
            raise ErrorCifrado(
                "La librería de cifrado no supera la comprobación de "
                "AES-256-GCM.")

    def cifrar(self, texto, contexto):
        """Devuelve PREFIJO + base64(nonce | cifrado | etiqueta)."""
        if not isinstance(texto, str):
            raise ErrorCifrado("El texto a cifrar debe ser texto.")
        if not isinstance(contexto, str):
            raise ErrorCifrado("El contexto de cifrado debe ser texto.")
        try:
            claro = texto.encode("utf-8")
            aad = contexto.encode("utf-8")
        except UnicodeEncodeError:
            raise ErrorCifrado("El texto o el contexto no se pueden codificar.")
        nonce = os.urandom(_NONCE_BYTES)
        cuerpo = _cifrar_crudo(self._lib, self._llave, nonce, claro, aad)
        return PREFIJO + base64.b64encode(nonce + cuerpo).decode("ascii")

    def descifrar(self, valor, contexto):
        """Descifra un valor hecho por cifrar(); ErrorCifrado si no vale."""
        if not isinstance(valor, str):
            raise ErrorCifrado("El valor cifrado debe ser texto.")
        if not isinstance(contexto, str):
            raise ErrorCifrado("El contexto de cifrado debe ser texto.")
        if not esta_cifrado(valor):
            raise ErrorCifrado("El valor no tiene el prefijo de cifrado.")
        try:
            crudo = base64.b64decode(valor[len(PREFIJO):], validate=True)
        except (binascii.Error, ValueError):
            raise ErrorCifrado("El valor cifrado está mal formado.")
        if len(crudo) < _NONCE_BYTES + _ETIQUETA_BYTES:
            raise ErrorCifrado("El valor cifrado está mal formado.")
        nonce = crudo[:_NONCE_BYTES]
        etiqueta = crudo[-_ETIQUETA_BYTES:]
        cifrado = crudo[_NONCE_BYTES:-_ETIQUETA_BYTES]
        try:
            aad = contexto.encode("utf-8")
        except UnicodeEncodeError:
            raise ErrorCifrado("El contexto no se puede codificar.")
        claro = _descifrar_crudo(
            self._lib, self._llave, nonce, cifrado, etiqueta, aad)
        try:
            return claro.decode("utf-8")
        except UnicodeDecodeError:
            raise ErrorCifrado(
                "El contenido descifrado no es texto UTF-8 válido.")


def ruta_llave(entorno=os.environ):
    """Devuelve (ruta, propia) de la llave según el entorno."""
    valor = entorno.get("FTPSTALKER_LLAVE")
    if valor:
        return valor, False
    credenciales = entorno.get("CREDENTIALS_DIRECTORY")
    if credenciales:
        candidata = os.path.join(credenciales, "ftpstalker-llave")
        if os.path.exists(candidata):
            return candidata, False
    xdg = entorno.get("XDG_CONFIG_HOME")
    if xdg:
        base = xdg
    else:
        casa = entorno.get("HOME") or entorno.get("USERPROFILE")
        if not casa:
            casa = os.path.expanduser("~")
        base = os.path.join(casa, ".config")
    return os.path.join(base, "ftpstalker", "llave"), True


def _contenido_llave(crudo):
    """Valida 64 cifras hexadecimales (con salto de línea opcional)."""
    texto = crudo
    if texto.endswith(b"\n"):
        texto = texto[:-1]
        if texto.endswith(b"\r"):
            texto = texto[:-1]
    if len(texto) != 64:
        raise ErrorCifrado(
            "El fichero de la llave no tiene 64 cifras hexadecimales.")
    if not all(c in b"0123456789abcdefABCDEF" for c in texto):
        raise ErrorCifrado(
            "El fichero de la llave no tiene 64 cifras hexadecimales.")
    try:
        llave = bytes.fromhex(texto.decode("ascii"))
    except (ValueError, UnicodeDecodeError):
        raise ErrorCifrado(
            "El fichero de la llave no tiene 64 cifras hexadecimales.")
    if len(llave) != _LLAVE_BYTES:
        raise ErrorCifrado("La llave del fichero no mide 32 bytes.")
    return llave


def _asegurar_permisos_llave(ruta):
    """En POSIX, si grupo u otros alcanzan la llave propia, se deja en 0600."""
    if os.name != "posix":
        return
    try:
        modo = stat.S_IMODE(os.stat(ruta).st_mode)
    except OSError:
        return
    if modo & 0o077:
        try:
            os.chmod(ruta, 0o600)
        except OSError as exc:
            raise ErrorCifrado(
                "No se pudieron restringir los permisos de la llave: %s"
                % exc)


def _crear_llave(ruta):
    """Crea la llave de forma atómica: si otro proceso ganó, se usa la suya."""
    carpeta = os.path.dirname(ruta)
    try:
        os.makedirs(carpeta, mode=0o700, exist_ok=True)
        if os.name == "posix":
            os.chmod(carpeta, 0o700)
    except OSError as exc:
        raise ErrorCifrado(
            "No se pudo crear la carpeta de la llave %s: %s" % (carpeta, exc))
    contenido = os.urandom(_LLAVE_BYTES).hex().encode("ascii") + b"\n"
    fd = -1
    temporal = None
    try:
        fd, temporal = tempfile.mkstemp(prefix=".llave-", dir=carpeta)
        if hasattr(os, "fchmod"):
            try:
                os.fchmod(fd, 0o600)
            except OSError:
                pass
        with os.fdopen(fd, "wb") as fichero:
            fd = -1
            fichero.write(contenido)
            fichero.flush()
            os.fsync(fichero.fileno())
        try:
            os.link(temporal, ruta)
        except FileExistsError:
            pass  # otro proceso creó la suya antes: manda la existente
        except OSError as exc:
            raise ErrorCifrado(
                "No se pudo guardar la llave de cifrado en %s: %s"
                % (ruta, exc))
        if os.name == "posix":
            # El nombre tambien a disco: un corte de luz no puede llevarse la
            # llave y dejar la base ya cifrada con ella.
            fd_carpeta = os.open(carpeta, os.O_RDONLY)
            try:
                os.fsync(fd_carpeta)
            finally:
                os.close(fd_carpeta)
    except OSError as exc:
        raise ErrorCifrado(
            "No se pudo crear la llave de cifrado en %s: %s" % (ruta, exc))
    finally:
        if fd != -1:
            try:
                os.close(fd)
            except OSError:
                pass
        if temporal is not None:
            try:
                os.unlink(temporal)
            except OSError:
                pass


def abrir(entorno=os.environ):
    """Abre la llave configurada (o crea la propia si no existe)."""
    ruta, propia = ruta_llave(entorno)
    if propia:
        if not os.path.exists(ruta):
            _crear_llave(ruta)
        _asegurar_permisos_llave(ruta)
    try:
        with open(ruta, "rb") as fichero:
            crudo = fichero.read()
    except OSError as exc:
        raise ErrorCifrado(
            "No se pudo leer la llave de cifrado en %s: %s" % (ruta, exc))
    return Cifrador(_contenido_llave(crudo))
