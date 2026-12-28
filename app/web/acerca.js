/* Ventana «Acerca de»: qué versión es, quién la ha hecho y dónde está el código.

   La ventana repite la idea del logo: ella es la foto de ahora y, detrás, asoma
   la de antes. Al abrirse coinciden, y se separan a la vez que las del logo
   grande terminan su comparación (tiempos en vistas.css, `.acerca-antes`). */

import { animarLogo, fotograma, ficherosEnReposo } from './logo.js';

/* Textos originales: el README y la descripción de GitHub llevan los mismos.
   Se cambian aquí primero y en el README en el mismo commit. La ventana no los
   enseña a propósito: basta con la marca. */
export const SINOPSIS_PROGRAMA = 'Vigilante de cambios en servidores FTP';
export const DESARROLLO_PROGRAMA =
  'Recorre cada servidor con la frecuencia que se le fije y compara el listado con el anterior. ' +
  'Enseña en un panel web qué ficheros han aparecido, desaparecido o cambiado. ' +
  'Guarda la historia de cada uno y compara dos fechas cualesquiera. Solo necesita Python.';

const REPOSITORIO = 'https://github.com/jaimealekos/ftpstalker';

/* El letrero sale del de la cabecera para no tener dos copias de sus trazos. */
function htmlMarca() {
  const letras = document.querySelector('.marca-letrero path').getAttribute('d');
  return '<svg class="acerca-marca" viewBox="0 -714 4963 896" role="img" aria-label="ftpstalker" fill="currentColor">' +
    '<svg x="0" y="-714" width="714" height="714" viewBox="1 1 14 14" overflow="visible">' +
    '<path class="acerca-trazo" d="' + fotograma(0) + '"/>' +
    '<path class="acerca-ficheros" d="' + ficherosEnReposo() + '"/></svg>' +
    '<path d="' + letras + '"/></svg>';
}

function htmlVentana(version, iconoCerrar) {
  return '<div class="acerca-caja"><div class="acerca-antes" aria-hidden="true"></div>' +
    '<button type="button" class="boton boton--icono acerca-cerrar" aria-label="Cerrar" title="Cerrar">' + iconoCerrar + '</button>' +
    '<div class="acerca-ahora">' +
    htmlMarca() +
    '<div class="acerca-textos">' +
    '<h2 id="acerca-titulo">ftpstalker' + (version ? ' ' + version : '') + '</h2>' +
    '<div><h3>Créditos</h3>' +
    '<p><strong>Jaime Alekos Miralles</strong><br>Idea, diseño y dirección</p></div>' +
    '<div><h3>Código</h3>' +
    '<p><a href="' + REPOSITORIO + '" target="_blank" rel="noopener">' + REPOSITORIO + '</a></p>' +
    '</div></div></div></div>';
}

/** Abre la ventana. `version` e `iconoCerrar` son HTML ya escapado; sin sesión
    el servidor no da la versión y llega vacía. Al cerrar, el foco va a `abridor`. */
export function abrirAcerca(abridor, version, iconoCerrar) {
  const ventana = document.createElement('dialog');
  ventana.className = 'acerca';
  ventana.setAttribute('aria-labelledby', 'acerca-titulo');
  ventana.innerHTML = htmlVentana(version, iconoCerrar);
  document.body.appendChild(ventana);

  // <dialog> ya retiene el foco, lo devuelve al cerrar y atiende Escape. Se
  // corta ahí la tecla para que no cierre también el panel de debajo.
  ventana.addEventListener('keydown', (e) => { if (e.key === 'Escape') e.stopPropagation(); });
  const cerrar = () => ventana.close();
  window.addEventListener('hashchange', cerrar);
  ventana.addEventListener('close', () => {
    window.removeEventListener('hashchange', cerrar);
    ventana.remove();
    abridor.focus();   // Safari no enfoca los botones al pulsarlos y no sabría volver
  });
  ventana.querySelector('.acerca-cerrar').addEventListener('click', cerrar);

  // El velo cierra solo si la pulsación también empezó en él (no al soltar fuera
  // una selección de texto) y no es la segunda de un doble clic en el icono.
  const esVelo = (e) => e.target === ventana || e.target.closest('.acerca-antes') !== null;
  let empezoEnVelo = false;
  ventana.addEventListener('pointerdown', (e) => { empezoEnVelo = esVelo(e); });
  ventana.addEventListener('click', (e) => {
    if (empezoEnVelo && esVelo(e) && e.detail < 2) cerrar();
  });

  ventana.showModal();
  animarLogo(ventana.querySelector('.acerca-marca'), ventana.querySelector('.acerca-trazo'))();
}
