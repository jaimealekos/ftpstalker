#!/usr/bin/env sh
# Instalador de ftpstalker para Linux y macOS.
#
#     curl -fsSL https://raw.githubusercontent.com/jaimealekos/ftpstalker/main/app/install.sh | sh
#
# Baja el código a ~/.local/share/ftpstalker y crea el mandato `ftpstalker` en
# ~/.local/bin. No pide permisos de root y no toca nada del sistema: lo único
# que necesita es un python3 (3.8 o más nuevo), que casi cualquier sistema trae.
#
# Para desinstalar: borra esas dos cosas.
#     rm -rf ~/.local/share/ftpstalker ~/.local/bin/ftpstalker
set -eu

REPO="jaimealekos/ftpstalker"
URL="https://github.com/${REPO}/archive/refs/heads/main.tar.gz"
DESTINO="${HOME}/.local/share/ftpstalker"
BIN="${HOME}/.local/bin"

for orden in curl tar; do
  command -v "$orden" >/dev/null 2>&1 || { echo "Falta '$orden'. Instálalo y repite." >&2; exit 1; }
done

command -v python3 >/dev/null 2>&1 || { echo "Falta python3 (3.8 o más nuevo). Instálalo y repite." >&2; exit 1; }
python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 8) else 1)' || {
  echo "Tu python3 es demasiado viejo ($(python3 -V 2>&1)). Hace falta 3.8 o más nuevo." >&2; exit 1
}

TEMPORAL=$(mktemp -d)
trap 'rm -rf "${TEMPORAL}"' EXIT
echo "Descargando ${REPO}..."
curl -fsSL "${URL}" -o "${TEMPORAL}/ftpstalker.tar.gz"
tar xzf "${TEMPORAL}/ftpstalker.tar.gz" -C "${TEMPORAL}"

NUEVO="${TEMPORAL}/ftpstalker-main/app"
[ -f "${NUEVO}/ftpstalker.py" ] || { echo "La descarga no trae el programa. No se ha tocado nada." >&2; exit 1; }

echo "Instalando en ${DESTINO}..."
ACTUALIZA=no
[ -f "${DESTINO}/ftpstalker.py" ] && ACTUALIZA=si
mkdir -p "${BIN}" "${DESTINO}"
# Se sustituye solo lo que trae el paquete, pieza a pieza. La carpeta de datos
# (data u otra que hayas elegido) no se mueve ni se borra en ningún momento.
for pieza in "${NUEVO}"/*; do
  nombre=$(basename "${pieza}")
  rm -rf "${DESTINO:?}/${nombre}"
  mv "${pieza}" "${DESTINO}/${nombre}"
done

# El 'cd' no es cosmético: la carpeta de datos por defecto es 'data' relativa
# al directorio actual, así que sin él tendrías una base de datos distinta por
# cada sitio desde el que arrancaras el programa (y tus servidores
# "desaparecerían"). Entrando siempre aquí, el histórico vive en un único sitio
# y se mueve contigo si un día cambias la carpeta de sitio.
cat > "${BIN}/ftpstalker" <<LANZADOR
#!/usr/bin/env sh
cd "${DESTINO}" && exec python3 ftpstalker.py "\$@"
LANZADOR
chmod +x "${BIN}/ftpstalker"

echo
if [ "${ACTUALIZA}" = si ]; then
  echo "Actualizado. Si estaba en marcha, páralo y vuelve a arrancarlo."
fi
echo "Listo. Arráncalo con:"
echo "    ftpstalker"
echo
echo "  El panel queda en http://127.0.0.1:9104 — la primera vez te pide crear"
echo "  el usuario administrador."
echo
echo "  Para verlo desde otras máquinas:   ftpstalker 0.0.0.0 9104"
echo "  Tu histórico queda en ${DESTINO}/data"
echo "  (o donde digas, si pasas una ruta como tercer argumento)."
case ":${PATH}:" in
  *":${BIN}:"*) ;;
  *) echo; echo "  OJO: ${BIN} no está en tu PATH. Añádelo a tu ~/.profile:";
     echo "      export PATH=\"\$HOME/.local/bin:\$PATH\"" ;;
esac
