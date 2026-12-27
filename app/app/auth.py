#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Autenticacion: un admin, alta en el primer arranque, sesion en cookie.

- La contrasena se guarda como PBKDF2-HMAC-SHA256 (200k iteraciones, salt
  aleatoria) en <datadir>/config.json (chmod 600). Nunca en claro.
- La cookie de sesion es "usuario|caducidad|firma", con firma HMAC-SHA256
  sobre un secreto aleatorio generado en el alta. HttpOnly y SameSite=Lax
  (el Lax ademas corta el CSRF de los POST desde otros origenes).
- Sesion de 90 dias: el l/p se pide una vez por navegador.
- Cambio de contrasena re-verificando la actual (cambiar_clave); se rota el
  secreto de firma, asi que TODAS las sesiones abiertas (tambien la de quien
  cambia) dejan de valer y hay que entrar de nuevo con la contrasena nueva.
  Si alguien pillo una cookie, cambiar la clave es lo que le echa.
- Cambio de nombre re-verificando la contrasena (cambiar_usuario): sin
  pedirla, quien pillara una sesion abierta podria renombrar la cuenta y
  dejar al dueño sin saber con que entra.
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time

ITERACIONES = 200000
DIAS_SESION = 90
# Tope del nombre de admin: entra entero en el cuerpo de la cookie y en la
# cabecera Set-Cookie sin acercarse a ningun limite de los navegadores.
MAX_USUARIO = 64
# Freno de fuerza bruta: tantos fallos por IP y toca esperar
MAX_FALLOS = 5
CASTIGO = 60
MAX_IPS = 1000        # a partir de aqui se olvidan las IP sin castigo vivo


class Auth(object):

    def __init__(self, ruta_datos):
        self.ruta = os.path.join(ruta_datos, "config.json")
        self._lock = threading.Lock()          # contador de fallos
        self._lock_cuenta = threading.Lock()   # comprobar + guardar config
        self._fallos = {}  # ip -> (n, epoch ultimo fallo)
        self._cfg = None
        if os.path.exists(self.ruta):
            with open(self.ruta, encoding="utf-8") as f:
                self._cfg = json.load(f)

    def configurado(self):
        return self._cfg is not None

    def usuario(self):
        """Nombre del admin, o '' si aun no hay cuenta."""
        if not self.configurado():
            return ""
        return self._cfg.get("usuario") or ""

    def _guardar(self, cfg):
        """Escribe config.json de forma atomica y con permisos 600.

        El temporal se crea ya en 0600 con os.open: con open() a secas
        nacia en 644 (umask) y el secreto de firma de cookies y el hash
        quedaban legibles por cualquier usuario del NAS hasta el chmod de
        despues del replace. El replace sigue siendo atomico.
        """
        tmp = self.ruta + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.fchmod(fd, 0o600)  # por si quedo un tmp viejo con otro modo
        except (AttributeError, OSError):
            pass                  # Windows no tiene fchmod
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=1)
        os.replace(tmp, self.ruta)
        try:
            os.chmod(self.ruta, 0o600)
        except OSError:
            pass
        self._cfg = cfg

    # ------------------------------------------------------------------ alta
    def alta(self, usuario, contrasena):
        """Primer arranque: crea el admin. Solo funciona una vez."""
        usuario = (usuario or "").strip()
        if not usuario or len(usuario) > MAX_USUARIO or \
                len(contrasena or "") < 8:
            return False
        salt = secrets.token_bytes(16)
        clave = hashlib.pbkdf2_hmac(
            "sha256", contrasena.encode("utf-8"), salt, ITERACIONES)
        cfg = {
            "usuario": usuario,
            "salt": base64.b64encode(salt).decode("ascii"),
            "clave": base64.b64encode(clave).decode("ascii"),
            "iteraciones": ITERACIONES,
            "secreto": secrets.token_hex(32),
            "creado": int(time.time()),
        }
        with self._lock_cuenta:   # dos altas a la vez: solo gana una
            if self.configurado():
                return False
            self._guardar(cfg)
        return True

    # ----------------------------------------------------------------- login
    def verificar(self, usuario, contrasena, ip="?"):
        """True si el l/p es correcto. Frena fuerza bruta por IP."""
        if not self.configurado():
            return False
        # El fallo se apunta ANTES de calcular nada y se borra si acierta: si
        # se apuntara despues, un monton de peticiones a la vez pasarian todas
        # el control mientras dura el PBKDF2.
        with self._lock:
            ahora = time.time()
            n, ultimo = self._fallos.get(ip, (0, 0))
            if n >= MAX_FALLOS and ahora - ultimo < CASTIGO:
                return False
            if len(self._fallos) >= MAX_IPS:
                self._fallos = dict((k, v) for k, v in self._fallos.items()
                                    if ahora - v[1] < CASTIGO)
            self._fallos[ip] = (n + 1, ahora)
        cfg = self._cfg
        salt = base64.b64decode(cfg["salt"])
        esperado = base64.b64decode(cfg["clave"])
        clave = hashlib.pbkdf2_hmac(
            "sha256", (contrasena or "").encode("utf-8"),
            salt, cfg["iteraciones"])
        # OJO: compare_digest sobre str revienta con TypeError si hay algun
        # caracter no ASCII (un admin llamado "josé" se quedaba sin poder
        # entrar jamas). Se compara siempre en bytes utf-8.
        ok = hmac.compare_digest(clave, esperado) and hmac.compare_digest(
            (usuario or "").strip().encode("utf-8"),
            (cfg.get("usuario") or "").encode("utf-8"))
        if ok:
            with self._lock:
                self._fallos.pop(ip, None)
        return ok

    # ---------------------------------------------------------- cambio clave
    def cambiar_clave(self, actual, nueva):
        """Cambia la contrasena re-verificando la actual. True si ok."""
        if not self.configurado() or len(nueva or "") < 8:
            return False
        with self._lock_cuenta:
            return self._cambiar_clave(actual, nueva)

    def _cambiar_clave(self, actual, nueva):
        """El cambio en si; asume `_lock_cuenta` cogido."""
        cfg = self._cfg
        salt = base64.b64decode(cfg["salt"])
        esperado = base64.b64decode(cfg["clave"])
        clave = hashlib.pbkdf2_hmac(
            "sha256", (actual or "").encode("utf-8"),
            salt, cfg["iteraciones"])
        if not hmac.compare_digest(clave, esperado):
            return False
        salt = secrets.token_bytes(16)
        cfg = dict(cfg)
        cfg["salt"] = base64.b64encode(salt).decode("ascii")
        cfg["clave"] = base64.b64encode(hashlib.pbkdf2_hmac(
            "sha256", nueva.encode("utf-8"), salt, ITERACIONES)).decode("ascii")
        cfg["iteraciones"] = ITERACIONES
        # Secreto nuevo = cookies viejas con firma invalida: cierra todas las
        # sesiones del admin sin tener que llevar una lista de ellas.
        cfg["secreto"] = secrets.token_hex(32)
        self._guardar(cfg)
        return True

    # ------------------------------------------------------- cambio usuario
    def cambiar_usuario(self, nuevo, contrasena):
        """Renombra al admin re-verificando su contrasena. True si ok."""
        if not self.configurado():
            return False
        nuevo = (nuevo or "").strip()
        if not nuevo or len(nuevo) > MAX_USUARIO:
            return False
        with self._lock_cuenta:
            return self._cambiar_usuario(nuevo, contrasena)

    def _cambiar_usuario(self, nuevo, contrasena):
        """El cambio en si; asume `_lock_cuenta` cogido."""
        cfg = self._cfg
        salt = base64.b64decode(cfg["salt"])
        esperado = base64.b64decode(cfg["clave"])
        clave = hashlib.pbkdf2_hmac(
            "sha256", (contrasena or "").encode("utf-8"),
            salt, cfg["iteraciones"])
        # Siempre en bytes: compare_digest sobre str con algun caracter no
        # ASCII lanza TypeError (aqui son bytes de PBKDF2, pero la regla es
        # la misma que en verificar()).
        if not hmac.compare_digest(clave, esperado):
            return False
        cfg = dict(cfg)
        cfg["usuario"] = nuevo
        # 'secreto', 'salt' y 'clave' quedan intactos a proposito: la cookie
        # no se compara contra el nombre, asi que las sesiones abiertas
        # siguen valiendo y nadie se queda fuera por cambiar de nombre.
        self._guardar(cfg)
        return True

    # --------------------------------------------------------------- cookies
    def _firma(self, texto):
        return hmac.new(self._cfg["secreto"].encode("ascii"),
                        texto.encode("utf-8"), hashlib.sha256).hexdigest()

    def cookie_nueva(self):
        caduca = int(time.time()) + DIAS_SESION * 86400
        cuerpo = "%s|%d" % (self._cfg["usuario"], caduca)
        return "%s|%s" % (cuerpo, self._firma(cuerpo))

    def cookie_valida(self, valor):
        if not self.configurado() or not valor:
            return False
        partes = valor.rsplit("|", 1)
        if len(partes) != 2:
            return False
        cuerpo, firma = partes
        # en bytes: la firma llega del cliente y puede traer lo que sea
        # (con no-ASCII, compare_digest sobre str lanzaria TypeError -> 500)
        if not hmac.compare_digest(self._firma(cuerpo).encode("ascii"),
                                   firma.encode("utf-8")):
            return False
        try:
            caduca = int(cuerpo.rsplit("|", 1)[1])
        except (ValueError, IndexError):
            return False
        return time.time() < caduca
