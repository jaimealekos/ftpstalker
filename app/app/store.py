#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SQLite de ftpstalker: servidores, escaneos, snapshots y cambios.

- Una conexion unica (check_same_thread=False) con un threading.Lock: todo
  acceso serializado, WAL y foreign_keys activos. Suficiente de sobra para
  un panel personal con 3 escaneos simultaneos.
- Un snapshot es el listado completo comprimido: zlib de NDJSON utf-8, una
  linea por entrada, ordenado por ruta (diffs y compresion estables).
- El motor de diff vive aqui: cerrar un escaneo y comparar() dos escaneos
  cualesquiera usan exactamente el mismo codigo.
- Un escaneo con carpetas ilistables (550 al CWD o al listado) o truncado
  por tope NO entra al historico si el snapshot previo conocia algo de lo
  que falta: se cierra en error y el snapshot de referencia no se toca
  (ver cerrar_escaneo_ok). Sin eso, un 550 pasajero grabaria miles de
  borrados falsos para siempre (la tabla cambios no se poda nunca).
- Historico eterno: escaneos y cambios no se podan nunca (ocupan poco).
  Los snapshots si (ajuste retencion_snapshots, "0" = ilimitado), pero
  jamas el referenciado por el ultimo escaneo de cada servidor; los
  escaneos viejos que referenciaban un snapshot podado quedan con
  snapshot_id NULL.
- prog se guarda como TEXT JSON y se devuelve ya parseado (dict). La clave
  FTP jamas sale por listar_servidores()/servidor(): solo por
  servidor_con_clave(), que es para el escaner y para probar conexion.
- Las claves FTP se guardan cifradas (app.cifrado) con el id de la fila como
  contexto. Sin cifrador se abre y se lee lo demas, pero no se guarda ni se
  descifra una clave. Al abrir con cifrador se migran las claves viejas en
  claro y se limpian las paginas libres del SQLite.
"""

import json
import os
import sqlite3
import threading
import time
import zlib

from .cifrado import ErrorCifrado, MENSAJE_SIN_LLAVE, esta_cifrado

ESQUEMA = """
CREATE TABLE IF NOT EXISTS servidores (
  id INTEGER PRIMARY KEY,
  nombre TEXT NOT NULL,
  host TEXT NOT NULL,
  puerto INTEGER,                    -- NULL = por defecto (990 implicito, 21 resto)
  cifrado TEXT NOT NULL DEFAULT 'ninguno',  -- ninguno|explicito|implicito|auto
  verificar_tls INTEGER NOT NULL DEFAULT 0,
  anonimo INTEGER NOT NULL DEFAULT 1,
  usuario TEXT NOT NULL DEFAULT '',
  clave TEXT NOT NULL DEFAULT '',
  ruta TEXT NOT NULL DEFAULT '/',
  activo INTEGER NOT NULL DEFAULT 1, -- 0 = planificador en pausa
  prog TEXT NOT NULL,                -- JSON de programacion
  creado INTEGER NOT NULL);

CREATE TABLE IF NOT EXISTS escaneos (
  id INTEGER PRIMARY KEY,
  servidor_id INTEGER NOT NULL REFERENCES servidores(id) ON DELETE CASCADE,
  inicio INTEGER NOT NULL, fin INTEGER,
  estado TEXT NOT NULL,              -- corriendo|ok|error|primero
  motivo TEXT NOT NULL DEFAULT 'programado',   -- programado|manual|recuperado
  num_archivos INTEGER, num_dirs INTEGER, bytes_total INTEGER,
  nuevos INTEGER, borrados INTEGER, modificados INTEGER,
  error TEXT,
  snapshot_id INTEGER REFERENCES snapshots(id));

CREATE TABLE IF NOT EXISTS snapshots (
  id INTEGER PRIMARY KEY,
  servidor_id INTEGER NOT NULL REFERENCES servidores(id) ON DELETE CASCADE,
  creado INTEGER NOT NULL,
  metodo TEXT NOT NULL,              -- mlsd|list
  num_archivos INTEGER NOT NULL, num_dirs INTEGER NOT NULL,
  bytes_total INTEGER NOT NULL,
  datos BLOB NOT NULL);              -- zlib(NDJSON utf-8, ordenado por ruta)

CREATE TABLE IF NOT EXISTS cambios (
  id INTEGER PRIMARY KEY,
  escaneo_id INTEGER NOT NULL REFERENCES escaneos(id) ON DELETE CASCADE,
  servidor_id INTEGER NOT NULL,
  ruta TEXT NOT NULL,                -- ruta completa relativa a la raiz vigilada
  carpeta TEXT NOT NULL,             -- dirname de ruta ('' si raiz)
  nombre TEXT NOT NULL,              -- basename
  tipo TEXT NOT NULL,                -- N|B|M  (nuevo, borrado, modificado)
  es_dir INTEGER NOT NULL DEFAULT 0,
  tam_antes INTEGER, tam_despues INTEGER,
  fecha_antes TEXT, fecha_despues TEXT);

CREATE TABLE IF NOT EXISTS ajustes (clave TEXT PRIMARY KEY, valor TEXT NOT NULL);

CREATE INDEX IF NOT EXISTS idx_cambios_escaneo ON cambios(escaneo_id);
CREATE INDEX IF NOT EXISTS idx_cambios_srv ON cambios(servidor_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_cambios_ruta ON cambios(servidor_id, ruta);
CREATE INDEX IF NOT EXISTS idx_escaneos_srv ON escaneos(servidor_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_snapshots_srv ON snapshots(servidor_id, id DESC);
"""

# campos de servidores que crear/editar aceptan del panel
CAMPOS_SERVIDOR = ("nombre", "host", "puerto", "cifrado", "verificar_tls",
                   "anonimo", "usuario", "clave", "ruta", "activo", "prog")

RETENCION_DEFECTO = 90

# Hueco aproximado que ocupa una fila aparte de su texto (columnas numericas
# y la propia fila): solo para la estimacion de espacio_por_servidor().
BYTES_FILA_CAMBIO = 48
BYTES_FILA_ESCANEO = 96

# marca especial que el cliente FTP mete en `ilistables` cuando el walk
# corto por tope_entradas: el listado no esta completo, aunque no falle
# ninguna carpeta concreta.
MARCA_TRUNCADO = "*TRUNCADO*"


# ------------------------------------------------------------ motor de diff
def _partir_ruta(ruta):
    """'sub/carpeta/f.txt' -> ('sub/carpeta', 'f.txt'); raiz -> ('', nombre)."""
    if "/" in ruta:
        return tuple(ruta.rsplit("/", 1))
    return ("", ruta)


def _cambio(ruta, tipo, tipo_entrada, tam_a, tam_d, fecha_a, fecha_d):
    carpeta, nombre = _partir_ruta(ruta)
    return {"ruta": ruta, "carpeta": carpeta, "nombre": nombre, "tipo": tipo,
            "es_dir": 1 if tipo_entrada == "d" else 0,
            "tam_antes": tam_a, "tam_despues": tam_d,
            "fecha_antes": fecha_a, "fecha_despues": fecha_d}


def _fechas_iguales(a, b):
    """Compara fechas texto truncadas a la precision menor de las dos.

    Formatos: "YYYY-MM-DD", "YYYY-MM-DD HH:MM" o "YYYY-MM-DD HH:MM:SS";
    truncar por longitud corta exactamente la precision sobrante.
    """
    n = min(len(a), len(b))
    return a[:n] == b[:n]


def _diff(viejo, nuevo, ignorar_fechas):
    """Diff entre dos mapas ruta -> (tipo, tam, fecha).

    N: solo en el nuevo. B: solo en el viejo. M: en ambos con tipo 'f' y
    tamano distinto o fecha distinta (regla de precision). Carpetas y
    enlaces nunca generan M; si una ruta cambia de naturaleza (archivo <->
    carpeta) se registra como B + N. Con ignorar_fechas (metodos de listado
    distintos, o fecha None en algun lado) manda solo el tamano.
    Devuelve lista de dicts con la forma de las filas de `cambios`.
    """
    cambios = []
    for ruta in nuevo:
        tipo_n, tam_n, fecha_n = nuevo[ruta]
        if ruta not in viejo:
            cambios.append(_cambio(ruta, "N", tipo_n, None, tam_n, None, fecha_n))
            continue
        tipo_v, tam_v, fecha_v = viejo[ruta]
        if tipo_v != tipo_n:
            cambios.append(_cambio(ruta, "B", tipo_v, tam_v, None, fecha_v, None))
            cambios.append(_cambio(ruta, "N", tipo_n, None, tam_n, None, fecha_n))
            continue
        if tipo_n != "f":
            continue
        tam_dist = tam_v is not None and tam_n is not None and tam_v != tam_n
        fecha_dist = (not ignorar_fechas and fecha_v is not None and
                      fecha_n is not None and
                      not _fechas_iguales(fecha_v, fecha_n))
        if tam_dist or fecha_dist:
            cambios.append(
                _cambio(ruta, "M", "f", tam_v, tam_n, fecha_v, fecha_n))
    for ruta in viejo:
        if ruta not in nuevo:
            tipo_v, tam_v, fecha_v = viejo[ruta]
            cambios.append(_cambio(ruta, "B", tipo_v, tam_v, None, fecha_v, None))
    cambios.sort(key=lambda c: (c["ruta"], c["tipo"]))
    return cambios


def _bajo(ruta, prefijo):
    """True si `ruta` cuelga DE DENTRO de la carpeta `prefijo`.

    La propia carpeta no cuenta: si el snapshot previo solo conocia el
    directorio (p.ej. un lost+found que nunca se deja listar), no hay nada
    que se vaya a echar en falta. Se compara por segmentos: 'foto' NO casa
    con 'fotos/x.jpg'. Prefijo vacio = la raiz vigilada entera, casa con todo.
    """
    if not prefijo:
        return True
    return ruta.startswith(prefijo + "/")


def _norm_host(host):
    """Host normalizado para comparar cambios: sin espacios y en minusculas."""
    return "".join(str(host or "").split()).lower()


def _norm_ruta(ruta):
    """Ruta normalizada: con '/' inicial y sin '/' final (raiz = '/')."""
    r = (str(ruta) if ruta is not None else "").strip()
    if not r.startswith("/"):
        r = "/" + r
    if len(r) > 1:
        r = r.rstrip("/") or "/"
    return r


def _motivo_descarte(rutas_viejas, ilistables):
    """Mensaje de descarte si el listado nuevo no es comparable, o None.

    `ilistables` son las carpetas que existian pero no se pudieron listar
    (550 al CWD o al LIST) mas, si el walk corto por tope, MARCA_TRUNCADO.
    Si el snapshot previo conocia algo que cuelga de una de ellas, el diff
    lo veria como borrado: miles de borrados falsos en un historico que no
    se poda nunca, y ademas un snapshot mutilado como nueva referencia.
    En ese caso el escaneo entero se tira.
    """
    marcas = list(ilistables or ())
    if MARCA_TRUNCADO in marcas:
        return ("listado truncado: escaneo descartado para no falsear"
                " el histórico")
    prefijos = [str(m).strip("/") for m in marcas]
    if not prefijos:
        return None
    for ruta in rutas_viejas:
        for prefijo in prefijos:
            if _bajo(ruta, prefijo):
                n = len(prefijos)
                return ("no se pudo listar %d carpeta%s: escaneo descartado"
                        " para no falsear el histórico"
                        % (n, "" if n == 1 else "s"))
    return None


# ---------------------------------------------------------------- snapshots
def _empaquetar(entradas):
    """Lista de (ruta, tipo, tam, fecha) -> blob zlib NDJSON ordenado por ruta."""
    lineas = []
    for e in sorted(entradas, key=lambda x: x[0]):
        lineas.append(json.dumps(
            {"r": e[0], "t": e[1], "s": e[2], "m": e[3]}, ensure_ascii=False))
    return zlib.compress("\n".join(lineas).encode("utf-8"))


def _desempaquetar(blob):
    """Blob de snapshot -> mapa ruta -> (tipo, tam, fecha), en orden de ruta."""
    mapa = {}
    # split("\n") y no splitlines(): U+0085 y U+2028 son separadores para
    # splitlines() y partirian en dos una linea JSON con ese nombre.
    for linea in zlib.decompress(blob).decode("utf-8").split("\n"):
        if not linea:
            continue
        d = json.loads(linea)
        mapa[d["r"]] = (d["t"], d.get("s"), d.get("m"))
    return mapa


def _como_like(q):
    """Texto libre -> patron LIKE %...% con comodines escapados."""
    q = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return "%" + q + "%"


class Store(object):
    """BD de ftpstalker. Abre/crea el fichero y migra el esquema (idempotente)."""

    def __init__(self, datadir, cifrador=None):
        os.makedirs(datadir, mode=0o700, exist_ok=True)
        self.ruta = os.path.join(datadir, "ftpstalker.db")
        self._cifrador = cifrador
        self._lock = threading.Lock()
        self._con = sqlite3.connect(self.ruta, timeout=60,
                                    check_same_thread=False)
        self._con.row_factory = sqlite3.Row
        self._con.execute("PRAGMA journal_mode=WAL")
        self._con.execute("PRAGMA busy_timeout=60000")
        self._con.execute("PRAGMA foreign_keys=ON")
        # Que todo borrado o sobrescritura de una clave vieja la ponga a cero
        # en la pagina, no solo la quite del arbol.
        self._con.execute("PRAGMA secure_delete=ON")
        with self._con:
            self._con.executescript(ESQUEMA)
            # Si el proceso murio a mitad de escaneo, la fila quedo en
            # 'corriendo' para siempre: al abrir se convierte en error.
            self._con.execute(
                "UPDATE escaneos SET estado='error', fin=?, "
                "error='interrumpido: el programa se paró a mitad de escaneo' "
                "WHERE estado='corriendo'", (int(time.time()),))
        self._permisos_privados()
        try:
            self._migrar_claves()
        except BaseException:
            self._con.close()
            raise
        self._permisos_privados()

    def _permisos_privados(self):
        """chmod 600 a la BD y sus anexos WAL: aun cifrados son secretos.

        SQLite crea el -wal y el -shm con los permisos del fichero de BD,
        asi que basta con hacerlo una vez tras crear/abrir. En Windows el
        chmod es casi decorativo; alli no hay NAS multiusuario que valga.
        """
        for sufijo in ("", "-wal", "-shm"):
            try:
                os.chmod(self.ruta + sufijo, 0o600)
            except OSError:
                pass

    def cerrar(self):
        """Cierra la conexion (parada limpia y tests)."""
        with self._lock:
            self._con.close()

    # ----------------------------------------------------------- cifrado
    def _limpieza_claves_pendiente(self):
        """True hasta que la limpieza se haya hecho una vez entera.

        Tambien en una BD sin claves vigentes: las de servidores ya borrados
        por una version anterior siguen en las paginas libres.
        """
        fila = self._con.execute(
            "SELECT valor FROM ajustes WHERE clave='limpieza_claves'"
        ).fetchone()
        return fila is None or fila["valor"] != "hecha"

    def _migrar_claves(self):
        """Cifra las claves viejas en claro y limpia las paginas del SQLite.

        La marca ajustes.limpieza_claves se escribe en la misma transaccion
        que los UPDATE: si el proceso muere antes del VACUUM, la proxima
        apertura ve la marca y repite la limpieza. Un corte nunca deja el
        texto viejo por las paginas libres ni a medias la migracion.
        """
        if self._cifrador is not None:
            filas = self._con.execute(
                "SELECT id, clave FROM servidores WHERE clave != ''"
            ).fetchall()
            a_cifrar = [(f["id"], f["clave"]) for f in filas
                        if not esta_cifrado(f["clave"])]
            if a_cifrar:
                with self._con:
                    self._con.execute(
                        "INSERT OR REPLACE INTO ajustes (clave, valor)"
                        " VALUES ('limpieza_claves', 'pendiente')")
                    for sid, clave in a_cifrar:
                        contexto = "servidores.clave:%d" % sid
                        cifrada = self._cifrador.cifrar(clave, contexto)
                        # Se comprueba antes de confirmar la transaccion: una
                        # llave que no sirve no deja la BD a medias.
                        if self._cifrador.descifrar(cifrada, contexto) != clave:
                            raise ErrorCifrado(
                                "No se pudo comprobar una contraseña cifrada "
                                "al migrar.")
                        self._con.execute(
                            "UPDATE servidores SET clave=? WHERE id=?",
                            (cifrada, sid))
            if self._limpieza_claves_pendiente():
                self._limpiar_claves()

    def _limpiar_claves(self):
        """Reconstruye la BD y vacia el WAL para que no quede texto viejo."""
        try:
            self._con.execute("VACUUM")
            ocupado = self._con.execute(
                "PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]
        except sqlite3.OperationalError as e:
            # Disco lleno o BD ocupada: las claves ya estan cifradas y el
            # programa puede trabajar; la marca hace que se repita al abrir.
            print("store: limpieza de contraseñas antiguas pendiente (%s); "
                  "se repite en el próximo arranque" % e, flush=True)
            return
        if ocupado:
            print("store: limpieza de contraseñas antiguas pendiente (base "
                  "de datos ocupada); se repite en el próximo arranque",
                  flush=True)
            return
        with self._con:
            self._con.execute(
                "INSERT OR REPLACE INTO ajustes (clave, valor)"
                " VALUES ('limpieza_claves', 'hecha')")

    def _clave_cifrada(self, sid, clave):
        if not clave:
            return ""
        if self._cifrador is None:
            raise ErrorCifrado(
                "No se puede guardar la contraseña: falta la llave de cifrado.")
        return self._cifrador.cifrar(clave, "servidores.clave:%d" % sid)

    # ------------------------------------------------------------ servidores
    def _fila_servidor(self, fila, con_clave=False):
        d = dict(fila)
        try:
            prog = json.loads(d["prog"])
        except (TypeError, ValueError):
            prog = {}
        d["prog"] = prog if isinstance(prog, dict) else {}
        if not con_clave:
            d.pop("clave", None)
        return d

    def _normalizar_campo(self, campo, valor):
        if campo == "prog" and isinstance(valor, (dict, list)):
            return json.dumps(valor, ensure_ascii=False)
        if campo in ("verificar_tls", "anonimo", "activo"):
            return int(bool(valor))
        if campo == "puerto":
            try:
                return int(valor) if valor not in (None, "") else None
            except (TypeError, ValueError):
                return None
        return valor

    def listar_servidores(self):
        with self._lock:
            filas = self._con.execute(
                "SELECT * FROM servidores ORDER BY id").fetchall()
        return [self._fila_servidor(f) for f in filas]

    def servidor(self, id):
        with self._lock:
            fila = self._con.execute(
                "SELECT * FROM servidores WHERE id=?", (id,)).fetchone()
        return self._fila_servidor(fila) if fila else None

    def servidor_con_clave(self, id):
        """Fila con la clave FTP descifrada: solo para el escaner y probar()."""
        with self._lock:
            fila = self._con.execute(
                "SELECT * FROM servidores WHERE id=?", (id,)).fetchone()
        if fila is None:
            return None
        datos = self._fila_servidor(fila, con_clave=True)
        clave = datos.get("clave") or ""
        if clave and esta_cifrado(clave):
            if self._cifrador is None:
                raise ErrorCifrado(MENSAJE_SIN_LLAVE)
            try:
                datos["clave"] = self._cifrador.descifrar(
                    clave, "servidores.clave:%d" % datos["id"])
            except ErrorCifrado:
                raise ErrorCifrado(MENSAJE_SIN_LLAVE)
        return datos

    def _ultimo_id(self, tabla, clave):
        """Mayor id usado en `tabla`, segun la tabla y el ajuste que lo guarda.

        Asume lock cogido. Sin clave guardada (BD anterior) vale MAX(id).
        """
        fila = self._con.execute(
            "SELECT COALESCE(MAX(id), 0) AS m FROM " + tabla).fetchone()
        maximo = fila["m"] if fila is not None else 0
        ajuste = self._con.execute(
            "SELECT valor FROM ajustes WHERE clave=?", (clave,)).fetchone()
        if ajuste is not None:
            try:
                maximo = max(maximo, int(ajuste["valor"]))
            except (TypeError, ValueError):
                pass
        return maximo

    def _siguiente_id(self, tabla, clave):
        """Id siguiente que no reutiliza los de filas ya borradas.

        Asume lock y transaccion abiertos: el ajuste se guarda en la misma
        transaccion que la fila nueva.
        """
        nuevo = self._ultimo_id(tabla, clave) + 1
        self._con.execute(
            "INSERT OR REPLACE INTO ajustes (clave, valor) VALUES (?,?)",
            (clave, str(nuevo)))
        return nuevo

    def _guardar_ultimos_ids(self):
        """Fija en ajustes el mayor id usado de servidores y escaneos.

        Asume lock y transaccion abiertos. Se llama antes de borrar un
        servidor (y sus escaneos en cascada) para que una BD anterior a las
        claves no reutilice un id que acaba de desaparecer de la tabla.
        """
        for tabla, clave in (("servidores", "ultimo_id_servidores"),
                             ("escaneos", "ultimo_id_escaneos")):
            self._con.execute(
                "INSERT OR REPLACE INTO ajustes (clave, valor) VALUES (?,?)",
                (clave, str(self._ultimo_id(tabla, clave))))

    def crear_servidor(self, campos):
        c = {k: self._normalizar_campo(k, campos.get(k))
             for k in CAMPOS_SERVIDOR if k in campos}
        with self._lock, self._con:
            sid = self._siguiente_id("servidores", "ultimo_id_servidores")
            clave = self._clave_cifrada(sid, c.get("clave") or "")
            self._con.execute(
                "INSERT INTO servidores (id, nombre, host, puerto, cifrado,"
                " verificar_tls, anonimo, usuario, clave, ruta, activo, prog,"
                " creado) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (sid, c.get("nombre") or "", c.get("host") or "", c.get("puerto"),
                 c.get("cifrado") or "ninguno", c.get("verificar_tls", 0),
                 c.get("anonimo", 1), c.get("usuario") or "",
                 clave, c.get("ruta") or "/",
                 c.get("activo", 1), c.get("prog") or "{}",
                 int(time.time())))
            return sid

    def editar_servidor(self, id, campos):
        """Actualiza solo los campos presentes; clave=='' conserva la anterior.

        Si cambia de verdad el host o la ruta, lo vigilado es otro arbol: el
        siguiente escaneo empieza referencia nueva (`referencia_<id>`), porque
        compararlo con la foto vieja grabaria altas y borrados falsos.
        """
        sets, valores = [], []
        for campo in CAMPOS_SERVIDOR:
            if campo not in campos:
                continue
            if campo == "clave" and not campos[campo]:
                continue  # '' o None = no tocar la guardada
            if campo == "clave":
                # Siempre se cifra lo que llega, aunque empiece por PREFIJO:
                # el prefijo solo lo mira la migracion, no el guardado.
                valor = self._clave_cifrada(id, campos[campo])
            else:
                valor = self._normalizar_campo(campo, campos[campo])
            sets.append("%s=?" % campo)
            valores.append(valor)
        if not sets:
            return
        valores.append(id)
        with self._lock, self._con:
            antes = self._con.execute(
                "SELECT host, ruta FROM servidores WHERE id=?",
                (id,)).fetchone()
            if antes is None:
                return
            self._con.execute(
                "UPDATE servidores SET %s WHERE id=?" % ", ".join(sets),
                valores)
            origen = [_norm_host(antes["host"]), _norm_ruta(antes["ruta"])]
            destino = [_norm_host(campos.get("host", antes["host"])),
                       _norm_ruta(campos.get("ruta", antes["ruta"]))]
            if origen != destino:
                self._cambiar_referencia(id, origen, destino)

    def _referencia(self, sid):
        """{"desde": id, "origen": [host, ruta]} del ultimo cambio, o None."""
        fila = self._con.execute(
            "SELECT valor FROM ajustes WHERE clave=?",
            ("referencia_%d" % sid,)).fetchone()
        return json.loads(fila["valor"]) if fila else None

    def _cambiar_referencia(self, sid, origen, destino):
        """Apunta desde que escaneo valen las fotos tras cambiar host o ruta.

        Deshacer el cambio antes de escanear lo anula: la foto que hay es la
        buena y empezar de cero perderia lo ocurrido desde ella. Asume lock y
        transaccion abiertos.
        """
        clave = "referencia_%d" % sid
        ref = self._referencia(sid)
        if ref and self._con.execute(
                "SELECT 1 FROM escaneos WHERE servidor_id=? AND id>?"
                " AND estado IN ('ok','primero','corriendo')",
                (sid, ref["desde"])).fetchone() is None:
            origen = ref["origen"]    # aun no hay foto del sitio intermedio
            if origen == destino:
                self._con.execute("DELETE FROM ajustes WHERE clave=?",
                                  (clave,))
                return
        self._con.execute(
            "INSERT OR REPLACE INTO ajustes (clave, valor) VALUES (?,?)",
            (clave, json.dumps({
                "desde": self._ultimo_id("escaneos", "ultimo_id_escaneos"),
                "origen": origen}, ensure_ascii=False)))

    def borrar_servidor(self, id):
        with self._lock, self._con:
            self._guardar_ultimos_ids()
            self._con.execute("DELETE FROM servidores WHERE id=?", (id,))
            self._con.execute("DELETE FROM ajustes WHERE clave=?",
                              ("referencia_%d" % id,))

    # -------------------------------------------------------------- escaneos
    def abrir_escaneo(self, servidor_id, motivo):
        with self._lock, self._con:
            eid = self._siguiente_id("escaneos", "ultimo_id_escaneos")
            self._con.execute(
                "INSERT INTO escaneos (id, servidor_id, inicio, estado,"
                " motivo) VALUES (?,?,?,'corriendo',?)",
                (eid, servidor_id, int(time.time()), motivo))
            return eid

    def cerrar_escaneo_error(self, escaneo_id, error):
        with self._lock, self._con:
            self._con.execute(
                "UPDATE escaneos SET fin=?, estado='error', error=?"
                " WHERE id=?", (int(time.time()), error, escaneo_id))

    def cerrar_escaneo_ok(self, escaneo_id, entradas, metodo, ilistables=()):
        """Persiste un escaneo terminado: diff, cambios, snapshot y poda.

        1) carga el snapshot del ultimo escaneo ok/primero del servidor
        2) si hay snapshot previo y el listado nuevo es incompleto en algo
           que ese snapshot conocia (carpetas de `ilistables`, o listado
           truncado), se descarta: se cierra en error y no se toca el
           snapshot de referencia. Sin snapshot previo (primer escaneo) o
           si lo ilistable no afecta a nada conocido, se sigue normal.
        3) diff -> filas en cambios
        4) si hay cambios, es el primero o cambio el metodo de listado,
           guarda snapshot nuevo; si no, reutiliza el snapshot_id anterior
        5) actualiza el escaneo (fin, estado, contadores) y poda retencion
        6) devuelve la fila del escaneo ya cerrada (con nuevos/borrados/...)
        """
        ahora = int(time.time())
        with self._lock:
            esc = self._con.execute(
                "SELECT * FROM escaneos WHERE id=?", (escaneo_id,)).fetchone()
            if esc is None:
                return None  # servidor borrado a mitad de escaneo
            sid = esc["servidor_id"]
            # Tras cambiar host o ruta solo cuentan las fotos posteriores al
            # cambio; un escaneo ya en curso entonces listaba el arbol viejo
            # y se sigue comparando con el.
            ref = self._referencia(sid)
            desde = ref["desde"] if ref and escaneo_id > ref["desde"] else 0
            previo = self._con.execute(
                "SELECT s.id, s.metodo, s.datos FROM escaneos e"
                " JOIN snapshots s ON s.id = e.snapshot_id"
                " WHERE e.servidor_id=? AND e.estado IN ('ok','primero')"
                " AND e.id>?"
                " ORDER BY e.id DESC LIMIT 1", (sid, desde)).fetchone()

            # listado incompleto sobre algo ya conocido -> escaneo a la basura
            viejo = None
            if previo is not None:
                viejo = _desempaquetar(previo["datos"])
                descarte = _motivo_descarte(viejo, ilistables)
                if descarte:
                    with self._con:
                        self._con.execute(
                            "UPDATE escaneos SET fin=?, estado='error',"
                            " error=? WHERE id=?",
                            (ahora, descarte, escaneo_id))
                    fila = self._con.execute(
                        "SELECT * FROM escaneos WHERE id=?",
                        (escaneo_id,)).fetchone()
                    return dict(fila)

            # mapa nuevo + contadores (archivos = todo lo que no es carpeta)
            nuevo = {}
            num_archivos = num_dirs = bytes_total = 0
            for e in entradas:
                ruta, tipo, tam, fecha = e[0], e[1], e[2], e[3]
                nuevo[ruta] = (tipo, tam, fecha)
                if tipo == "d":
                    num_dirs += 1
                else:
                    num_archivos += 1
                    if tam:
                        bytes_total += tam

            if previo is None:
                cambios, estado = [], "primero"
            else:
                cambios = _diff(viejo, nuevo, previo["metodo"] != metodo)
                estado = "ok"
            nuevos = sum(1 for c in cambios if c["tipo"] == "N")
            borrados = sum(1 for c in cambios if c["tipo"] == "B")
            modificados = sum(1 for c in cambios if c["tipo"] == "M")

            with self._con:
                # Se reutiliza el snapshot solo si ademas el metodo de
                # listado es el mismo: si el servidor paso de MLSD a LIST
                # hay que guardar uno nuevo aunque no haya cambios, o el
                # snapshot se quedaria con el metodo viejo para siempre y
                # las fechas se ignorarian en todos los escaneos futuros.
                if previo is not None and not cambios and \
                        previo["metodo"] == metodo:
                    snapshot_id = previo["id"]  # nada cambio: se reutiliza
                    nuevo_snapshot = False
                else:
                    cur = self._con.execute(
                        "INSERT INTO snapshots (servidor_id, creado, metodo,"
                        " num_archivos, num_dirs, bytes_total, datos)"
                        " VALUES (?,?,?,?,?,?,?)",
                        (sid, ahora, metodo, num_archivos, num_dirs,
                         bytes_total, _empaquetar(entradas)))
                    snapshot_id = cur.lastrowid
                    nuevo_snapshot = True
                self._con.executemany(
                    "INSERT INTO cambios (escaneo_id, servidor_id, ruta,"
                    " carpeta, nombre, tipo, es_dir, tam_antes, tam_despues,"
                    " fecha_antes, fecha_despues) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    [(escaneo_id, sid, c["ruta"], c["carpeta"], c["nombre"],
                      c["tipo"], c["es_dir"], c["tam_antes"], c["tam_despues"],
                      c["fecha_antes"], c["fecha_despues"]) for c in cambios])
                self._con.execute(
                    "UPDATE escaneos SET fin=?, estado=?, num_archivos=?,"
                    " num_dirs=?, bytes_total=?, nuevos=?, borrados=?,"
                    " modificados=?, error=NULL, snapshot_id=? WHERE id=?",
                    (ahora, estado, num_archivos, num_dirs, bytes_total,
                     nuevos, borrados, modificados, snapshot_id, escaneo_id))
                if nuevo_snapshot:
                    self._podar_snapshots(sid)
            fila = self._con.execute(
                "SELECT * FROM escaneos WHERE id=?", (escaneo_id,)).fetchone()
        return dict(fila)

    def _podar_snapshots(self, servidor_id):
        """Borra los snapshots del servidor que exceden la retencion.

        Nunca borra el snapshot referenciado por el ultimo escaneo de cada
        servidor. Los escaneos viejos que apuntaban a un snapshot podado
        quedan con snapshot_id NULL. Asume lock cogido y transaccion abierta.
        """
        fila = self._con.execute(
            "SELECT valor FROM ajustes WHERE clave='retencion_snapshots'"
        ).fetchone()
        try:
            retencion = int(fila["valor"]) if fila else RETENCION_DEFECTO
        except (TypeError, ValueError):
            retencion = RETENCION_DEFECTO
        if retencion <= 0:
            return  # "0" = ilimitado
        protegidos = set()
        for f in self._con.execute(
                "SELECT (SELECT snapshot_id FROM escaneos e"
                "         WHERE e.servidor_id = s.id"
                "           AND e.snapshot_id IS NOT NULL"
                "         ORDER BY e.id DESC LIMIT 1) AS ultimo"
                " FROM servidores s"):
            if f["ultimo"] is not None:
                protegidos.add(f["ultimo"])
        ids = [f["id"] for f in self._con.execute(
            "SELECT id FROM snapshots WHERE servidor_id=? ORDER BY id DESC",
            (servidor_id,))]
        sobran = [(i,) for i in ids[retencion:] if i not in protegidos]
        if sobran:
            self._con.executemany(
                "UPDATE escaneos SET snapshot_id=NULL WHERE snapshot_id=?",
                sobran)
            self._con.executemany(
                "DELETE FROM snapshots WHERE id=?", sobran)

    def escaneos(self, servidor_id, limite=50, antes_de=None):
        sql = "SELECT * FROM escaneos WHERE servidor_id=?"
        valores = [servidor_id]
        if antes_de is not None:
            sql += " AND id < ?"
            valores.append(antes_de)
        sql += " ORDER BY id DESC LIMIT ?"
        valores.append(limite)
        with self._lock:
            filas = self._con.execute(sql, valores).fetchall()
        return [dict(f) for f in filas]

    def escaneo(self, id):
        with self._lock:
            fila = self._con.execute(
                "SELECT * FROM escaneos WHERE id=?", (id,)).fetchone()
        return dict(fila) if fila else None

    def ultimo_escaneo(self, servidor_id):
        with self._lock:
            fila = self._con.execute(
                "SELECT * FROM escaneos WHERE servidor_id=?"
                " ORDER BY id DESC LIMIT 1", (servidor_id,)).fetchone()
        return dict(fila) if fila else None

    # --------------------------------------------------------------- cambios
    def cambios_de_escaneo(self, escaneo_id, limite=None):
        """Todas las filas de cambio de un escaneo, en orden de inserción."""
        sql = ("SELECT * FROM cambios WHERE escaneo_id=? ORDER BY id")
        valores = [escaneo_id]
        if limite is not None:
            sql += " LIMIT ?"
            valores.append(limite)
        with self._lock:
            filas = self._con.execute(sql, valores).fetchall()
        return [dict(f) for f in filas]

    def cambios(self, escaneo_id, tipo=None, q=None, limite=500, desde=0):
        cond = "escaneo_id=?"
        valores = [escaneo_id]
        if tipo:
            cond += " AND tipo=?"
            valores.append(tipo)
        if q:
            cond += " AND ruta LIKE ? ESCAPE '\\'"
            valores.append(_como_like(q))
        with self._lock:
            total = self._con.execute(
                "SELECT COUNT(*) AS n FROM cambios WHERE " + cond,
                valores).fetchone()["n"]
            filas = self._con.execute(
                "SELECT * FROM cambios WHERE " + cond +
                " ORDER BY carpeta, nombre LIMIT ? OFFSET ?",
                valores + [limite, desde]).fetchall()
        return {"total": total, "filas": [dict(f) for f in filas]}

    # ----------------------------------------------------- arbol e historial
    def _fotos(self, servidor_id, limite=200):
        """Cuerpo de fotos(): asume el cerrojo cogido (arbol() lo llama dentro)."""
        filas = self._con.execute(
            "SELECT id, fin, estado, num_archivos, num_dirs, bytes_total,"
            " nuevos, borrados, modificados FROM escaneos"
            " WHERE id IN (SELECT MIN(id) FROM escaneos"
            "               WHERE servidor_id=? AND estado IN ('ok','primero')"
            "                 AND snapshot_id IS NOT NULL"
            "               GROUP BY snapshot_id)"
            " ORDER BY id DESC LIMIT ?", (servidor_id, limite)).fetchall()
        return [dict(f) for f in filas]

    def fotos(self, servidor_id, limite=200):
        """Las fotos (snapshots) disponibles de un servidor, la ultima primero.

        [{"id", "fin", "estado", "num_archivos", "num_dirs", "bytes_total",
          "nuevos", "borrados", "modificados"}]  ('id' es el id de ESCANEO).

        Un escaneo sin cambios reutiliza el snapshot del anterior (ver
        cerrar_escaneo_ok), asi que varios escaneos comparten snapshot_id y
        son exactamente la MISMA foto: se devuelve una sola entrada por
        snapshot, la del escaneo MAS ANTIGUO del grupo. Es el que produjo esa
        foto y el unico cuyos contadores (+N -B ~M) la explican; con el mas
        reciente saldrian fotos en 0/0/0 que no cuentan nada de lo que se ve.
        """
        with self._lock:
            return self._fotos(servidor_id, limite)

    def arbol(self, servidor_id, ruta="", escaneo_id=None):
        """Hijos directos de la carpeta en una foto del servidor, dirs primero.

        `escaneo_id` None = la foto mas reciente (lo habitual); con un id,
        esa foto concreta, y None si ese escaneo no existe, no es de este
        servidor o ya no conserva snapshot (podado por retencion).

        Devuelve {"entradas", "escaneo": el USADO, "fotos": las disponibles}.
        Cada entrada lleva "cambio": en la foto mas reciente, el tipo del
        cambio mas reciente sobre esa ruta en los ultimos 5 escaneos; en una
        foto concreta, solo lo que cambio EN ese escaneo, que es justo lo que
        significa la foto ("que cambio en esta foto") y no arrastra cambios
        posteriores que esa foto ni siquiera conoce.
        """
        ruta = (ruta or "").strip("/")
        with self._lock:
            if escaneo_id is None:
                esc = self._con.execute(
                    "SELECT * FROM escaneos WHERE servidor_id=?"
                    " AND estado IN ('ok','primero')"
                    " AND snapshot_id IS NOT NULL"
                    " ORDER BY id DESC LIMIT 1", (servidor_id,)).fetchone()
            else:
                esc = self._con.execute(
                    "SELECT * FROM escaneos WHERE id=? AND servidor_id=?"
                    " AND snapshot_id IS NOT NULL",
                    (escaneo_id, servidor_id)).fetchone()
            if esc is None:
                return None
            snap = self._con.execute(
                "SELECT datos FROM snapshots WHERE id=?",
                (esc["snapshot_id"],)).fetchone()
            if snap is None:
                return None
            entradas = []
            for r, (t, s, m) in _desempaquetar(snap["datos"]).items():
                carpeta, nombre = _partir_ruta(r)
                if carpeta != ruta:
                    continue
                entradas.append({"ruta": r, "nombre": nombre, "tipo": t,
                                 "tam": s, "fecha": m, "cambio": None})
            entradas.sort(key=lambda e: (0 if e["tipo"] == "d" else 1,
                                         e["nombre"].lower(), e["nombre"]))
            if escaneo_id is None:
                ids = [f["id"] for f in self._con.execute(
                    "SELECT id FROM escaneos WHERE servidor_id=?"
                    " ORDER BY id DESC LIMIT 5", (servidor_id,))]
            else:
                ids = [esc["id"]]
            marcas = {}
            if ids:
                huecos = ",".join("?" * len(ids))
                for f in self._con.execute(
                        "SELECT ruta, tipo FROM cambios WHERE servidor_id=?"
                        " AND carpeta=? AND escaneo_id IN (%s)"
                        " ORDER BY id" % huecos,
                        [servidor_id, ruta] + ids):
                    marcas[f["ruta"]] = f["tipo"]  # el ultimo pisa
            for e in entradas:
                e["cambio"] = marcas.get(e["ruta"])
            fotos = self._fotos(servidor_id)
        return {"entradas": entradas, "escaneo": dict(esc), "fotos": fotos}

    def historia(self, servidor_id, ruta):
        """Cambios de esa ruta (mas reciente primero) con fecha del escaneo."""
        with self._lock:
            filas = self._con.execute(
                "SELECT c.*, e.fin AS fecha FROM cambios c"
                " JOIN escaneos e ON e.id = c.escaneo_id"
                " WHERE c.servidor_id=? AND c.ruta=? ORDER BY c.id DESC",
                (servidor_id, ruta)).fetchall()
        return [dict(f) for f in filas]

    def comparar(self, servidor_id, escaneo_a, escaneo_b):
        """Diff recalculado entre los snapshots de dos escaneos cualesquiera.

        Ordena para que `a` sea el mas viejo. None si algun escaneo no es
        del servidor o ya no conserva snapshot.
        """
        with self._lock:
            a = self._con.execute(
                "SELECT * FROM escaneos WHERE id=? AND servidor_id=?",
                (escaneo_a, servidor_id)).fetchone()
            b = self._con.execute(
                "SELECT * FROM escaneos WHERE id=? AND servidor_id=?",
                (escaneo_b, servidor_id)).fetchone()
            if a is None or b is None:
                return None
            if a["id"] > b["id"]:
                a, b = b, a
            snaps = []
            for esc in (a, b):
                if esc["snapshot_id"] is None:
                    return None
                snap = self._con.execute(
                    "SELECT metodo, datos FROM snapshots WHERE id=?",
                    (esc["snapshot_id"],)).fetchone()
                if snap is None:
                    return None
                snaps.append(snap)
            viejo = _desempaquetar(snaps[0]["datos"])
            nuevo = _desempaquetar(snaps[1]["datos"])
            cambios = _diff(viejo, nuevo,
                            snaps[0]["metodo"] != snaps[1]["metodo"])
        return {"cambios": cambios, "a": dict(a), "b": dict(b)}

    def racha(self, servidor_id, n=30):
        """Ultimos n escaneos ok/primero, en orden cronologico (sparkline)."""
        with self._lock:
            filas = self._con.execute(
                "SELECT id, fin, nuevos, borrados, modificados FROM escaneos"
                " WHERE servidor_id=? AND estado IN ('ok','primero')"
                " ORDER BY id DESC LIMIT ?", (servidor_id, n)).fetchall()
        return [dict(f) for f in reversed(filas)]

    def racha_errores(self, servidor_id, hasta_id):
        """Racha de escaneos en error consecutivos que acaba en hasta_id.

        Devuelve {"n": cuantos, "desde": inicio del primero o None}. Los
        'corriendo' y los errores 'interrumpido:' se ignoran como si no
        existieran (ni cuentan ni cortan la racha).
        """
        sql = (
            "SELECT estado, inicio FROM escaneos"
            " WHERE servidor_id=? AND id<=?"
            " AND estado!='corriendo'"
            " AND NOT (estado='error'"
            "          AND COALESCE(error,'') LIKE 'interrumpido:%')"
            " ORDER BY id DESC")
        n = 0
        desde = None
        with self._lock:
            cur = self._con.execute(sql, (servidor_id, hasta_id))
            while True:
                fila = cur.fetchone()
                if fila is None:
                    break
                if fila["estado"] != "error":
                    break
                n += 1
                desde = fila["inicio"]
        return {"n": n, "desde": desde if n else None}

    def escaneos_cambios_ensayo(self, servidor_ids, desde, limite=100):
        """Ultimos escaneos ok con cambios de esos servidores desde epoch."""
        ids = list(servidor_ids or ())
        if not ids:
            return []
        marcas = ",".join("?" * len(ids))
        sql = (
            "SELECT * FROM escaneos WHERE servidor_id IN (%s)"
            " AND estado='ok'"
            " AND (COALESCE(nuevos,0)+COALESCE(borrados,0)"
            "      +COALESCE(modificados,0)) > 0"
            " AND COALESCE(fin, inicio) >= ?"
            " ORDER BY COALESCE(fin, inicio) DESC, id DESC LIMIT ?" % marcas)
        with self._lock:
            filas = self._con.execute(
                sql, ids + [desde, limite]).fetchall()
        return [dict(f) for f in filas]

    def escaneos_averia_ensayo(self, servidor_ids, desde):
        """Escaneos utiles de esos servidores dentro de la ventana."""
        ids = list(servidor_ids or ())
        if not ids:
            return []
        marcas = ",".join("?" * len(ids))
        sql = (
            "SELECT * FROM escaneos WHERE servidor_id IN (%s)"
            " AND COALESCE(fin, inicio) >= ?"
            " AND estado!='corriendo'"
            " AND NOT (estado='error'"
            "          AND COALESCE(error,'') LIKE 'interrumpido:%%')"
            " ORDER BY COALESCE(fin, inicio) DESC, id DESC" % marcas)
        with self._lock:
            filas = self._con.execute(sql, ids + [desde]).fetchall()
        return [dict(f) for f in filas]

    # --------------------------------------------------------------- ajustes
    def ajuste(self, clave, defecto):
        with self._lock:
            fila = self._con.execute(
                "SELECT valor FROM ajustes WHERE clave=?", (clave,)).fetchone()
        return fila["valor"] if fila else defecto

    def poner_ajuste(self, clave, valor):
        with self._lock, self._con:
            self._con.execute(
                "INSERT OR REPLACE INTO ajustes (clave, valor) VALUES (?,?)",
                (clave, str(valor)))

    # -------------------------------------------------------- espacio en BD
    def espacio_por_servidor(self):
        """Cuanto ocupa en la BD lo guardado de cada servidor.

        Es una ESTIMACION de lo que pesa el historico de cada FTP dentro del
        fichero SQLite, no del tamano del fichero en disco (que ademas no
        encoge al borrar mientras no se haga VACUUM).

        Devuelve lista de dicts ordenada por 'bytes' descendente:
          {"id", "nombre", "bytes", "snapshots", "n_snapshots",
           "cambios", "n_cambios", "escaneos", "n_escaneos"}
        Salen TODOS los servidores, tambien los que aun no tienen nada
        (bytes 0): en el panel es informacion, no una lista de los gordos.
        """
        with self._lock:
            servidores = self._con.execute(
                "SELECT id, nombre FROM servidores ORDER BY id").fetchall()
            # Una sola consulta por tabla agrupando por servidor_id: con un
            # SELECT por servidor dentro de un bucle, abrir Ajustes con 20
            # FTPs serian 60 consultas para pintar tres numeros.
            snaps = {}
            for f in self._con.execute(
                    "SELECT servidor_id AS sid, COUNT(*) AS n,"
                    " COALESCE(SUM(LENGTH(datos)),0) AS b"
                    " FROM snapshots GROUP BY servidor_id"):
                # LENGTH sobre un BLOB da bytes: el tamano real del zlib
                snaps[f["sid"]] = (f["n"], f["b"])
            cambios = {}
            for f in self._con.execute(
                    "SELECT servidor_id AS sid, COUNT(*) AS n,"
                    " COALESCE(SUM(LENGTH(ruta) + LENGTH(carpeta)"
                    " + LENGTH(nombre) + ?),0) AS b"
                    " FROM cambios GROUP BY servidor_id",
                    (BYTES_FILA_CAMBIO,)):
                cambios[f["sid"]] = (f["n"], f["b"])
            escaneos = {}
            for f in self._con.execute(
                    "SELECT servidor_id AS sid, COUNT(*) AS n"
                    " FROM escaneos GROUP BY servidor_id"):
                escaneos[f["sid"]] = f["n"]
        filas = []
        for s in servidores:
            n_snaps, b_snaps = snaps.get(s["id"], (0, 0))
            n_cambios, b_cambios = cambios.get(s["id"], (0, 0))
            n_escaneos = escaneos.get(s["id"], 0)
            b_escaneos = n_escaneos * BYTES_FILA_ESCANEO  # filas cortas y fijas
            filas.append({
                "id": s["id"], "nombre": s["nombre"],
                "bytes": b_snaps + b_cambios + b_escaneos,
                "snapshots": b_snaps, "n_snapshots": n_snaps,
                "cambios": b_cambios, "n_cambios": n_cambios,
                "escaneos": b_escaneos, "n_escaneos": n_escaneos})
        # a igualdad de bytes manda el id, para que el orden no baile entre
        # peticiones (los que estan a cero son todos iguales)
        filas.sort(key=lambda f: (-f["bytes"], f["id"]))
        return filas
