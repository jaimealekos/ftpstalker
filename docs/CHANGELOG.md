# Registro de cambios

## 1.2.0 — 2026-12-28

- Las contraseñas de FTP y la configuración de las vías de aviso se guardan cifradas con AES-256-GCM. Las que ya estaban se cifran en el primer arranque y se borra lo que quedaba de ellas en la base de datos.
- La llave del cifrado se guarda fuera de la carpeta de datos.
- El panel sirve HTTPS con un certificado propio (TLS 1.3) o detrás de un proxy HTTPS en la misma máquina, con cookies seguras y redirección desde HTTP.
- Al arrancar, el programa avisa si el panel está abierto a la red sin HTTPS.
- El logotipo abre la ventana «Acerca de», con la versión, los créditos y la dirección del repositorio.
- La pantalla de acceso va centrada en la ventana.
- El manual y el registro de cambios pasan a estar en español, como el programa.

## 1.1.0 — 2026-12-27

Primera versión pública.

- Avisos por correo, Telegram, ntfy, webhook o una campana en el panel, con reglas por tipo de cambio, nombre, carpeta e importancia, que se prueban con el histórico guardado.
- Avisos propios para cada servidor, o ninguno.
- Logotipo y aspecto del panel nuevos, en oscuro y en claro.
- Una carpeta sin permiso de lectura ya no impide todos los escaneos posteriores al primero.
- Los nombres de fichero con caracteres no válidos ya no hacen fallar un servidor.
- Un enlace nuevo a una carpeta ya no registra altas y borrados falsos.
- Borrar un servidor durante un escaneo ya no mezcla sus datos con los de otro.
- Cambiar el host o la ruta de un servidor empieza una foto de referencia nueva en vez de registrar cambios falsos.
- El instalador actualiza pieza a pieza y nunca mueve la carpeta de datos.

## 1.0.0 — 2026-08-25

- Escaneos programados por FTP y FTPS, histórico de cambios, explorador y comparación de fotos en un panel web.
