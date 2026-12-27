#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cliente FTP/FTPS y recorrido (walk) del árbol remoto.

Cubre los cuatro modos de cifrado que existen para FTP:

  - ``ninguno``    FTP plano (puerto 21). Todo en claro.
  - ``explicito``  FTPS explícito / AUTH TLS (RFC 4217, puerto 21).
  - ``implicito``  FTPS implícito (puerto 990): TLS desde el primer byte.
                   ftplib no lo trae, así que se subclasea FTP_TLS para
                   envolver el socket en el propio connect().
  - ``auto``       intenta explícito; si el servidor no admite AUTH TLS
                   (error_perm) reconecta en plano. El TLS real queda en "tls".

El walk es **iterativo** (pila, nada de recursión), siempre pasivo, usa MLSD si
FEAT lo anuncia y si no LIST, recorre enlaces con detector de ciclos, y aguanta
caídas reconectando hasta 3 veces continuando por los directorios pendientes.
Devuelve además la lista de carpetas que NO se pudieron listar, porque el store
necesita saberlo para no confundir un 550 pasajero con un borrado masivo.
"""

from __future__ import annotations

import ftplib
import socket
import ssl

from .listado import Entrada, parsear_linea_list, parsear_mlsd

_CIFRADOS = ("ninguno", "explicito", "implicito", "auto")


class ErrorRuta(Exception):
    """La ruta vigilada no existe o no se puede listar."""


def _unwrap_tolerante(conn, espera=5):
    """Deja el socket de datos con un ``unwrap()`` que ni cuelga ni propaga.

    ftplib cierra el canal de datos TLS llamando a ``conn.unwrap()`` al final
    de ``retrlines`` (y por tanto de ``mlsd``) y de ``retrbinary``. Hay
    servidores FTPS que cierran el canal sin mandar su close_notify: ese
    unwrap se queda leyendo hasta agotar el timeout del socket y revienta con
    socket.timeout en CADA directorio, así que el listado —que había llegado
    entero— se toma por caída de conexión y el escaneo muere tras gastar las
    tres reconexiones. Aquí se baja el timeout a unos segundos y se traga el
    fallo; el ``with`` de ftplib cierra el socket justo después igual.
    """
    original = conn.unwrap

    def unwrap():
        try:
            actual = conn.gettimeout()
            if actual is None or actual > espera:
                conn.settimeout(espera)
        except OSError:
            pass
        try:
            return original()
        except (socket.timeout, ssl.SSLError, OSError, ValueError):
            return None

    try:
        conn.unwrap = unwrap
    except AttributeError:              # socket sin __dict__: se deja igual
        pass
    return conn


class _FtpsExplicito(ftplib.FTP_TLS):
    """FTP_TLS con reutilización de la sesión TLS en el canal de datos.

    Muchos servidores modernos (vsftpd con require_ssl_reuse, rebex, pureftpd)
    responden «425 TLS session resumption required» si el canal de datos no
    retoma la sesión del de control; el FTP_TLS de serie no lo hace. De paso,
    el socket de datos sale con el unwrap tolerante (ver _unwrap_tolerante).
    """

    def ntransfercmd(self, cmd, rest=None):
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            sesion = getattr(self.sock, "session", None)
            try:
                conn = self.context.wrap_socket(
                    conn, server_hostname=self.host, session=sesion)
            except TypeError:
                # alguna versión de ssl podría no aceptar 'session'
                conn = self.context.wrap_socket(
                    conn, server_hostname=self.host)
            _unwrap_tolerante(conn)
        return conn, size


class _FtpsImplicito(_FtpsExplicito):
    """FTPS implícito: el canal de control nace ya cifrado (puerto 990).

    ftplib solo trae el explícito. Aquí se reimplementa ``connect()`` para
    envolver el socket en TLS antes de leer el saludo; la reutilización de
    sesión en el canal de datos la hereda de ``_FtpsExplicito``.
    """

    def connect(self, host="", port=0, timeout=-999, source_address=None):
        if host:
            self.host = host
        if port > 0:
            self.port = port
        if timeout != -999:
            self.timeout = timeout
        if source_address is not None:
            self.source_address = source_address
        if not self.port:
            self.port = 990
        self.sock = socket.create_connection(
            (self.host, self.port), self.timeout,
            source_address=self.source_address)
        self.af = self.sock.family
        # envoltura TLS inmediata: el saludo del servidor ya viaja cifrado
        self.sock = self.context.wrap_socket(
            self.sock, server_hostname=self.host)
        self.file = self.sock.makefile("r", encoding=self.encoding)
        self.welcome = self.getresp()
        return self.welcome


class _SinAuthTls(ftplib.error_perm):
    """El servidor rechazó AUTH TLS (y solo eso)."""


class _TopeAlcanzado(Exception):
    """El listado pasa del tope de entradas: hay que cortar."""


class _FormatoDesconocido(Exception):
    """LIST trajo líneas, pero no se entiende ninguna."""


# respuestas de «esa orden no la conozco / no la implemento»
_MLSD_NO_ADMITIDO = ("500", "502", "504")
# «total N», «.» y «..» no son entradas y no deben consumir el tope
_MARGEN_LINEAS = 3


def _linea_sin_entrada(linea):
    """True si es normal que la línea de LIST no dé entrada."""
    t = linea.strip()
    if not t or t.lower().startswith("total") or t.endswith(":"):
        return True     # tambien la cabecera «/carpeta:» de algunos LIST
    if "no files" in t.lower():
        return True     # «No files found»: vacia, dicho con palabras
    return t.split()[-1] in (".", "..")


class ClienteFtp:
    """Una conexión FTP/FTPS. Construir, ``conectar()``, ``listar_arbol()``,
    ``cerrar()``. No es hilo-seguro: una instancia por escaneo."""

    def __init__(self, host, puerto=None, cifrado="ninguno", usuario="",
                 clave="", anonimo=True, verificar_tls=False, timeout=30):
        self.host = (host or "").strip()
        self.cifrado = (cifrado or "ninguno").strip().lower()
        if self.cifrado not in _CIFRADOS:
            # nunca caer a texto plano en silencio
            raise ValueError("cifrado desconocido: %s" % self.cifrado)
        self.puerto = puerto            # None => por defecto según cifrado
        self.anonimo = bool(anonimo)
        if self.anonimo:
            self.usuario = "anonymous"
            self.clave = "anonymous@"
        else:
            self.usuario = usuario or ""
            self.clave = clave or ""
        self.verificar_tls = bool(verificar_tls)
        self.timeout = timeout or 30

        self.ftp = None
        self.tls = False
        self.mlsd_ok = False
        self.utf8 = False
        self.bienvenida = ""
        self._feat = set()              # comandos FEAT en mayúsculas
        self._sin_utf8 = False          # cerrojo: no volver a negociar UTF-8

    # ------------------------------------------------------------- conexión
    def conectar(self):
        """Abre la conexión según el modo. Devuelve el resumen del contrato.

        En dos fases a propósito: _abrir() deja el canal listo (socket + AUTH
        TLS) sin haber dicho quiénes somos, y _sesion() ya manda credenciales.
        Así el reintento en plano del modo 'auto' solo puede dispararlo un
        AUTH TLS rechazado; si se dejara dentro del try, un 530 de login haría
        que usuario y clave se reenviaran EN CLARO por la red.
        """
        if self.cifrado == "auto":
            try:
                self._abrir("explicito")
            except _SinAuthTls:
                # el servidor no admite AUTH TLS -> se reintenta en plano. Un
                # 5xx en el saludo NO pasa por aqui: seria mandar la clave en
                # claro por un rechazo pasajero.
                self._cerrar_silencio()
                self._abrir("ninguno")
            # el modo queda resuelto: una reconexión a mitad de escaneo no
            # debe volver a negociar (y menos caer a plano sin enterarnos)
            self.cifrado = "explicito" if self.tls else "ninguno"
        else:
            self._abrir(self.cifrado)
        self._sesion()
        return {
            "bienvenida": self.bienvenida,
            "tls": self.tls,
            "mlsd": self.mlsd_ok,
            "utf8": self.utf8,
        }

    def _abrir(self, cif):
        """Fase 1: crea el objeto, conecta el socket y, si toca, AUTH TLS.

        El objeto se guarda en ``self.ftp`` nada más crearlo: si el intento
        falla, _cerrar_silencio() tiene que poder cerrar de verdad ese socket
        (si no, el servidor sigue contando la conexión zombi y responde 421 al
        segundo intento en los que limitan conexiones por IP).
        """
        self._feat = set()
        self.utf8 = False
        self.mlsd_ok = False
        self.bienvenida = ""
        puerto = self._puerto_efectivo(cif)

        if cif == "implicito":
            ftp = _FtpsImplicito(timeout=self.timeout)
            ftp.context = self._contexto()
        elif cif == "explicito":
            ftp = _FtpsExplicito(timeout=self.timeout)
            ftp.context = self._contexto()
        else:                           # ninguno
            ftp = ftplib.FTP(timeout=self.timeout)
        ftp.encoding = "latin-1"        # hasta que se negocie UTF-8
        self.ftp = ftp
        self.tls = cif in ("explicito", "implicito")

        ftp.connect(self.host, puerto)
        if cif == "explicito":
            try:
                ftp.auth()              # AUTH TLS sobre el canal de control
            except ftplib.error_perm as e:
                raise _SinAuthTls(str(e))

    def _sesion(self):
        """Fase 2: saludo, FEAT, UTF-8, login, PROT P y FEAT post-login."""
        ftp = self.ftp
        self.bienvenida = (ftp.welcome or "").strip()

        # FEAT antes del login para negociar UTF-8 (RFC 2640).
        self._leer_feat()
        self._negociar_utf8()

        ftp.login(self.usuario, self.clave)
        if self.tls:
            ftp.prot_p()                # canal de datos cifrado

        # algunos servidores solo anuncian MLSD/UTF8 tras el login: de ahí que
        # se relea FEAT y se reintente la negociación (es idempotente)
        self._leer_feat()
        self._negociar_utf8()
        self.mlsd_ok = ("MLSD" in self._feat) or ("MLST" in self._feat)

    def _negociar_utf8(self):
        """OPTS UTF8 ON si FEAT lo anuncia y no está echado el cerrojo.

        Idempotente: se llama tras el FEAT pre-login y tras el post-login. El
        cerrojo ``_sin_utf8`` lo pone el walk cuando el canal de datos escupe
        bytes que no son UTF-8 (nombres latin-1 en servidores viejos): sin él,
        la reconexión volvería a pedir UTF-8 y a estrellarse igual.
        """
        if self.utf8 or self._sin_utf8 or "UTF8" not in self._feat:
            return
        try:
            self.ftp.sendcmd("OPTS UTF8 ON")
            self.ftp.encoding = "utf-8"
            # reabrir el fichero de control con la nueva codificación
            # backslashreplace: un 230/250/257 en latin-1 no revienta, y dos
            # rutas distintas siguen siendolo para el detector de ciclos
            self.ftp.file = self.ftp.sock.makefile(
                "r", encoding="utf-8", errors="backslashreplace")
            self.utf8 = True
        except ftplib.all_errors:
            self.utf8 = False

    def _leer_feat(self):
        try:
            resp = self.ftp.sendcmd("FEAT")
        except ftplib.all_errors:
            return
        for linea in resp.splitlines():
            t = linea.strip().upper()
            if not t or t.startswith("211"):   # cabecera/cierre del bloque
                continue
            self._feat.add(t.split()[0])

    def _contexto(self):
        ctx = ssl.create_default_context()
        if not self.verificar_tls:
            # los FTPS con certificado casero son mayoría: por defecto no se
            # verifica ni hostname ni cadena.
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        return ctx

    def _puerto_efectivo(self, cif):
        if self.puerto:
            try:
                return int(self.puerto)
            except (TypeError, ValueError):
                pass
        return 990 if cif == "implicito" else 21

    def cerrar(self):
        try:
            if self.ftp is not None:
                try:
                    self.ftp.quit()
                except Exception:
                    self.ftp.close()
        finally:
            self.ftp = None

    def _cerrar_silencio(self):
        try:
            if self.ftp is not None:
                self.ftp.close()
        except Exception:
            pass
        self.ftp = None

    def _reconectar(self):
        self._cerrar_silencio()
        self.conectar()

    # ------------------------------------------------------------- listados
    def muestra_raiz(self, ruta="/", limite=20):
        """Primeros nombres de la ruta (para la conexión de prueba)."""
        raiz = self._norm_raiz(ruta)
        try:
            self._entrar(raiz)
        except ftplib.error_perm as e:
            raise ErrorRuta("no se pudo entrar en %s (%s)"
                            % (raiz, _resumen_ftp(e)))
        metodo = "mlsd" if self.mlsd_ok else "list"
        try:
            crudas = self._listar_cwd(metodo)
        except ftplib.error_perm:
            crudas = self._listar_cwd("list") if metodo == "mlsd" else []
        return [c[0] for c in crudas][:limite]

    def listar_arbol(self, ruta_raiz="/", progreso=None,
                     tope_entradas=500000, tope_prof=25):
        """Recorre el árbol y devuelve (entradas, metodo, ilistables).

        Iterativo con pila y CWD-primero: se entra en cada carpeta con CWD y
        se lista sin argumento, que es lo único que todos los servidores
        entienden igual (con la ruta como argumento de MLSD/LIST hay réplicas
        —rediris, sin ir más lejos— que sueltan 550 o listan vacío). El PWD
        canónico tras cada CWD hace de detector de ciclos, así que los enlaces
        a carpetas SÍ se recorren (los mirrors suelen ser symlinks) sin
        peligro de bucle. Si no se puede entrar en la raíz, ErrorRuta: una
        primera foto vacía por ruta mala sería mentira. Reconecta hasta 3
        veces si la conexión se cae, continuando por los directorios
        pendientes. `progreso(dirs, entradas)` se invoca cada ~20 directorios.

        `ilistables` son las rutas RELATIVAS (mismo criterio que Entrada.ruta)
        de las carpetas que existían pero no se dejaron listar (550 al CWD o
        al listado), más la marca "*TRUNCADO*" si se alcanzó `tope_entradas`.
        El store las necesita para no dar por borrado todo lo que colgaba de
        ellas: un 550 pasajero en un subdirectorio grande grabaría miles de
        bajas falsas. Los enlaces que fallan no cuentan: que un enlace a
        archivo o roto no admita CWD es lo normal, no una carpeta perdida.
        """
        if self.ftp is None:
            raise RuntimeError("no conectado")

        raiz = self._norm_raiz(ruta_raiz)
        metodo = "mlsd" if self.mlsd_ok else "list"
        utf8_ini = self.utf8
        degradado = False               # ¿bajamos de mlsd a list? (no vuelve)

        entradas = []
        encolados = set([raiz])         # rutas ya encoladas
        procesados = set()              # PWDs canónicos ya listados (ciclos)
        # (ruta, profundidad, tipo). Los enlaces esperan a que no queden
        # carpetas reales: si no, un enlace nuevo a una carpeta vigilada se
        # quedaria con su contenido y se grabarian altas y bajas falsas.
        pila = [(raiz, 0, "d")]
        enlaces = []
        dirs_hechos = 0
        reconexiones = 0
        ilistables = []

        def vaciar():
            """Deja el recorrido como al principio, para rehacerlo entero."""
            nonlocal dirs_hechos
            for c in (entradas, encolados, procesados, pila, enlaces,
                      ilistables):
                c.clear()
            encolados.add(raiz)
            pila.append((raiz, 0, "d"))
            dirs_hechos = 0

        def reiniciar_si_cambian():
            """Tras reconectar: ¿el servidor nos da otras capacidades?

            Si cambia el método (mlsd/list) o la codificación, seguir donde se
            quedó dejaría un snapshot híbrido: media foto con fechas MLSD (UTC
            del servidor) y media con fechas LIST, o media con los nombres en
            UTF-8 y media en mojibake. El diff siguiente lo leería como una
            avalancha de modificados y de altas/bajas falsas, así que sale más
            barato empezar de cero con las capacidades nuevas (las
            reconexiones gastadas no se perdonan: el tope sigue siendo 3).
            """
            nonlocal metodo, utf8_ini
            nuevo = "mlsd" if self.mlsd_ok else "list"
            if (nuevo == metodo or degradado) and self.utf8 == utf8_ini:
                return False
            if not degradado:
                metodo = nuevo
            utf8_ini = self.utf8
            vaciar()
            return True

        while pila or enlaces:
            ruta_abs, prof, tipo_padre = (pila or enlaces).pop()
            try:
                real = self._entrar(ruta_abs)
            except ftplib.error_perm as e:
                # No se puede entrar: sin permiso, enlace roto o enlace a
                # archivo. Si falla la propia raíz, el escaneo es un error.
                if ruta_abs == raiz:
                    raise ErrorRuta("no se pudo entrar en %s (%s)"
                                    % (raiz, _resumen_ftp(e)))
                if tipo_padre == "d":
                    ilistables.append(self._rel_de(raiz, ruta_abs))
                continue
            except (ftplib.error_temp, ftplib.error_proto, OSError, EOFError):
                if reconexiones >= 3:
                    raise
                reconexiones += 1
                self._reconectar()
                if reiniciar_si_cambian():
                    continue
                pila.append((ruta_abs, prof, tipo_padre))
                continue

            if real in procesados:
                continue                # ya listado por otro camino (ciclo)

            try:
                crudas = self._listar_cwd(metodo,
                                          tope_entradas - len(entradas))
            except _TopeAlcanzado:
                # listado enorme o sin fin: la conexión queda a medias, así
                # que se corta sin QUIT
                self._cerrar_silencio()
                ilistables.append("*TRUNCADO*")
                break
            except _FormatoDesconocido:
                if ruta_abs == raiz:
                    raise ErrorRuta("formato de listado no reconocido en %s"
                                    % raiz)
                if tipo_padre == "d":
                    ilistables.append(self._rel_de(raiz, ruta_abs))
                continue
            except ftplib.error_perm as e:
                # Si el servidor mintió sobre MLSD (orden no admitida, o falla
                # ya en la raíz) se pasa a LIST y se empieza de nuevo: media
                # foto con cada método mezclaría fechas. Un 550 en otra
                # carpeta es falta de permiso: carpeta ilistable y se sigue.
                if metodo == "mlsd" and (ruta_abs == raiz or
                                         str(e)[:3] in _MLSD_NO_ADMITIDO):
                    metodo, degradado = "list", True
                    vaciar()
                    continue
                if ruta_abs == raiz:
                    raise ErrorRuta("no se pudo listar %s (%s)"
                                    % (raiz, _resumen_ftp(e)))
                if tipo_padre == "d":
                    ilistables.append(self._rel_de(raiz, ruta_abs))
                continue
            except UnicodeDecodeError:
                # nombre que no es UTF-8 (latin-1 de toda la vida) con el canal
                # en modo estricto: no está en ftplib.all_errors y se llevaría
                # por delante el escaneo... y todos los futuros, porque el
                # fichero sigue ahí. Se echa el cerrojo y se rehace en latin-1.
                if reconexiones >= 3:
                    raise
                reconexiones += 1
                self._sin_utf8 = True
                self._reconectar()
                if reiniciar_si_cambian():
                    continue
                pila.append((ruta_abs, prof, tipo_padre))
                continue
            except (ftplib.error_temp, ftplib.error_proto, OSError, EOFError):
                # caída de conexión: reconectar y reintentar este directorio
                if reconexiones >= 3:
                    raise
                reconexiones += 1
                self._reconectar()
                if reiniciar_si_cambian():
                    continue
                pila.append((ruta_abs, prof, tipo_padre))
                continue

            procesados.add(real)
            dirs_hechos += 1
            corte = False
            for nombre, tipo, tam, fecha in crudas:
                if len(entradas) >= tope_entradas:
                    corte = True
                    break
                rel = self._rel(raiz, ruta_abs, nombre)
                entradas.append(Entrada(rel, tipo, tam, fecha))
                # carpetas y enlaces se encolan; si un enlace apunta a un
                # archivo, su CWD fallará y se salta solo
                if tipo in ("d", "l") and prof < tope_prof:
                    hijo = self._unir(ruta_abs, nombre)
                    if hijo not in encolados:
                        encolados.add(hijo)
                        (pila if tipo == "d" else enlaces).append(
                            (hijo, prof + 1, tipo))
            if corte:
                # foto incompleta: que el store no la tome por buena
                ilistables.append("*TRUNCADO*")
                break

            if progreso and dirs_hechos % 20 == 0:
                _avisar(progreso, dirs_hechos, len(entradas))

        if progreso:
            _avisar(progreso, dirs_hechos, len(entradas))

        entradas.sort(key=lambda e: e.ruta)
        return entradas, metodo, ilistables

    def _entrar(self, ruta_abs):
        """CWD a la ruta y PWD canónico (lo que usa el detector de ciclos)."""
        self.ftp.cwd(ruta_abs)
        try:
            return self.ftp.pwd()
        except ftplib.error_perm:
            return ruta_abs

    def _listar_cwd(self, metodo, tope=500000):
        """Lista el directorio ACTUAL, sin argumento: eso lo entienden todos.

        Devuelve [(nombre, tipo, tam, fecha), ...]. El tope se mira según
        llegan las líneas (de ahí que MLSD no use ftplib.mlsd(), que las
        acumula todas antes): un servidor que no acaba nunca llenaría la
        memoria. Se dejan de margen las líneas que no son entradas.
        """
        lineas = []

        def recibir(linea):
            if len(lineas) >= tope + _MARGEN_LINEAS:
                raise _TopeAlcanzado()
            lineas.append(linea)

        try:
            self.ftp.retrlines("MLSD" if metodo == "mlsd" else "LIST", recibir)
        except ftplib.error_temp as e:
            # «450 No files found»: así dicen algunos que está vacía
            if str(e).startswith("450") and "no files" in str(e).lower():
                return []
            raise
        salida = []
        if metodo == "mlsd":
            for ln in lineas:
                hechos, _sep, nombre = ln.rstrip("\r\n").partition(" ")
                facts = {}
                for hecho in hechos[:-1].split(";"):
                    clave, _igual, valor = hecho.partition("=")
                    facts[clave.lower()] = valor
                r = parsear_mlsd(nombre, facts)
                if r is not None:
                    salida.append((nombre,) + tuple(r))
            return salida
        raras = 0
        for ln in lineas:
            r = parsear_linea_list(ln)
            if r is not None:
                salida.append(r)
            elif not _linea_sin_entrada(ln):
                raras += 1
        if raras and not salida:
            raise _FormatoDesconocido("formato de listado no reconocido")
        return salida

    # --------------------------------------------------------------- rutas
    def _norm_raiz(self, ruta):
        r = (ruta or "/").strip()
        if not r.startswith("/"):
            r = "/" + r
        if len(r) > 1 and r.endswith("/"):
            r = r.rstrip("/") or "/"
        return r

    def _unir(self, base, nombre):
        return base + nombre if base.endswith("/") else base + "/" + nombre

    def _rel(self, raiz, ruta_abs, nombre):
        return self._rel_de(raiz, self._unir(ruta_abs, nombre))

    def _rel_de(self, raiz, absoluto):
        """Ruta absoluta -> relativa a la raíz vigilada (criterio Entrada.ruta)."""
        if raiz == "/":
            return absoluto[1:]
        if absoluto.startswith(raiz + "/"):
            return absoluto[len(raiz) + 1:]
        if absoluto == raiz:
            return ""
        return absoluto.lstrip("/")


def _avisar(progreso, dirs, entradas):
    try:
        progreso(dirs, entradas)
    except Exception:
        pass


# --------------------------------------------------------------- prueba
def probar(campos):
    """Conexión de prueba sin guardar nada. Devuelve el dict del contrato."""
    vacio = {"bienvenida": "", "tls": False, "mlsd": False, "muestra": []}
    try:
        cli = ClienteFtp(
            host=campos.get("host", ""),
            puerto=campos.get("puerto"),
            cifrado=campos.get("cifrado", "ninguno"),
            usuario=campos.get("usuario", ""),
            clave=campos.get("clave", ""),
            anonimo=bool(campos.get("anonimo", True)),
            verificar_tls=bool(campos.get("verificar_tls", False)),
            timeout=15,
        )
        info = cli.conectar()
    except Exception as e:
        salida = {"ok": False, "mensaje": mensaje_error(e)}
        salida.update(vacio)
        return salida

    muestra = []
    problema = None
    try:
        muestra = cli.muestra_raiz(campos.get("ruta") or "/")
    except Exception as e:
        # conecta pero la ruta no se deja listar: eso al usuario le importa
        # ANTES de guardar el servidor, no después con escaneos en error
        problema = mensaje_error(e)
    finally:
        cli.cerrar()

    return {
        "ok": problema is None,
        "mensaje": ("conexión correcta" if problema is None
                    else "conecta, pero la ruta falla: " + problema),
        "bienvenida": info["bienvenida"],
        "tls": info["tls"],
        "mlsd": info["mlsd"],
        "muestra": muestra,
    }


def _resumen_ftp(exc):
    """Primera línea de una respuesta FTP de error, recortada."""
    return str(exc).strip().splitlines()[0][:90] if str(exc).strip() else "?"


def mensaje_error(exc):
    """Traduce una excepción a un mensaje humano corto en español."""
    if isinstance(exc, ErrorRuta):
        return str(exc)
    if isinstance(exc, ftplib.error_perm):
        txt = str(exc).strip()
        if txt.startswith("530"):
            return "login rechazado (530)"
        codigo = txt[:3] if txt[:3].isdigit() else ""
        return "rechazado por el servidor" + ((" (%s)" % codigo) if codigo else "")
    if isinstance(exc, socket.timeout):
        return "no se pudo conectar: timeout"
    if isinstance(exc, socket.gaierror):
        return "host no encontrado"
    if isinstance(exc, ConnectionRefusedError):
        return "conexión rechazada"
    if isinstance(exc, ssl.SSLError):
        return "fallo TLS: " + str(exc)[:60]
    if isinstance(exc, ftplib.error_temp):
        return "error temporal del servidor: " + str(exc)[:60]
    if isinstance(exc, EOFError):
        return "el servidor cortó la conexión"
    if isinstance(exc, OSError):
        detalle = str(exc)
        return "no se pudo conectar" + ((": " + detalle[:60]) if detalle else "")
    return "error: " + str(exc)[:80]
