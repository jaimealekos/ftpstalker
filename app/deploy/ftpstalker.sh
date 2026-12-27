#!/bin/sh
# Script rc.d para arrancar ftpstalker en un NAS Synology (DSM).
#
# Instalación (como root, por ssh):
#     cp /volume1/homes/usuario/ftpstalker/deploy/ftpstalker.sh /usr/local/etc/rc.d/ftpstalker.sh
#     chmod +x /usr/local/etc/rc.d/ftpstalker.sh
#
# DSM ejecuta los scripts de /usr/local/etc/rc.d con "start" al arrancar y con
# "stop" al apagar. El proceso corre como USUARIO, con nohup y un
# pid-file en el datadir; el log se acumula en data/ftpstalker.log.

# --- Edita estos valores ---
USUARIO="usuario"              # quien corre el programa y es dueño de la carpeta
CARPETA="/volume1/homes/usuario/ftpstalker"
# IP por la que se entra al panel. Crea la cuenta antes de abrirlo a la red:
# hasta entonces, la crea el primero que entre.
BIND="127.0.0.1"
PUERTO="9104"
# Nombres por los que se entra además de por la IP, separados por comas. Si el
# NAS no sabe resolver su propio nombre, sin esto el panel contestaría 403.
HOSTS_EXTRA=""
# ---------------------------
PIDFILE="${CARPETA}/data/ftpstalker.pid"

# Procesos de ftpstalker sin pid-file (arranques a mano de otra sesión). DSM no
# trae pgrep, así que se buscan con ps: el propio ps y este grep se descartan.
_huerfanos() {
  ps -ef 2>/dev/null | grep "ftpstalker\.py" | grep -v grep | awk '{print $2}'
}

# ¿El pid del pid-file es de verdad ftpstalker? Tras un apagón ese número puede
# ser ya de otro programa: ni impide arrancar ni hay que matarlo.
_en_marcha() {
  [ -f "${PIDFILE}" ] && _huerfanos | grep -qx "$(cat "${PIDFILE}")"
}

case "$1" in
  start)
    if _en_marcha; then
      echo "ftpstalker ya está corriendo (pid $(cat "${PIDFILE}"))."
      exit 0
    fi
    echo "Arrancando ftpstalker..."
    # En el arranque del NAS la IP de una VPN tarda en aparecer; sin ella
    # el bind falla y el programa muere. Se espera hasta 2 minutos.
    N=0
    while ! ip -4 addr show 2>/dev/null | grep -q "${BIND}"; do
      N=$((N+1)); [ "${N}" -ge 24 ] && break
      sleep 5
    done
    [ -d "${CARPETA}/data" ] || su "${USUARIO}" -s /bin/sh -c "mkdir -p '${CARPETA}/data'"
    # Las llaves son imprescindibles: sin ellas el '&' agrupa con el 'cd' y
    # $! acaba siendo el pid del subshell (y el echo, en otro directorio),
    # con lo que el pid-file queda mal o no se escribe. Rutas absolutas por
    # el mismo motivo. El exec ahorra el sh intermedio: el pid es el real.
    # El '< /dev/null' es lo que hace que esto sea un demonio de verdad: sin
    # soltar la entrada estándar, arrancarlo por ssh deja la sesión colgada
    # esperando a un proceso que no va a terminar nunca.
    su "${USUARIO}" -s /bin/sh -c "cd '${CARPETA}' && export FTPSTALKER_HOSTS='${HOSTS_EXTRA}' && { exec nohup /usr/bin/python3 '${CARPETA}/ftpstalker.py' ${BIND} ${PUERTO} '${CARPETA}/data' < /dev/null >> '${CARPETA}/data/ftpstalker.log' 2>&1 & echo \$! > '${PIDFILE}'; }"
    sleep 2
    if _en_marcha; then
      echo "ftpstalker en marcha (pid $(cat "${PIDFILE}")) en http://${BIND}:${PUERTO}"
    else
      echo "ftpstalker NO arrancó. Últimas líneas del log:"
      tail -5 "${CARPETA}/data/ftpstalker.log"
      exit 1
    fi
    ;;
  stop)
    PARADO=no
    if [ -f "${PIDFILE}" ]; then
      PID=$(cat "${PIDFILE}")
      if _en_marcha; then
        echo "Parando ftpstalker (pid ${PID})..."
        kill "${PID}" && PARADO=si
      fi
      rm -f "${PIDFILE}"
    fi
    # Sin pid-file (o con uno rancio) puede quedar un proceso huérfano de un
    # arranque a mano: se busca por línea de mandato y se para igual.
    if [ "${PARADO}" = no ]; then
      HUERFANOS=$(_huerfanos)
      if [ -n "${HUERFANOS}" ]; then
        echo "Parando ftpstalker huérfano (pid ${HUERFANOS})..."
        kill ${HUERFANOS}
      else
        echo "ftpstalker no estaba corriendo."
      fi
    fi
    ;;
  status)
    if _en_marcha; then
      echo "ftpstalker corriendo (pid $(cat "${PIDFILE}")) en http://${BIND}:${PUERTO}"
      exit 0
    fi
    HUERFANOS=$(_huerfanos)
    if [ -n "${HUERFANOS}" ]; then
      echo "ftpstalker corriendo SIN pid-file (pid ${HUERFANOS}); páralo y arráncalo con este script."
      exit 0
    fi
    echo "ftpstalker parado."
    exit 1
    ;;
  *)
    echo "Uso: $0 {start|stop|status}"
    exit 1
    ;;
esac
