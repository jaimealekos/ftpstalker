<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/wordmark-dark.svg">
    <img alt="ftpstalker" src="assets/wordmark.svg" width="397">
  </picture>
</h1>

<p align="center"><strong>Vigilante de cambios en servidores FTP</strong></p>

<p align="center">Recorre cada servidor con la frecuencia que se le fije y compara<br>el listado con&nbsp;el&nbsp;anterior. Enseña en un panel web qué ficheros<br>han aparecido, desaparecido&nbsp;o&nbsp;cambiado. Guarda la historia<br>de cada uno y compara dos&nbsp;fechas&nbsp;cualesquiera. Solo necesita&nbsp;Python.</p>

<p align="center"><a href="https://github.com/jaimealekos/ftpstalker/releases/latest"><strong>Última versión</strong></a>: se instala con una orden, sin root. <a href="../README.md">Manual&nbsp;in&nbsp;English</a>.</p>

![Cambios de cada escaneo de un servidor](screenshots/01-timeline.png)

## Funciones

- **Cronología.** Cambios de cada escaneo, agrupados por carpeta: ficheros nuevos, borrados y modificados, con el tamaño de antes y el de después.
- **Explorador.** El listado de cualquier foto guardada, carpeta a carpeta, con la historia de cada fichero.
- **Comparador.** Diferencias entre dos fotos guardadas cualesquiera de un servidor.
- **Programación.** Cada N minutos, horas, días, semanas o meses desde una fecha, en los días de la semana elegidos.
- **Avisos.** Por correo, Telegram, ntfy, webhook o una campana en el panel. Cada regla fija servidores, tipo de cambio, filtros de nombre y carpeta, mínimo de cambios e importancia. También avisa cuando un servidor falla varias veces seguidas y cuando se recupera. Antes de guardarla, la regla se prueba con los últimos 30 días del histórico. Un servidor puede tener avisos propios o estar silenciado.
- **Cifrado.** FTP sin cifrar, FTPS explícito y FTPS implícito. La conexión se prueba antes de guardar el servidor.

| Servidores | Explorador e historia de un fichero |
|---|---|
| ![Servidores](screenshots/02-servers.png) | ![Explorador e historia de un fichero](screenshots/03-explorer.png) |
| **Comparación de fotos** | **Reglas de aviso** |
| ![Comparación de fotos](screenshots/04-compare.png) | ![Reglas de aviso](screenshots/05-alerts.png) |

## Requisitos

- Linux o macOS con Python 3.8 o posterior. Ningún paquete más.
- Los avisos piden Python 3.12 o posterior. Con uno anterior, el resto del programa funciona y los avisos quedan apagados.
- `curl` y `tar` para el instalador.

## Instalación

```sh
curl -fsSL https://raw.githubusercontent.com/jaimealekos/ftpstalker/main/app/install.sh | sh
```

Deja el programa en `~/.local/share/ftpstalker` y la orden `ftpstalker` en `~/.local/bin`. La misma orden lo actualiza y conserva los datos.

Desde un clon:

```sh
git clone https://github.com/jaimealekos/ftpstalker.git
cd ftpstalker/app
python3 ftpstalker.py
```

Para desinstalarlo se borran el programa y la orden. La primera carpeta contiene también el histórico:

```sh
rm -rf ~/.local/share/ftpstalker ~/.local/bin/ftpstalker
```

## Uso

1. Ejecuta `ftpstalker` y abre `http://127.0.0.1:9104`.
2. Crea la cuenta de administrador. La contraseña tiene 8 caracteres como mínimo. Mientras no exista, la crea el primero que entre: hazlo antes de abrir el panel a la red.
3. Pulsa **añadir servidor** y rellena nombre, host, cifrado, ruta y programación. **Probar conexión** dice si el servidor responde, si negocia TLS y qué hay en la raíz.
4. El primer escaneo guarda la foto de referencia. Los cambios aparecen a partir del segundo.
5. Para recibir avisos, activa una vía en **Ajustes → Notificaciones** y elige de qué se avisa en **Avisos generales** o, servidor a servidor, en **Avisos de cada servidor**.

## Línea de órdenes

```sh
ftpstalker [dirección] [puerto] [carpeta de datos]
```

| Argumento | Por defecto | Efecto |
|---|---|---|
| dirección | `127.0.0.1` | IP en la que escucha el panel. `0.0.0.0` lo abre a la red |
| puerto | `9104` | puerto del panel |
| carpeta de datos | `data` | dónde se guarda la base de datos; relativa a la carpeta del programa con la orden instalada, y a la actual desde un clon |

El panel admite peticiones por IP, por `localhost` y por nombres que resuelvan a la máquina. Cualquier otro nombre (un dominio, un proxy) va en `FTPSTALKER_HOSTS`, separados por comas; sin eso, el panel contesta que ese nombre no es este servidor:

```sh
FTPSTALKER_HOSTS="panel.example.com,nas.example.com" ftpstalker 0.0.0.0 9104
```

El panel habla HTTP sin cifrar. Fuera de una red de confianza, ponle delante un proxy con HTTPS.

Para que arranque con la máquina: [`ftpstalker.service`](../app/deploy/ftpstalker.service) en systemd y [`ftpstalker.sh`](../app/deploy/ftpstalker.sh) en Synology DSM. En los dos hay que editar el usuario y las rutas.

## Modos de cifrado

| Modo | Conexión | Puerto por defecto |
|---|---|---|
| Sin cifrado | FTP sin cifrar | 21 |
| FTPS explícito | conecta en claro y negocia TLS con `AUTH TLS` | 21 |
| FTPS implícito | TLS desde el primer byte | 990 |
| Automático | intenta TLS explícito; si el servidor no lo admite, sigue sin cifrar | 21 |

Los certificados no se verifican si no se marca la casilla del servidor. El acceso es anónimo si no se pone usuario.

## Programación

- Un disparo que cae en un día sin marcar se salta, no se mueve.
- Una programación mensual que empieza el día 31 se ejecuta el último día de los meses más cortos.
- Si la máquina estaba apagada a la hora de un escaneo, se hace una vez al arrancar y se marca como recuperado.
- Se escanean hasta tres servidores a la vez.

## Histórico

- Los cambios no se borran nunca. Las fotos sí: se conservan las últimas 90 de cada servidor, configurable en **Ajustes**; con 0 se guardan todas.
- Un escaneo sin cambios no guarda foto nueva.
- Si una carpeta que estaba en la foto anterior no se puede listar, el escaneo entero se descarta y queda como error, para no dar por borrados sus ficheros.
- Límites por servidor: 500.000 entradas y 25 niveles de carpetas. Un listado que pase del primero se descarta.
- Todo está en la carpeta de datos. Para hacer copia, para el programa y copia la carpeta.

## Privacidad

El programa se conecta a los servidores FTP que se le añaden y a las vías de aviso activadas: el servidor de correo, `api.telegram.org`, `ntfy.sh` u otro servidor de ntfy, o la dirección del webhook. Del equipo no sale nada más.

Las contraseñas de FTP se guardan sin cifrar en la base de datos, en un fichero que solo puede leer su dueño.

## Licencia

[MIT](../LICENSE). Las fuentes Geist y Geist Mono van con la [SIL Open Font License 1.1](../app/web/fonts/OFL-Geist.txt).
