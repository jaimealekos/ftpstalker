<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/wordmark-dark.svg">
    <img alt="ftpstalker" src="docs/assets/wordmark.svg" width="397">
  </picture>
</h1>

<p align="center">
  <a href="docs/CHANGELOG.md"><img alt="Versión" src="https://img.shields.io/github/v/release/jaimealekos/ftpstalker?label=versi%C3%B3n"></a>
  <a href="LICENSE"><img alt="Licencia: MIT" src="https://img.shields.io/badge/licencia-MIT-green"></a>
  <img alt="Plataforma" src="https://img.shields.io/badge/plataforma-Linux%20%7C%20macOS-lightgrey">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.8%2B-3776ab">
</p>

<p align="center"><strong><!-- SINOPSIS_PROGRAMA -->Vigilante de cambios en servidores FTP<!-- /SINOPSIS_PROGRAMA --></strong></p>

<p align="center"><!-- DESARROLLO_PROGRAMA -->Recorre cada servidor con la frecuencia que se le fije y compara el listado con&nbsp;el&nbsp;anterior<br><br>Enseña en un panel web qué ficheros han aparecido, desaparecido&nbsp;o&nbsp;cambiado<br><br>Guarda la historia de cada uno y compara dos&nbsp;fechas&nbsp;cualesquiera<br><br>Solo&nbsp;necesita&nbsp;Python<!-- /DESARROLLO_PROGRAMA --></p>

<p align="center"><a href="https://github.com/jaimealekos/ftpstalker/releases/latest"><strong>Descargar para Linux o macOS</strong></a>: se instala con una orden, sin&nbsp;root.</p>

![Cambios de cada escaneo de un servidor](docs/screenshots/01-timeline.png)

## Funciones

- **Cronología.** Cambios de cada escaneo, agrupados por carpeta: ficheros nuevos, borrados y modificados, con el tamaño de antes y el de después.
- **Explorador.** El listado de cualquier foto guardada, carpeta a carpeta, con la historia de cada fichero.
- **Comparador.** Diferencias entre dos fotos guardadas cualesquiera de un servidor.
- **Programación.** Cada N minutos, horas, días, semanas o meses desde una fecha, en los días de la semana elegidos.
- **Avisos.** Por correo, Telegram, ntfy, webhook o una campana en el panel. Cada regla fija servidores, tipo de cambio, filtros de nombre y carpeta, mínimo de cambios e importancia. También avisa cuando un servidor falla varias veces seguidas y cuando se recupera. Antes de guardarla, la regla se prueba con los últimos 30 días del histórico. Un servidor puede tener avisos propios o estar silenciado.
- **Cifrado.** FTP sin cifrar, FTPS explícito y FTPS implícito. La conexión se prueba antes de guardar el servidor.

| Servidores | Explorador e historia de un fichero |
|---|---|
| ![Servidores](docs/screenshots/02-servers.png) | ![Explorador e historia de un fichero](docs/screenshots/03-explorer.png) |
| **Comparación de fotos** | **Reglas de aviso** |
| ![Comparación de fotos](docs/screenshots/04-compare.png) | ![Reglas de aviso](docs/screenshots/05-alerts.png) |

## Requisitos

- Linux o macOS con Python 3.8 o posterior. Ningún paquete más.
- Los avisos piden Python 3.12 o posterior. Con uno anterior, el resto del programa funciona y los avisos quedan apagados.
- `curl` y `tar` para el instalador.

## Uso

1. Instala la [última versión](https://github.com/jaimealekos/ftpstalker/releases/latest), ejecuta `ftpstalker` y abre `http://127.0.0.1:9104`.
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

Para que arranque con la máquina: [`ftpstalker.service`](app/deploy/ftpstalker.service) en systemd y [`ftpstalker.sh`](app/deploy/ftpstalker.sh) en Synology DSM. En los dos hay que editar el usuario y las rutas.

## HTTPS

En `127.0.0.1` el panel no sale del equipo y no hace falta nada más. Para abrirlo a la red, ponle HTTPS de una de estas dos formas; sin ninguna, arranca por HTTP y lo avisa al arrancar.

Con un certificado propio, solo se admite TLS 1.3:

```sh
FTPSTALKER_TLS_CERT=/ruta/cert.pem FTPSTALKER_TLS_KEY=/ruta/clave.pem ftpstalker 0.0.0.0 9104
```

Un certificado renovado se carga al reiniciar.

Con un proxy HTTPS en la misma máquina (Tailscale Serve, Caddy, nginx), deja el panel en `127.0.0.1` y dale la dirección pública:

```sh
tailscale serve --bg --https=443 http://127.0.0.1:9104
FTPSTALKER_URL="https://equipo.example.ts.net" ftpstalker
```

El proxy tiene que conectar a `127.0.0.1` y poner él `X-Forwarded-Proto` y `X-Forwarded-For`, descartando las que mande el cliente. Lo que no llega por HTTPS se redirige a esa dirección.

Con OpenSSL 3.5 o más nuevo en quien sirve el HTTPS, el intercambio de claves es híbrido poscuántico (X25519MLKEM768) en los navegadores que lo admiten.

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
- Todo está en la carpeta de datos. Para hacer copia, para el programa y copia la carpeta. La llave de las contraseñas va aparte: ver [Contraseñas](#contraseñas).

## Contraseñas

Las contraseñas de FTP y la configuración de las vías de aviso se guardan cifradas con AES-256-GCM. Las de versiones anteriores se cifran en el primer arranque.

La llave se crea sola en `~/.config/ftpstalker/llave`, fuera de la carpeta de datos: una copia de los datos no descubre las contraseñas. Guarda una copia de la llave en otro sitio; sin ella hay que volver a escribir las contraseñas. `FTPSTALKER_LLAVE` da la ruta de otro fichero de llave, y con systemd se puede entregar [cifrada](app/deploy/ftpstalker.service).

Quien controle la cuenta que ejecuta el programa puede descifrarlas: los escaneos programados tienen que arrancar sin que nadie escriba una contraseña.

El cifrado usa el OpenSSL que ya trae Python, o el del sistema. Si no hay ninguno, el programa sigue vigilando servidores anónimos, pero no guarda contraseñas ni manda avisos.

## Privacidad

El programa se conecta a los servidores FTP que se le añaden y a las vías de aviso activadas: el servidor de correo, `api.telegram.org`, `ntfy.sh` u otro servidor de ntfy, o la dirección del webhook. Del equipo no sale nada más.

## Licencia

[MIT](LICENSE). Las fuentes Geist y Geist Mono van con la [SIL Open Font License 1.1](app/web/fonts/OFL-Geist.txt).
