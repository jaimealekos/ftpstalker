/* ftpstalker — panel web. SPA vanilla (ES2020, sin frameworks).
   Routing por hash, polling de /api/estado, tema oscuro/claro.
   Organización: iconos · utilidades · api · estado global · componentes · vistas · router. */

import { animarLogo } from './logo.js';
import { abrirAcerca } from './acerca.js';
import { montarCampana, htmlAjustesAvisos, enlazarAjustesAvisos, vistaRegla, vistaAvisosServidor } from './avisos.js';

/* ============================================================
   Iconos SVG propios (trazo 1.5, estilo lucide, sin emojis)
   ============================================================ */

const ICONOS = {
  candado: '<rect x="5" y="10.5" width="14" height="9.5" rx="2"/><path d="M8 10.5V7.5a4 4 0 0 1 8 0v3"/>',
  // El mismo candado con el arco abierto: dice «aquí no hay cifrado» sin tener
  // que leerlo, y se distingue del cerrado a 12 px, que es el tamaño de uso.
  candadoAbierto: '<rect x="5" y="10.5" width="14" height="9.5" rx="2"/><path d="M8 10.5V7.5a4 4 0 0 1 7.7-1.4"/>',
  radar: '<path d="M21 12a9 9 0 1 1-9-9"/><path d="M16.8 12A4.8 4.8 0 1 1 12 7.2"/><path d="M12 12l5.8-5.8"/><circle cx="12" cy="12" r="1" fill="currentColor" stroke="none"/><circle cx="17.8" cy="6.2" r="1.4" fill="currentColor" stroke="none"/>',
  play: '<path d="M8 5.5v13l10-6.5z"/>',
  pausa: '<path d="M9.5 5.5v13M14.5 5.5v13"/>',
  carpeta: '<path d="M3.5 6a2 2 0 0 1 2-2h3.6a2 2 0 0 1 1.6.8l1 1.4a2 2 0 0 0 1.6.8h5.2a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
  archivo: '<path d="M13.5 3.5h-7a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2V9.5z"/><path d="M13.5 3.5V9.5h6"/>',
  enlace: '<path d="M9.5 14.5l5-5"/><path d="M10.5 7.5l1.8-1.8a3.9 3.9 0 0 1 5.5 5.5L16 13"/><path d="M13.5 16.5l-1.8 1.8a3.9 3.9 0 0 1-5.5-5.5L8 11"/>',
  comparar: '<circle cx="6.5" cy="6.5" r="2.5"/><circle cx="17.5" cy="17.5" r="2.5"/><path d="M6.5 9v4.5a3 3 0 0 0 3 3h3"/><path d="M17.5 15v-4.5a3 3 0 0 0-3-3h-3"/>',
  editar: '<path d="M16.8 3.9a2 2 0 0 1 2.8 0l.5.5a2 2 0 0 1 0 2.8L8.5 18.8 4 20l1.2-4.5z"/>',
  borrar: '<path d="M4.5 7h15"/><path d="M9.5 7V5.5a1.5 1.5 0 0 1 1.5-1.5h2a1.5 1.5 0 0 1 1.5 1.5V7"/><path d="M6.5 7l.8 11.5a2 2 0 0 0 2 1.5h5.4a2 2 0 0 0 2-1.5L17.5 7"/><path d="M10 11v5M14 11v5"/>',
  ajustes: '<path d="M4 8h8M16 8h4M4 16h4M12 16h8"/><circle cx="14" cy="8" r="2"/><circle cx="10" cy="16" r="2"/>',
  buscar: '<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4.4-4.4"/>',
  sol: '<circle cx="12" cy="12" r="4"/><path d="M12 2.8v2M12 19.2v2M2.8 12h2M19.2 12h2M5.5 5.5l1.4 1.4M17.1 17.1l1.4 1.4M18.5 5.5l-1.4 1.4M6.9 17.1l-1.4 1.4"/>',
  luna: '<path d="M20.4 13.2A8.2 8.2 0 0 1 10.8 3.6a8.2 8.2 0 1 0 9.6 9.6z"/>',
  mas: '<path d="M12 5.5v13M5.5 12h13"/>',
  chevron: '<path d="M9.5 6.5l5.5 5.5-5.5 5.5"/>',
  chevronIzq: '<path d="M14.5 6.5L9 12l5.5 5.5"/>',
  x: '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  alerta: '<path d="M10.3 4.6L2.9 17.4a2 2 0 0 0 1.7 3h14.8a2 2 0 0 0 1.7-3L13.7 4.6a2 2 0 0 0-3.4 0z"/><path d="M12 9.5v4.2M12 16.9h.01"/>',
  reloj: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 1.8"/>',
  salir: '<path d="M9.5 20.5H6a2 2 0 0 1-2-2v-13a2 2 0 0 1 2-2h3.5"/><path d="M15.5 16l4-4-4-4M19.5 12H9.5"/>',
  flechaIzq: '<path d="M19 12H5M11 6l-6 6 6 6"/>',
  flechaDer: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  arbol: '<rect x="13.5" y="3.25" width="7" height="5.5" rx="1.5"/><rect x="13.5" y="15.75" width="7" height="5.5" rx="1.5"/><path d="M4.5 4v12.5a2 2 0 0 0 2 2h7"/><path d="M4.5 6h9"/>',
  calendario: '<rect x="3.5" y="5" width="17" height="15.5" rx="2"/><path d="M8 3v4M16 3v4M3.5 10h17"/>',
  capas: '<path d="M12 3.5l8.5 4.7L12 12.9 3.5 8.2z"/><path d="M3.5 12.5l8.5 4.7 8.5-4.7"/><path d="M3.5 16.7l8.5 4.7 8.5-4.7"/>',
  llave: '<circle cx="8" cy="15.5" r="4"/><path d="M11 12.5L20 3.5M16 7.5l2.5 2.5"/>',
  campana: '<path d="M18 8.5a6 6 0 0 0-12 0c0 7-2.7 7.7-3 8.5h18c-.3-.8-3-1.5-3-8.5z"/><path d="M9.8 20.5a2.3 2.3 0 0 0 4.4 0"/>',
  usuario: '<circle cx="12" cy="8" r="4"/><path d="M4.5 20.5a7.5 7.5 0 0 1 15 0"/>',
  /* Iconos por tipo de archivo del árbol: mismo trazo 1.5 que el resto, para
     que la columna de nombres se lea de un vistazo sin recurrir al color. */
  archComprimido: '<rect x="3.5" y="4" width="17" height="5" rx="1.5"/><path d="M5.5 9v9.5a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2V9"/><path d="M10.25 13.2h3.5"/><path d="M10.25 16.4h3.5"/>',
  archImagen: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><circle cx="8.75" cy="9.75" r="1.6"/><path d="M4 16.6l3.9-3.9a2 2 0 0 1 2.8 0l3.5 3.5"/><path d="M13.4 15.4l1.9-1.9a2 2 0 0 1 2.8 0l1.9 1.9"/>',
  archTexto: '<path d="M13.5 3.5h-7a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2V9.5z"/><path d="M13.5 3.5V9.5h6"/><path d="M8.25 13.5h7.5M8.25 16.75h4.75"/>',
  archCodigo: '<path d="M8.75 8L4.5 12l4.25 4"/><path d="M15.25 8L19.5 12l-4.25 4"/><path d="M13.4 5.2l-2.8 13.6"/>',
  archPaquete: '<path d="M20.5 8.3v7.4a2 2 0 0 1-1 1.7l-6.5 3.7a2 2 0 0 1-2 0l-6.5-3.7a2 2 0 0 1-1-1.7V8.3a2 2 0 0 1 1-1.7l6.5-3.7a2 2 0 0 1 2 0l6.5 3.7a2 2 0 0 1 1 1.7z"/><path d="M3.8 7.3L12 12l8.2-4.7M12 21.2V12"/>',
  archFirma: '<path d="M12 3.2l7.2 2.6v5.5c0 4.2-2.9 7.7-7.2 9.5-4.3-1.8-7.2-5.3-7.2-9.5V5.8z"/><path d="M9.1 11.9l2.2 2.2 4.1-4.4"/>',
  archAudio: '<path d="M9.5 17V5.6l9-1.6v11.4"/><circle cx="7" cy="17.2" r="2.5"/><circle cx="16" cy="15.4" r="2.5"/>',
  archVideo: '<rect x="3" y="5.5" width="12.5" height="13" rx="2"/><path d="M15.5 10.4l5-2.9v9l-5-2.9z"/>',
  archDisco: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="2.6"/><path d="M14 6.4a6 6 0 0 1 3.6 3.6"/>'
};

function ico(nombre, t, clase) {
  t = t || 16;
  return '<svg class="ico' + (clase ? ' ' + clase : '') + '" width="' + t + '" height="' + t +
    '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"' +
    ' stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    (ICONOS[nombre] || '') + '</svg>';
}

/* ============================================================
   Utilidades
   ============================================================ */

// Escapa texto para meterlo en HTML (también seguro en atributos con comillas).
function esc(s) {
  return String(s == null ? '' : s)
    .split('&').join('&amp;').split('<').join('&lt;').split('>').join('&gt;')
    .split('"').join('&quot;').split("'").join('&#39;');
}

// Número con separador de miles español: 45230 -> "45.230".
function num(n) {
  if (n == null) return '—';
  return Number(n).toLocaleString('es-ES');
}

// Tamaño humanizado, 1 decimal como mucho: 1234567 -> "1,2 MB".
function tam(bytes) {
  if (bytes == null) return '—';
  const u = ['B', 'KB', 'MB', 'GB', 'TB'];
  let v = Number(bytes), i = 0;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  const texto = v.toLocaleString('es-ES', { maximumFractionDigits: i === 0 ? 0 : 1 });
  return texto + ' ' + u[i];
}

// Delta de tamaño con signo y color: (+200 KB) / (−1,1 MB). '' si nada que decir.
function deltaTam(antes, despues) {
  if (antes == null || despues == null) return '';
  const d = despues - antes;
  if (d === 0) return '';
  const clase = d > 0 ? 'delta--mas' : 'delta--menos';
  const signo = d > 0 ? '+' : '−';
  return '<span class="' + clase + '">' + signo + tam(Math.abs(d)) + '</span>';
}

// Reloj del servidor (corrige la deriva entre el reloj local y el del NAS).
function ahoraSrv() { return Date.now() / 1000 + (app.deriva || 0); }

// Fecha relativa en español: "hace 3 min", "en 2 h", "hace 5 días".
function hace(epoch) {
  if (!epoch) return '—';
  const d = ahoraSrv() - epoch;          // positivo = pasado
  const abs = Math.abs(d);
  let cuerpo;
  if (abs < 45) return d >= 0 ? 'ahora mismo' : 'en unos segundos';
  if (abs < 5400) cuerpo = Math.round(abs / 60) + ' min';
  else if (abs < 129600) cuerpo = Math.round(abs / 3600) + ' h';
  else if (abs < 2592000) {
    const dias = Math.round(abs / 86400);
    cuerpo = dias + (dias === 1 ? ' día' : ' días');
  } else if (abs < 31536000) {
    const meses = Math.round(abs / 2592000);
    cuerpo = meses + (meses === 1 ? ' mes' : ' meses');
  } else {
    const anos = Math.round(abs / 31536000);
    cuerpo = anos + (anos === 1 ? ' año' : ' años');
  }
  return (d >= 0 ? 'hace ' : 'en ') + cuerpo;
}

// Fecha absoluta legible: "lun, 25 ago 2026, 09:00".
function fechaAbs(epoch) {
  if (!epoch) return '—';
  return new Date(epoch * 1000).toLocaleString('es-ES', {
    weekday: 'short', day: 'numeric', month: 'short', year: 'numeric',
    hour: '2-digit', minute: '2-digit'
  }).split('.').join('');
}

/* Epoch a partir de la fecha cruda de un listado FTP ("2026-01-15 01:40", o
   solo "1992-09-17": los listados LIST pierden la hora en cuanto el archivo
   pasa de seis meses). Se parsea a mano y no con new Date(cadena): ese formato
   sin «T» no está en la norma y cada motor lo interpreta como quiere (o
   devuelve NaN). Devuelve null si no encaja, para que quien llame pueda
   enseñar la cadena tal cual en vez de un «Invalid Date». */
function epochDeFecha(s) {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?/.exec(String(s == null ? '' : s).trim());
  if (!m) return null;
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]),
    Number(m[4] || 0), Number(m[5] || 0), Number(m[6] || 0));
  return isNaN(d.getTime()) ? null : d.getTime() / 1000;
}

/* La fecha cruda del FTP escrita en la gramática de la casa, para que no
   convivan dos formatos («2026-01-15 01:40» y «lun, 24 ago 2026, 01:05») para
   la misma clase de dato. Si el servidor no dio hora, no se escribe: poner un
   «00:00» sería fingir una precisión que nadie ha dado. */
function fechaCruda(s) {
  const epoch = epochDeFecha(s);
  if (epoch == null) return String(s == null ? '' : s);
  if (/[ T]\d{1,2}:\d{2}/.test(String(s))) return fechaAbs(epoch);
  return new Date(epoch * 1000).toLocaleDateString('es-ES', {
    weekday: 'short', day: 'numeric', month: 'short', year: 'numeric'
  }).split('.').join('');
}

// Fecha compacta para el selector de fotos: "26 ago, 01:01", con el año solo
// cuando no es el de ahora. La fecha larga desbordaba el desplegable y el
// navegador se comía justo la cola, que es donde van los contadores.
function fechaFoto(epoch) {
  if (!epoch) return '—';
  const d = new Date(epoch * 1000);
  const mismoAno = d.getFullYear() === new Date(ahoraSrv() * 1000).getFullYear();
  const dia = d.toLocaleDateString('es-ES', mismoAno
    ? { day: 'numeric', month: 'short' }
    : { day: 'numeric', month: 'short', year: 'numeric' }).split('.').join('');
  const p = (v) => String(v).padStart(2, '0');
  return dia + ', ' + p(d.getHours()) + ':' + p(d.getMinutes());
}

/* Texto de una foto, con la MISMA gramática en todas las pantallas: fecha
   compacta · archivos · qué se movió · si es la más reciente. Antes el árbol
   decía «24 ago, 01:05 · 468 archivos · +468 −694 ~0» y comparar «mar, 25 ago
   2026, 13:01 — +0 −0 ~0 · 468 archivos» para el mismo objeto, así que quien
   memorizaba una foto en una vista no la reconocía en la otra.
   `op.cambios` mete los contadores dentro del texto: hace falta en los
   <option> nativos de comparar, que no admiten marcado dentro. En el árbol van
   fuera, como pastillas de color, que es donde recuperan su significado. */
function textoFoto(f, op) {
  op = op || {};
  const partes = [fechaFoto(f.fin), num(f.num_archivos) + ' archivos'];
  const movido = (f.nuevos || 0) + (f.borrados || 0) + (f.modificados || 0);
  if (f.estado === 'primero') partes.push('primera foto');
  else if (op.cambios) {
    partes.push(movido
      ? '+' + num(f.nuevos || 0) + ' −' + num(f.borrados || 0) + ' ~' + num(f.modificados || 0)
      : 'sin cambios');
  }
  if (op.actual) partes.push('actual');
  return partes.join(' · ');
}

// Fecha corta de día: "12 ago".
function fechaDia(epoch) {
  if (!epoch) return '—';
  return new Date(epoch * 1000).toLocaleDateString('es-ES', { day: 'numeric', month: 'short' }).split('.').join('');
}

// Span con fecha relativa actualizable (data-relativo) y title absoluto: el
// refrescador de cada minuto reescribe solo su texto sin repintar la vista.
function relativo(epoch, clase) {
  const attrs = (clase ? ' class="' + esc(clase) + '"' : '') +
    (epoch ? ' data-relativo="' + esc(epoch) + '" title="' + esc(fechaAbs(epoch)) + '"' : '');
  return '<span' + attrs + '>' + esc(epoch ? hace(epoch) : '—') + '</span>';
}

function cuando(epoch) { return relativo(epoch); }

function actualizarRelativos(raiz) {
  (raiz || document).querySelectorAll('[data-relativo]').forEach((el) => {
    const epoch = Number(el.dataset.relativo);
    if (epoch) el.textContent = hace(epoch);
  });
}

// Duración entre dos epochs: "12 s", "3 min", "1 h 12 min".
function duracion(inicio, fin) {
  if (!inicio || !fin) return '';
  const s = Math.max(0, Math.round(fin - inicio));
  if (s < 1) return '<1 s';
  if (s < 60) return s + ' s';
  if (s < 3600) {
    const m = Math.floor(s / 60), r = s % 60;
    return r ? m + ' min ' + r + ' s' : m + ' min';
  }
  // Redondear a minutos ANTES de separar horas: si no, 7199 s daba «1 h 60 min».
  const totalMin = Math.round(s / 60);
  const h = Math.floor(totalMin / 60), m = totalMin % 60;
  return m ? h + ' h ' + m + ' min' : h + ' h';
}

// Cadena de consulta a partir de un dict, saltando vacíos: {a:1,b:''} -> "?a=1".
function qs(obj) {
  const p = new URLSearchParams();
  for (const k in obj) {
    if (obj[k] !== null && obj[k] !== undefined && obj[k] !== '') p.set(k, obj[k]);
  }
  const s = p.toString();
  return s ? '?' + s : '';
}

function debounce(fn, ms) {
  let t = null;
  return function () {
    const args = arguments;
    clearTimeout(t);
    t = setTimeout(() => fn.apply(null, args), ms);
  };
}

function movimientoReducido() {
  return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

/* ============================================================
   API: fetch con manejo de 401 y errores humanos
   ============================================================ */

class ErrorApi extends Error {
  constructor(mensaje, codigo) { super(mensaje); this.codigo = codigo || 0; }
}

async function api(ruta, metodo, cuerpo) {
  metodo = metodo || 'GET';
  const opciones = { method: metodo, headers: {} };
  if (metodo !== 'GET') {
    // El servidor exige Content-Type JSON en POST/PUT/DELETE (anti-CSRF).
    opciones.headers['Content-Type'] = 'application/json';
    opciones.body = JSON.stringify(cuerpo || {});
  }
  let r;
  try {
    r = await fetch('/api' + ruta, opciones);
  } catch (e) {
    throw new ErrorApi('sin conexión con el servidor');
  }
  let datos = null;
  try { datos = await r.json(); } catch (e) { /* respuesta sin cuerpo */ }
  if (r.status === 401) {
    if (ruta === '/login' || ruta === '/setup') {
      throw new ErrorApi((datos && datos.error !== 'auth' && datos.error) || 'usuario o contraseña incorrectos', 401);
    }
    if (app.auth) {
      app.auth = false;
      pintarCabecera();
      location.hash = '#/login';
    }
    throw new ErrorApi('la sesión ha caducado', 401);
  }
  if (!r.ok) throw new ErrorApi((datos && datos.error) || ('error ' + r.status), r.status);
  return datos;
}

/* ---------- foco al repintar ---------- */

// Sustituye el HTML de una zona sin tirar el foco al body si estaba dentro:
// busca el equivalente por id, servidor, acción o enlace.
function reemplazarConFoco(zona, html) {
  const activo = document.activeElement;
  let selector = null;
  if (activo && zona.contains(activo)) {
    if (activo.dataset && activo.dataset.srv) selector = '[data-srv="' + activo.dataset.srv + '"]';
    else if (activo.dataset && activo.dataset.accion) selector = '[data-accion="' + activo.dataset.accion + '"]';
    else if (activo.id) selector = '#' + activo.id;
    else if (activo.getAttribute && activo.getAttribute('href')) {
      selector = 'a[href="' + activo.getAttribute('href').replace(/"/g, '\\"') + '"]';
    }
  }
  zona.innerHTML = html;
  if (!selector) return;
  const nuevo = zona.querySelector(selector);
  if (nuevo && typeof nuevo.focus === 'function' && !nuevo.disabled) nuevo.focus();
}

/* ---------- toasts discretos ---------- */

function toast(mensaje, tipo) {
  const caja = document.getElementById('avisos');
  const d = document.createElement('div');
  d.className = 'aviso ' + (tipo === 'ok' ? 'aviso--ok' : 'aviso--error');
  d.innerHTML = ico(tipo === 'ok' ? 'check' : 'alerta', 15) + '<span></span>';
  d.lastElementChild.textContent = mensaje;
  caja.appendChild(d);
  setTimeout(() => {
    d.classList.add('saliendo');
    setTimeout(() => d.remove(), 250);
  }, 4200);
}

/* ---------- modal de confirmación ---------- */

let modalActual = null;

// Cierra el modal activo (si lo hay). `devolverFoco` se omite al cambiar de
// vista: el elemento que tenía el foco se va a destruir de todos modos.
function cerrarModal(valor, devolverFoco) {
  const m = modalActual;
  if (!m) return;
  modalActual = null;
  document.removeEventListener('keydown', m.tecla);
  const caja = document.getElementById('modal');
  if (caja) caja.innerHTML = '';
  if (devolverFoco !== false && m.anterior && m.anterior.isConnected &&
      typeof m.anterior.focus === 'function') {
    m.anterior.focus();
  }
  m.resolver(valor);
}

function confirmar(tituloTxt, mensaje, textoBoton) {
  if (modalActual) cerrarModal(false);
  const anterior = document.activeElement;
  return new Promise((res) => {
    const caja = document.getElementById('modal');
    caja.innerHTML =
      '<div class="velo">' +
      '<div class="modal" role="alertdialog" aria-modal="true" aria-label="' + esc(tituloTxt) + '">' +
      '<h2>' + esc(tituloTxt) + '</h2>' +
      '<p>' + esc(mensaje) + '</p>' +
      '<div class="modal-acciones">' +
      '<button class="boton" data-no>Cancelar</button>' +
      '<button class="boton boton--peligro-lleno" data-si>' + esc(textoBoton || 'Borrar') + '</button>' +
      '</div></div></div>';
    const modal = caja.querySelector('.modal');
    const cerrar = (v) => {
      if (modalActual && modalActual.resolver === res) cerrarModal(v);
      else res(v);
    };
    const focusables = () => Array.from(modal.querySelectorAll(
      'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), ' +
      'textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'));
    const tecla = (e) => {
      if (e.key === 'Escape') { e.preventDefault(); cerrar(false); return; }
      if (e.key !== 'Tab') return;
      const lista = focusables();
      if (!lista.length) { e.preventDefault(); return; }
      const primero = lista[0], ultimo = lista[lista.length - 1];
      const actual = document.activeElement;
      if (!modal.contains(actual)) {
        e.preventDefault();
        (e.shiftKey ? ultimo : primero).focus();
      } else if (e.shiftKey && actual === primero) {
        e.preventDefault(); ultimo.focus();
      } else if (!e.shiftKey && actual === ultimo) {
        e.preventDefault(); primero.focus();
      }
    };
    modalActual = { resolver: res, tecla: tecla, anterior: anterior };
    document.addEventListener('keydown', tecla);
    caja.querySelector('[data-no]').addEventListener('click', () => cerrar(false));
    caja.querySelector('[data-si]').addEventListener('click', () => cerrar(true));
    caja.querySelector('.velo').addEventListener('click', (e) => {
      if (e.target === e.currentTarget) cerrar(false);
    });
    caja.querySelector('[data-no]').focus();
  });
}

/* ============================================================
   Estado global y sondeo de /api/estado
   ============================================================ */

const app = {
  auth: false,
  configurado: true,
  version: '',
  deriva: 0,               // reloj del servidor - reloj local (segundos)
  servidores: [],
  escaneando: {},          // {servidor_id: {fase, dirs, entradas}}
  avisos: { disponible: false, activo: false }
};

let alSondeo = null;       // hook de la vista actual: fn(idsTerminados)
let alSalirVista = null;   // hook de limpieza de la vista actual (listeners globales)
let generacion = 0;        // token anti-carreras entre renders asíncronos
let tempSondeo = null;
let sondeando = false;
let secEstado = 0;         // nº de orden de la última petición a /api/estado
let secAplicada = 0;       // nº de orden del último estado ya volcado en `app`

function srvPorId(id) {
  for (const s of app.servidores) if (s.id === id) return s;
  return null;
}

function hayEscaneo() {
  if (Object.keys(app.escaneando).length) return true;
  return app.servidores.some((s) => s.corriendo || s.en_cola);
}

// Vuelca la respuesta de /api/estado en `app`. Devuelve los ids de servidor
// cuyo escaneo acaba de terminar (para que la vista recargue).
// `orden` es el número de la petición que trajo esta respuesta (ver
// pedirEstado): una respuesta más vieja que la última aplicada se descarta.
// Sin esto, un sondeo en vuelo pisa el estado fresco que se pide justo después
// de borrar o guardar un servidor (el borrado reaparecía en la rejilla).
function aplicarEstado(r, orden) {
  if (!r) return [];
  if (orden == null) orden = ++secEstado;
  if (orden <= secAplicada) return [];   // llega tarde: no pisa lo fresco
  secAplicada = orden;
  const antes = app.escaneando || {};
  const eraAuth = app.auth;
  const avisosAntes = app.avisos || { disponible: false, activo: false };
  app.auth = !!r.auth;
  if (r.configurado !== undefined) app.configurado = !!r.configurado;
  if (r.auth) {
    app.configurado = true;
    app.version = r.version || app.version;
    if (r.ahora) app.deriva = r.ahora - Date.now() / 1000;
    app.servidores = r.servidores || [];
    app.escaneando = r.escaneando || {};
    const av = r.avisos && typeof r.avisos === 'object' ? r.avisos : {};
    app.avisos = { disponible: !!av.disponible, activo: !!av.activo };
  } else {
    app.servidores = [];
    app.escaneando = {};
    app.avisos = { disponible: false, activo: false };
  }
  if (eraAuth !== app.auth) {
    pintarCabecera();
    programarSondeo();
    if (!app.auth && !enPantallaAcceso()) location.hash = '#/login';
  } else if (!!avisosAntes.disponible !== !!app.avisos.disponible) {
    pintarCabecera();
  }
  const terminados = [];
  for (const k in antes) {
    if (!(k in app.escaneando)) terminados.push(parseInt(k, 10));
  }
  return terminados;
}

// Pide /api/estado numerando la petición, para que las respuestas que se
// crucen se apliquen en orden. Devuelve lo mismo que aplicarEstado.
async function pedirEstado() {
  const orden = ++secEstado;
  const r = await api('/estado');
  fallosSondeo = 0;
  quitarSinConexion();
  return aplicarEstado(r, orden);
}

let fallosSondeo = 0;

function mostrarSinConexion() {
  if (document.getElementById('sin-conexion')) return;
  const caja = document.getElementById('avisos') || document.body;
  if (!caja) return;
  const d = document.createElement('div');
  d.id = 'sin-conexion';
  d.className = 'aviso';
  d.setAttribute('role', 'status');
  d.innerHTML = ico('alerta', 15) + '<span></span>';
  d.lastElementChild.textContent = 'Sin conexión con el programa';
  caja.appendChild(d);
}

function quitarSinConexion() {
  const d = document.getElementById('sin-conexion');
  if (d) d.remove();
}

async function sondear() {
  if (sondeando) return;
  sondeando = true;
  try {
    const terminados = await pedirEstado();
    if (alSondeo) alSondeo(terminados);
  } catch (e) {
    if (e && e.codigo === 401) {
      fallosSondeo = 0;
      quitarSinConexion();
    } else {
      fallosSondeo++;
      if (fallosSondeo >= 2) mostrarSinConexion();
    }
  } finally {
    sondeando = false;
    programarSondeo();
  }
}

// Cada 5 s si hay escaneo en curso o la pestaña está visible; si no, cada 60 s.
function programarSondeo() {
  clearTimeout(tempSondeo);
  const vivo = app.auth && (hayEscaneo() || document.visibilityState === 'visible');
  tempSondeo = setTimeout(sondear, vivo ? 5000 : 60000);
}

function enPantallaAcceso() {
  const h = location.hash;
  return h === '#/login' || h === '#/setup';
}

/* ============================================================
   Tema claro/oscuro
   ============================================================ */

function temaActual() { return document.documentElement.dataset.mode === 'day' ? 'claro' : 'oscuro'; }

function ponerTema(t) {
  // El tema cambia DE GOLPE, no fundido. Las superficies tienen transiciones
  // propias y el lienzo y el texto saltan al instante, así que sin esto el
  // panel se quedaba casi dos décimas partido: fondo y letras ya del tema
  // nuevo y las tarjetas todavía del viejo. base.css apaga toda transición
  // mientras esté puesto el atributo; hacen falta DOS fotogramas porque el
  // primero es el que aplica los estilos nuevos.
  const raiz = document.documentElement;
  raiz.dataset.temaCambiando = '';
  // La preferencia guardada sigue hablando en claro/oscuro; el atributo que
  // entiende tokens.css habla en day/night.
  raiz.dataset.mode = t === 'claro' ? 'day' : 'night';
  requestAnimationFrame(function () {
    requestAnimationFrame(function () { delete raiz.dataset.temaCambiando; });
  });
  try { localStorage.setItem('ftpstalker-tema', t); } catch (e) { /* modo privado */ }
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.content = t === 'claro' ? '#f2f0e9' : '#0a0c12';
  pintarCabecera();
}

/* ============================================================
   Componentes compartidos
   ============================================================ */

function tituloPestana(nombre) { document.title = nombre + ' — ftpstalker'; }

/* Contadores +N −B ~M coloreados. Con animar=true suben animados.
   Las pastillas a cero NO se escriben: un «~0» ocupa el mismo sitio que un
   dato, va sin color y su borde es el mismo hilo que el de la tarjeta, así que
   se lee como un agujero al lado de sus hermanas. Que la terna quede en dos
   pastillas no es un problema: quien llama ya dice con palabras («sin
   cambios», «primera foto») el caso de los tres ceros.
   Cada pastilla lleva su title en cristiano: «+694» no dice qué son 694. */
const PALABRA_CNT = { n: 'nuevos', b: 'borrados', m: 'modificados' };

function cnts(n, b, m, animar) {
  n = n || 0; b = b || 0; m = m || 0;
  const parte = (v, clase, prefijo) => {
    if (!v) return '';
    const attrs = animar ? ' data-animar="' + v + '" data-prefijo="' + prefijo + '"' : '';
    return '<span class="cnt cnt--' + clase + '" title="' + num(v) + ' ' + PALABRA_CNT[clase] + '"' +
      attrs + '>' + prefijo + num(v) + '</span>';
  };
  return '<span class="cnts">' + parte(n, 'n', '+') + parte(b, 'b', '−') + parte(m, 'm', '~') + '</span>';
}

// Anima los [data-animar] de un contenedor: el número sube de 0 al valor final.
function animarNumeros(raiz) {
  if (movimientoReducido()) return;
  raiz.querySelectorAll('[data-animar]').forEach((el) => {
    const fin = parseInt(el.dataset.animar, 10) || 0;
    const pre = el.dataset.prefijo || '';
    if (!fin) return;
    const t0 = performance.now();
    const dur = 600;
    const paso = (t) => {
      const p = Math.min(1, (t - t0) / dur);
      const v = Math.round(fin * (1 - Math.pow(1 - p, 3)));
      el.textContent = pre + num(v);
      if (p < 1) requestAnimationFrame(paso);
    };
    requestAnimationFrame(paso);
  });
}

// Cuando la chispa no puede decir nada útil, un texto tranquilo en su sitio:
// una barra suelta no es un dato, es ruido.
function notaChispa(texto, titulo) {
  return '<span class="chispa chispa--nota"' + (titulo ? ' title="' + esc(titulo) + '"' : '') +
    '>' + esc(texto) + '</span>';
}

// Mediana de una lista YA ordenada de menor a mayor (interpolación no: con
// treinta datos como mucho, el elemento más cercano vale y no miente).
function escalaChispa(lista) {
  const orden = lista.filter((v) => v > 0).sort((a, b) => a - b);
  if (!orden.length) return 1;
  return Math.max(orden[Math.floor((orden.length - 1) / 2)], 1);
}

// Los treinta últimos escaneos de una racha, del más viejo al más nuevo. La
// ventana la comparten la chispa y el cálculo del techo común: si cada uno
// mirara escaneos distintos, la escala no cuadraría con lo dibujado.
function datosChispa(racha) {
  return (racha || []).slice().sort((a, b) => a.id - b.id).slice(-30);
}

/* Techo COMPARTIDO por toda la rejilla, de un solo recorrido por los
   servidores. Sin él cada tarjeta se normalizaba sola y el servidor que más se
   había movido (+120 −114) dibujaba barras MÁS BAJAS que uno que se movió la
   mitad (+45 −45), a un palmo de distancia y con las cifras justo debajo
   desmintiéndolo. El ojo compara alturas antes de leer cifras: si las alturas
   mienten, las dos cosas dejan de valer.
   Nuevos y borrados comparten techo (son la misma magnitud hacia arriba y
   hacia abajo); los modificados llevan el suyo porque no son una barra sino el
   grosor del trazo de la base. */
function techosRejilla(servidores) {
  const nb = [], m = [];
  for (const s of servidores || []) {
    // El pico de CADA servidor, no todos sus valores: si no, el que mas
    // escaneos tiene manda sobre la escala solo por tener mas muestras.
    let pn = 0, pm = 0;
    for (const d of datosChispa(s.racha)) {
      pn = Math.max(pn, d.nuevos || 0, d.borrados || 0);
      pm = Math.max(pm, d.modificados || 0);
    }
    if (pn) nb.push(pn);
    if (pm) m.push(pm);
  }
  // La MEDIANA de esos picos, no el percentil 90: con un servidor que un día
  // movió 300 archivos entre otros que mueven 50, el p90 se iba tras el pico y
  // dejaba a los demás en puntitos invisibles. Con la mediana, la actividad
  // corriente llena la altura y el atípico se sale por arriba con su muesca,
  // que es exactamente para lo que está la muesca.
  return { nb: escalaChispa(nb), m: escalaChispa(m) };
}

/* Chispa de actividad: barras divergentes desde una base central — nuevos hacia
   arriba, borrados hacia abajo, modificados como un trazo ámbar sobre la propia
   base. Así se lee de un golpe si un servidor crece o se vacía, que es la
   pregunta que trae al usuario al panel.

   Cuatro decisiones que parecen detalles y no lo son:
   - viewBox de 300×34 con preserveAspectRatio="none": la caja del SVG mide
     esos mismos 34 px de alto en la hoja, así que una unidad de viewBox es un
     píxel clavado y las alturas de barra caen en píxel entero (con 34 en una
     caja de 30 todo se aplastaba un 12 % y ninguna altura caía redonda). Lo
     único que se estira es el eje horizontal, así que la chispa ocupa todo el
     ancho de la tarjeta sin deformar nada que se note. Si alguien cambia H
     aquí, hay que cambiar la altura en componentes.css: van en pareja.
   - Una ranura por escaneo repartida a lo ancho, no treinta fijas: con cinco
     escaneos, treinta ranuras dejarían cinco palitos apiñados en el borde
     derecho y el resto de la tarjeta vacío, que es justo lo que había que
     arreglar.
   - La escala se recorta por la mediana de los picos: un pico de 400 sobre
     treses dejaría el resto a ras de suelo. Lo que se sale del techo se dibuja
     partido (una muesca separada de la punta) para que el recorte se vea, no se
     disimule.
   - Cada columna es un <g> con su <title> y una zona de captura a todo lo alto:
     el puntero encuentra la barra sin tener que clavarla, y el CSS atenúa las
     hermanas con :has().

   `techos` ({nb, m}) llega de fuera para que TODAS las chispas de la rejilla
   compartan escala y sus alturas se puedan comparar entre tarjetas — que es lo
   único para lo que sirve poner siete gráficas juntas. Si no llega (una chispa
   suelta, fuera de la rejilla), se calcula con lo que tiene a mano.

   Los colores NO viajan en atributos fill: los pone componentes.css por clase
   (.chispa-n/.chispa-b/.chispa-m) para que el tema claro salga solo. */
function chispa(racha, techos) {
  const datos = datosChispa(racha);
  const suma = (d) => (d.nuevos || 0) + (d.borrados || 0) + (d.modificados || 0);
  if (!datos.length) return notaChispa('aún sin escaneos con éxito', '');
  if (datos.length === 1) {
    return notaChispa(suma(datos[0]) ? 'un solo escaneo' : 'primera foto', fechaAbs(datos[0].fin));
  }
  if (!datos.some(suma)) {
    return notaChispa('sin cambios aún', datos.length + ' escaneos seguidos sin un solo cambio');
  }

  const W = 300, H = 34, BASE = 17, MAX = 15;     // unidades del viewBox
  const paso = W / datos.length;
  // El viewBox se estira a lo ancho de la tarjeta: una unidad horizontal acaba
  // valiendo kilo y medio de pixel, asi que la barra se escribe estrecha a
  // proposito. Con el tope de 3.4 ninguna pasa de ~5 px en pantalla, que es lo
  // que hace que esto se lea como una serie y no como bloques sueltos.
  const ancho = Math.min(paso * 0.42, 3.4);
  const radio = Math.min(1.6, ancho / 2);

  // Techo compartido: el de la rejilla si viene, y si no el de esta serie.
  const propios = techos || techosRejilla([{ racha: datos }]);
  const techo = propios.nb, techoM = propios.m;

  // Curva entre lineal y raíz: los movimientos pequeños se ven sin que los
  // grandes dejen de dominar.
  const alto = (v) => Math.max(4, MAX * Math.pow(Math.min(1, v / techo), 0.65));
  const caja = (clase, x, y, w, h, rx) =>
    '<rect class="' + clase + '" x="' + x.toFixed(2) + '" y="' + y.toFixed(2) +
    '" width="' + w.toFixed(2) + '" height="' + h.toFixed(2) + '" rx="' + rx + '"/>';

  let recortadas = 0, totN = 0, totB = 0, totM = 0;
  let barras = '';
  datos.forEach((d, i) => {
    const n = d.nuevos || 0, b = d.borrados || 0, m = d.modificados || 0;
    totN += n; totB += b; totM += m;
    const cx = (i + 0.5) * paso;
    const x = cx - ancho / 2;
    const pista = fechaDia(d.fin) + ' · +' + num(n) + ' −' + num(b) + ' ~' + num(m);

    // Sobre la base: trazo ámbar si hubo modificados (más grueso cuantos más),
    // y si no, un nudo discreto que dice «aquí hubo escaneo y no se movió».
    // El trazo es más ancho que la barra a propósito: las barras de nuevos y
    // borrados le pasan por encima y, si midiera lo mismo, en una columna con
    // las tres cosas el ámbar desaparecería del todo.
    let cuerpo;
    if (m) {
      const grosor = 2.2 + 2.6 * Math.min(1, m / techoM);
      const anchoM = Math.min(paso * 0.9, 6);
      cuerpo = caja('chispa-m', cx - anchoM / 2, BASE - grosor / 2, anchoM, grosor, 1.4);
    } else if (!n && !b) {
      cuerpo = caja('chispa-quieta', cx - 1.1, BASE - 1.1, 2.2, 2.2, 1.1);
    } else {
      cuerpo = '';
    }
    // Nuevos hacia arriba, borrados hacia abajo. `arriba` evita duplicar el
    // dibujo de la barra y el de su muesca de recorte.
    const brazo = (v, arriba, clase) => {
      if (!v) return '';
      const h = alto(v);
      const corte = v > techo;
      if (corte) recortadas++;
      const cuerpoH = corte ? h - 3.2 : h;
      const y = arriba ? BASE - cuerpoH : BASE;
      // radio proporcional: con el fijo, una barra de 4 px se redondeaba hasta
      // convertirse en un punto y dejaba de leerse como barra
      const rx = Math.min(radio, cuerpoH / 2.5);
      let g = caja(clase + (corte ? ' chispa-corte' : ''), x, y, ancho, cuerpoH, rx);
      if (corte) {
        // muesca: un trocito suelto más allá de la punta, como un eje partido
        g += caja(clase + ' chispa-corte', x, arriba ? BASE - h : BASE + h - 1.4, ancho, 1.4, 0.7);
      }
      return g;
    };
    cuerpo += brazo(n, true, 'chispa-n');
    cuerpo += brazo(b, false, 'chispa-b');

    barras += '<g class="chispa-barra" data-i="' + i + '"' + (suma(d) ? '' : ' data-vacia="1"') + '>' +
      '<title>' + esc(pista) + '</title>' +
      '<rect class="chispa-zona" x="' + (cx - paso / 2).toFixed(2) + '" y="0" width="' + paso.toFixed(2) +
      '" height="' + H + '"/>' + cuerpo + '</g>';
  });

  const resumen = 'actividad de los últimos ' + datos.length + ' escaneos: ' +
    num(totN) + ' nuevos, ' + num(totB) + ' borrados, ' + num(totM) + ' modificados';
  return '<svg class="chispa chispa-svg" viewBox="0 0 ' + W + ' ' + H +
    '" preserveAspectRatio="none" role="img" aria-label="' + esc(resumen) + '"' +
    ' data-barras="' + datos.length + '"' + (recortadas ? ' data-recorte="' + recortadas + '"' : '') + '>' +
    caja('chispa-base', 0, BASE - 0.75, W, 1.5, 0.75) + barras + '</svg>';
}

// Normaliza una entrada de árbol/snapshot venga con claves largas o cortas.
function normEntrada(e) {
  const ruta = e.ruta != null ? e.ruta : (e.r != null ? e.r : '');
  const nombre = e.nombre != null ? e.nombre : (String(ruta).split('/').pop() || ruta);
  return {
    ruta: ruta,
    nombre: nombre,
    tipo: e.tipo || e.t || 'f',
    tam: e.tam !== undefined ? e.tam : (e.s !== undefined ? e.s : null),
    fecha: e.fecha !== undefined ? e.fecha : (e.m !== undefined ? e.m : null),
    cambio: e.cambio || null
  };
}

/* Icono por extensión. Un espejo FTP es casi siempre la misma media docena de
   familias (tarballs, firmas, paquetes, imágenes); distinguirlas de un vistazo
   es lo que convierte el muro de nombres en algo que se escanea con el ojo.
   Solo las extensiones que de verdad aparecen en espejos y NAS: lo demás cae
   en el icono genérico, que nunca es un error. */
const EXT_ICONO = {
  gz: 'archComprimido', tgz: 'archComprimido', bz2: 'archComprimido', tbz: 'archComprimido',
  xz: 'archComprimido', txz: 'archComprimido', zst: 'archComprimido', lz: 'archComprimido',
  lzma: 'archComprimido', tar: 'archComprimido', zip: 'archComprimido', rar: 'archComprimido',
  '7z': 'archComprimido', arj: 'archComprimido', cab: 'archComprimido', z: 'archComprimido',
  deb: 'archPaquete', rpm: 'archPaquete', apk: 'archPaquete', msi: 'archPaquete',
  dmg: 'archPaquete', pkg: 'archPaquete', exe: 'archPaquete', jar: 'archPaquete',
  whl: 'archPaquete', egg: 'archPaquete', snap: 'archPaquete', appimage: 'archPaquete',
  sig: 'archFirma', asc: 'archFirma', gpg: 'archFirma', pgp: 'archFirma', pem: 'archFirma',
  crt: 'archFirma', md5: 'archFirma', sha1: 'archFirma', sha256: 'archFirma', sha512: 'archFirma',
  png: 'archImagen', jpg: 'archImagen', jpeg: 'archImagen', gif: 'archImagen', webp: 'archImagen',
  svg: 'archImagen', bmp: 'archImagen', tif: 'archImagen', tiff: 'archImagen', ico: 'archImagen',
  avif: 'archImagen', heic: 'archImagen', psd: 'archImagen', raw: 'archImagen',
  mp3: 'archAudio', flac: 'archAudio', wav: 'archAudio', ogg: 'archAudio', m4a: 'archAudio',
  aac: 'archAudio', opus: 'archAudio', wma: 'archAudio', aiff: 'archAudio',
  mp4: 'archVideo', mkv: 'archVideo', avi: 'archVideo', mov: 'archVideo', webm: 'archVideo',
  wmv: 'archVideo', flv: 'archVideo', m4v: 'archVideo', mpg: 'archVideo', mpeg: 'archVideo',
  iso: 'archDisco', img: 'archDisco', bin: 'archDisco', cue: 'archDisco', vhd: 'archDisco',
  qcow2: 'archDisco', vmdk: 'archDisco', dsk: 'archDisco',
  txt: 'archTexto', md: 'archTexto', rst: 'archTexto', log: 'archTexto', nfo: 'archTexto',
  diz: 'archTexto', pdf: 'archTexto', doc: 'archTexto', docx: 'archTexto', odt: 'archTexto',
  rtf: 'archTexto', tex: 'archTexto', csv: 'archTexto', tsv: 'archTexto', xls: 'archTexto',
  xlsx: 'archTexto', ods: 'archTexto',
  c: 'archCodigo', h: 'archCodigo', cpp: 'archCodigo', hpp: 'archCodigo', cc: 'archCodigo',
  py: 'archCodigo', js: 'archCodigo', mjs: 'archCodigo', ts: 'archCodigo', sh: 'archCodigo',
  bash: 'archCodigo', pl: 'archCodigo', rb: 'archCodigo', go: 'archCodigo', rs: 'archCodigo',
  java: 'archCodigo', php: 'archCodigo', html: 'archCodigo', htm: 'archCodigo', css: 'archCodigo',
  json: 'archCodigo', xml: 'archCodigo', yml: 'archCodigo', yaml: 'archCodigo', toml: 'archCodigo',
  ini: 'archCodigo', conf: 'archCodigo', cfg: 'archCodigo', sql: 'archCodigo', patch: 'archCodigo',
  diff: 'archCodigo', m4: 'archCodigo', am: 'archCodigo', in: 'archCodigo'
};

// Nombres sin extensión que en un espejo son siempre texto plano.
const NOMBRE_ICONO = {
  readme: 'archTexto', license: 'archTexto', licence: 'archTexto', copying: 'archTexto',
  changelog: 'archTexto', news: 'archTexto', authors: 'archTexto', install: 'archTexto',
  makefile: 'archCodigo', dockerfile: 'archCodigo'
};

function iconoDeNombre(nombre) {
  const n = String(nombre || '').toLowerCase();
  if (Object.prototype.hasOwnProperty.call(NOMBRE_ICONO, n)) return NOMBRE_ICONO[n];
  const punto = n.lastIndexOf('.');
  if (punto <= 0 || punto === n.length - 1) return 'archivo';
  const ext = n.slice(punto + 1);
  // `.tar.gz` y `.tar.xz` ya caen en comprimido por la última extensión; las
  // firmas van detrás de otra extensión (`.tar.gz.sig`) y también.
  return Object.prototype.hasOwnProperty.call(EXT_ICONO, ext) ? EXT_ICONO[ext] : 'archivo';
}

function icoEntrada(tipo, t, nombre) {
  if (tipo === 'd') return ico('carpeta', t || 15, 'ico--dir');
  if (tipo === 'l') return ico('enlace', t || 15, 'ico--enlace');
  return ico(nombre ? iconoDeNombre(nombre) : 'archivo', t || 15, 'ico--archivo');
}

const NOMBRE_CAMBIO = { N: 'nuevo', B: 'borrado', M: 'modificado' };

// Celda de tamaño para una fila de cambio; en M enseña antes → después con
// delta. Cada trozo en su span: la flecha es decoración (aria-hidden) y el CSS
// puede alinear las dos cifras en columna sin tocar el texto.
function celdaTam(f) {
  if (f.es_dir) return '<span class="terc">carpeta</span>';
  if (f.tipo === 'M') {
    // Los espacios entre los <span> son a propósito: si el CSS los pone en
    // fila con `gap` no estorban (el hueco en blanco no crea ítem), y si no
    // lo hace, las tres cifras siguen sin pegarse unas a otras.
    return '<span class="tam-antes">' + esc(tam(f.tam_antes)) + '</span> ' +
      '<span class="tam-flecha" aria-hidden="true">→</span> ' +
      '<span class="tam-despues">' + esc(tam(f.tam_despues)) + '</span> ' +
      deltaTam(f.tam_antes, f.tam_despues);
  }
  if (f.tipo === 'B') return '<span class="tam-antes">' + esc(tam(f.tam_antes)) + '</span>';
  return '<span class="tam-despues">' + esc(tam(f.tam_despues)) + '</span>';
}

const PASO_LISTA = 500;

function textoMas(quedan) {
  return 'Mostrar ' + num(PASO_LISTA) + ' más (quedan ' + num(quedan) + ')';
}

// Lista de cambios agrupada por carpeta (la usan la cronología y comparar).
// La cabecera de cada grupo es pegajosa por CSS: por eso va como hermana de
// las filas dentro de .grupo-carpeta y NADIE puede meter overflow por medio.
// Solo se pintan las primeras `mostradas` filas: con 40.000 el DOM tarda diez
// segundos en montarse, y el resto se pide o se enseña de quinientas en quinientas.
function htmlListaCambios(filas, total, mostradas) {
  if (!filas.length) {
    return '<div class="fila-mas">ningún cambio con estos filtros</div>';
  }
  const limite = mostradas == null ? PASO_LISTA : mostradas;
  const render = filas.slice(0, limite);
  const grupos = new Map();
  for (const f of render) {
    const clave = f.carpeta || '';
    if (!grupos.has(clave)) grupos.set(clave, []);
    grupos.get(clave).push(f);
  }
  let s = '<div class="lista-cambios">';
  grupos.forEach((lista, carpeta) => {
    s += '<div class="grupo-carpeta">' +
      '<div class="grupo-carpeta-cab">' + ico('carpeta', 13) +
      '<span class="grupo-carpeta-ruta mono">/' + esc(carpeta) + '</span>' +
      // La unidad va escrita. Sin ella la cabecera ponía «/2026 84» y el 84 se
      // leía como un tramo más de la ruta o como el nombre de la carpeta.
      '<span class="grupo-carpeta-n" title="cambios en esta carpeta"><b>' + num(lista.length) + '</b> ' +
      (lista.length === 1 ? 'cambio' : 'cambios') + '</span></div>';
    for (const f of lista) {
      const fecha = f.fecha_despues || f.fecha_antes || '';
      s += '<div class="fila-cambio" data-tipo="' + esc(f.tipo) + '">' +
        '<span class="insig insig--' + esc(f.tipo) + '" title="' +
        (NOMBRE_CAMBIO[f.tipo] || 'cambio') + '">' + esc(f.tipo) + '</span>' +
        '<span class="nombre' + (f.tipo === 'B' ? ' borrado' : '') + '">' +
        icoEntrada(f.es_dir ? 'd' : 'f', 14, f.nombre) + '<span class="mono">' + esc(f.nombre) + '</span></span>' +
        '<span class="tam">' + celdaTam(f) + '</span>' +
        (fecha ? '<span class="fecha">' + esc(fecha) + '</span>' : '') +
        '</div>';
    }
    s += '</div>';
  });
  s += '</div>';
  if (total > render.length) {
    s += '<div class="fila-mas"><button type="button" class="boton boton--mini" data-mas-cambios>' +
      esc(textoMas(total - render.length)) + '</button></div>';
  }
  return s;
}

// Caja de error inline: el mismo aspecto en todas las vistas.
function cajaError(texto) {
  return '<div class="caja-error">' + ico('alerta', 15) + '<span>' + esc(texto) + '</span></div>';
}

/* ---------- esqueletos de carga ---------- */

function esqTarjetas(n) {
  let s = '<div class="rejilla-srv" aria-hidden="true">';
  for (let i = 0; i < n; i++) s += '<div class="esq esq-tarjeta"></div>';
  return s + '</div>';
}

function esqBloques(n) {
  let s = '<div aria-hidden="true">';
  for (let i = 0; i < n; i++) s += '<div class="esq esq-bloque"></div>';
  return s + '</div>';
}

function esqLineas(n) {
  let s = '<div aria-hidden="true">';
  for (let i = 0; i < n; i++) s += '<div class="esq esq-linea" style="width:' + (88 - i * 13) + '%"></div>';
  return s + '</div>';
}

/* ============================================================
   Cabecera fija
   ============================================================ */

let campanaNodo = null;
let campanaCtl = null;

function destruirCampana() {
  if (campanaCtl && typeof campanaCtl.destruir === 'function') {
    try { campanaCtl.destruir(); } catch (e) { /* no debe impedir cerrar sesión */ }
  }
  campanaCtl = null;
  if (campanaNodo) {
    if (campanaNodo.parentNode) campanaNodo.parentNode.removeChild(campanaNodo);
    campanaNodo = null;
  }
}

function pintarCabecera() {
  const acciones = document.getElementById('cabecera-acciones');
  if (!app.auth) { destruirCampana(); acciones.innerHTML = ''; return; }
  const oscuro = temaActual() === 'oscuro';
  acciones.innerHTML =
    '<button class="boton boton--icono" id="btn-tema" title="Cambiar a tema ' + (oscuro ? 'claro' : 'oscuro') +
    '" aria-label="Cambiar a tema ' + (oscuro ? 'claro' : 'oscuro') + '">' + ico(oscuro ? 'sol' : 'luna', 20) + '</button>' +
    '<a class="boton boton--icono" href="#/ajustes" title="Ajustes" aria-label="Ajustes">' + ico('ajustes', 20) + '</a>';
  acciones.querySelector('#btn-tema').addEventListener('click', () => {
    ponerTema(temaActual() === 'oscuro' ? 'claro' : 'oscuro');
  });
  if (app.avisos && app.avisos.disponible) {
    if (!campanaNodo) {
      campanaNodo = document.createElement('div');
      campanaNodo.id = 'campana-notificaciones';
      campanaCtl = montarCampana(campanaNodo);
    }
    acciones.insertBefore(campanaNodo, acciones.firstChild);
    if (campanaCtl && typeof campanaCtl.actualizar === 'function') {
      try { campanaCtl.actualizar(); } catch (e) { /* la campana no tumba la cabecera */ }
    }
  } else {
    destruirCampana();
  }
}

/* ============================================================
   Vista: panel (#/)
   ============================================================ */

function puertoVisible(srv) {
  if (srv.puerto) return srv.puerto;
  return srv.cifrado === 'implicito' ? 990 : 21;
}

/* Insignia de cifrado: candado + TLS. El candado solo, de 13 px, no se leía
   como «esto va cifrado»; con la palabra al lado no hay que adivinarlo.
   La ausencia de cifrado también se dice, y en ámbar. En una herramienta que
   guarda usuario y contraseña de FTP, «va cifrado» y «no va cifrado» es
   información de seguridad, no un adorno; callándola, un servidor que manda
   las credenciales en claro quedaba visualmente idéntico a uno cifrado, solo
   que sin etiqueta, y no había NADA que mirar para detectarlo. Así la ranura
   nunca está vacía y la columna se compara de un vistazo entre tarjetas.
   Es la misma pastilla en la tarjeta y en la ficha: una pieza, dos vistas. */
function candadoSrv(srv, clase) {
  const base = clase || 'tag tag--ico tarjeta-srv-tls';
  if (srv.cifrado === 'ninguno') {
    // Se dice, pero en voz baja. En ámbar y con la palabra entera («sin
    // cifrar») la pastilla gritaba más que el nombre del servidor y encima le
    // robaba sitio hasta truncarlo, y el FTP plano es lo NORMAL en los espejos
    // públicos: no es una alarma, es un dato. El ámbar se reserva para el
    // formulario, que es donde se elige y donde sí conviene avisar.
    return '<span class="' + base + ' tag--tenue" title="' +
      esc('sin cifrado: credenciales y listados viajan en claro') + '">' +
      ico('candadoAbierto', 12) + ' sin TLS</span>';
  }
  const titulo = srv.cifrado === 'auto' ? 'TLS automático' :
    srv.cifrado === 'implicito' ? 'FTPS implícito' : 'FTPS explícito';
  return '<span class="' + base + '" title="' + esc(titulo) + '">' +
    ico('candado', 12) + ' TLS</span>';
}

// Estado del servidor en una palabra, que es la que gobierna el punto, el
// data-estado de la tarjeta y lo que se dice en el pie.
function estadoSrv(srv) {
  if (srv.corriendo) return 'escaneando';
  if (srv.en_cola) return 'cola';
  if (!srv.activo) return 'pausa';
  if (srv.ultimo && srv.ultimo.estado === 'error') return 'error';
  if (!srv.ultimo) return 'nuevo';
  return 'ok';
}

const TITULO_ESTADO = {
  escaneando: 'escaneando ahora', cola: 'en cola', pausa: 'en pausa',
  error: 'último escaneo con error', nuevo: 'sin escanear todavía', ok: 'al día'
};

function puntoSrv(srv, estado) {
  const e = estado || estadoSrv(srv);
  return '<span class="punto punto--' + e + '" data-estado="' + e +
    '" title="' + TITULO_ESTADO[e] + '"></span>';
}

function lineaProximo(srv) {
  if (srv.corriendo) return 'escaneando…';
  if (srv.en_cola) return 'en cola';
  if (!srv.activo) return 'en pausa';
  if (!srv.proximo) return 'sin programar';
  return relativo(srv.proximo);
}

/* Nombre de transición compartido entre la tarjeta del panel y la cabecera de
   su ficha: al navegar, una se transforma en la otra. Dos elementos con el
   mismo nombre a la vez rompen la transición entera, así que `vtSrv` recuerda
   de quién es el nombre y solo lo lleva el que está en pantalla; el router lo
   suelta en cuanto se va a una vista que no es ninguna de las dos. */
let vtSrv = null;

function estiloVT(id) {
  // Number(): el nombre acaba dentro de un atributo style, y ahí no entra
  // nada que no sea un número aunque el servidor se vuelva loco.
  return vtSrv === id ? ' style="view-transition-name:srv-' + Number(id) + '"' : '';
}

/* Tarjeta de servidor. Jerarquía de arriba abajo: quién es, dónde está, qué le
   pasa (error si lo hay), cómo se ha movido (pulso) y cuándo.
   El estado viaja dos veces a propósito: como modificador de clase, que es lo
   que estila el CSS, y como data-estado, que es lo que se puede leer desde
   fuera sin depender de los nombres de clase. */
function htmlTarjetaSrv(srv, animar, techos) {
  const u = srv.ultimo;
  const estado = estadoSrv(srv);
  const MODIF = { error: ' tarjeta-srv--error', pausa: ' tarjeta-srv--pausa', nuevo: ' tarjeta-srv--virgen' };

  // El mensaje del FTP puede ser kilométrico; el CSS lo recorta a una línea,
  // pero se corta también aquí por si la hoja no llega: una tarjeta no puede
  // crecer sin fin por un error. El texto entero se queda en el title.
  let error = '';
  if (estado === 'error' && u) {
    const crudo = String(u.error || 'el último escaneo falló');
    const corto = crudo.length > 160 ? crudo.slice(0, 159) + '…' : crudo;
    error = '<p class="tarjeta-srv-error" title="' + esc(crudo) + '">' +
      ico('alerta', 13) + '<span>' + esc(corto) + '</span></p>';
  }

  // Con el ultimo escaneo en error, el mensaje de arriba ya lo cuenta todo:
  // repetirlo en una pastilla («sin datos de este escaneo») solo anade ruido y
  // parece un control. Sin cifras, la fila entera se cae.
  // Tres ceros no son un dato: son ruido con forma de dato. Cuando no hay nada
  // que contar se dice con palabras, y en la primera foto ni eso, que la propia
  // chispa ya lo pone justo encima.
  const movido = (u ? (u.nuevos || 0) + (u.borrados || 0) + (u.modificados || 0) : 0);
  // Cuando la chispa no puede dibujar una serie (un solo escaneo, o ninguno
  // con cambios) escribe ella misma lo que pasa —«primera foto», «sin cambios
  // aún»—, así que una pastilla debajo diciendo lo mismo sobra. Se mira lo
  // mismo que mira chispa() para decidirlo, y no el estado del último escaneo:
  // un servidor tranquilo puede estar en «ok» y no tener nada que contar.
  const racha = srv.racha || [];
  const chispaHabla = racha.length < 2 || !racha.some(
    (d) => (d.nuevos || 0) + (d.borrados || 0) + (d.modificados || 0));
  let cifras = '';
  if (!u) cifras = '<span class="cnt cnt--vacio">aún sin escanear</span>';
  else if (estado === 'error' || chispaHabla) cifras = '';
  else if (!movido) cifras = '<span class="cnt cnt--vacio">sin cambios</span>';
  else cifras = cnts(u.nuevos, u.borrados, u.modificados, animar);

  return '<a class="tarjeta tarjeta-srv' + (MODIF[estado] || '') + '" href="#/srv/' + srv.id +
    '" data-srv="' + srv.id + '" data-estado="' + estado + '"' + estiloVT(srv.id) + '>' +
    (estado === 'escaneando' ? '<span class="barra-indef" aria-hidden="true"></span>' : '') +
    '<div class="tarjeta-srv-cab">' + puntoSrv(srv, estado) +
    // El nombre se recorta con puntos suspensivos cuando la insignia de cifrado
    // le come sitio; el title lo devuelve entero sin abrir la ficha.
    '<h3 title="' + esc(srv.nombre) + '">' + esc(srv.nombre) + '</h3>' + candadoSrv(srv) + '</div>' +
    '<p class="tarjeta-srv-host"><span>' + esc(srv.host) + ':' + esc(puertoVisible(srv)) + '</span></p>' +
    error +
    // La ranura de las cifras se escribe SIEMPRE, aunque vaya vacía: sin ella
    // la chispa se descolgaba 35 px en las tarjetas en error y las tres de una
    // fila dejaban de estar a la misma altura, que es lo único que hace
    // comparable una rejilla.
    '<div class="tarjeta-srv-pulso">' + chispa(srv.racha, techos) +
    '<div class="tarjeta-srv-cifras">' + cifras + '</div></div>' +
    '<div class="tarjeta-srv-pie">' +
    '<span>último: ' + (u ? cuando(u.fin || u.inicio) : 'nunca') + '</span>' +
    '<span>próximo: ' + lineaProximo(srv) + '</span>' +
    '</div></a>';
}

/* Barra de estado del conjunto: una línea tranquila que contesta de un vistazo
   «¿va todo bien y cuánto se ha movido esto?». Los trozos que no aplican no se
   escriben: cero problemas no es un dato que merezca tinta.
   Ojo con las 24 h: la racha son los últimos 30 escaneos, así que en un
   servidor que escanea cada 10 min la cuenta es de lo que cabe en la racha.
   Mejor eso que pedir otro endpoint solo para esta línea. */
function htmlBarraConjunto() {
  const total = app.servidores.length;
  if (!total) return '';
  const limite = ahoraSrv() - 86400;
  let malos = 0, activos = 0, cambios = 0, escaneos24 = 0, proximo = null;
  for (const s of app.servidores) {
    if (s.corriendo || s.en_cola) activos++;
    if (s.ultimo && s.ultimo.estado === 'error') malos++;
    for (const d of (s.racha || [])) {
      if (d.fin && d.fin >= limite) {
        escaneos24++;
        cambios += (d.nuevos || 0) + (d.borrados || 0) + (d.modificados || 0);
      }
    }
    if (s.activo && s.proximo && !s.corriendo && (proximo == null || s.proximo < proximo)) {
      proximo = s.proximo;
    }
  }
  // Un <span> por dato y nada más: los separadores «·» los pone el CSS entre
  // hermanos, así ninguno se queda huérfano al omitir un trozo.
  let s = '';
  const dato = (clase, numero, texto, titulo) => {
    s += '<span' + (clase ? ' class="' + clase + '"' : '') +
      (titulo ? ' title="' + esc(titulo) + '"' : '') + '>' +
      (numero == null ? '' : '<b>' + num(numero) + '</b> ') + esc(texto) + '</span>';
  };

  dato('', total, total === 1 ? 'servidor' : 'servidores');
  if (malos) dato('mal', malos, 'con problemas', 'su último escaneo falló');
  if (activos) dato('', activos, 'escaneando ahora');
  if (escaneos24) {
    if (cambios) dato('', cambios, cambios === 1 ? 'cambio en 24 h' : 'cambios en 24 h');
    else dato('', null, 'sin cambios en 24 h');
  }
  // El <b> no es un capricho: es lo que le da el mono tabular de sus hermanos.
  // Sin él, el único numeral de la línea que se sale de la columna de cifras
  // era justo este, y el ojo se paraba ahí.
  if (proximo != null) {
    s += '<span title="' + esc(fechaAbs(proximo)) + '">próximo <b data-relativo="' + esc(proximo) + '">' +
      esc(hace(proximo)) + '</b></span>';
  }
  return '<p class="estado-conjunto">' + s + '</p>';
}

function vistaPanel() {
  const vista = document.getElementById('vista');
  tituloPestana('panel');
  if (!app.servidores.length) {
    vista.innerHTML =
      '<div class="vacio">' + ico('radar', 44) +
      '<h2>Nada vigilado todavía</h2>' +
      '<p>Añade un servidor FTP y ftpstalker le sacará una primera foto completa. Desde entonces registrará cada archivo nuevo, borrado o modificado, escaneo a escaneo.</p>' +
      '<a class="boton boton--primario" href="#/nuevo">' + ico('mas', 15) + 'Añadir servidor</a>' +
      '</div>';
    // El panel vacío también escucha el sondeo: si otro navegador crea un
    // servidor, la rejilla aparece sin recargar la página.
    alSondeo = () => { if (app.servidores.length) vistaPanel(); };
    return;
  }
  vista.innerHTML =
    '<div class="vista-cab"><h1>Servidores</h1><span class="hueco"></span></div>' +
    '<div id="conjunto"></div>' +
    '<div class="rejilla-srv" id="rejilla"></div>';
  let ultimaFirma = '';
  const pintarRejilla = (animar) => {
    // El progreso de un escaneo no pinta nada en la rejilla: si entraba en la
    // firma, cada sondeo repintaba las tarjetas y se llevaba el foco al body.
    const firma = JSON.stringify(app.servidores);
    if (firma === ultimaFirma) return;
    ultimaFirma = firma;
    const rejilla = document.getElementById('rejilla');
    if (!rejilla) return;
    const conjunto = document.getElementById('conjunto');
    if (conjunto) conjunto.innerHTML = htmlBarraConjunto();
    // Un solo recorrido por los servidores para el techo común de las chispas:
    // las siete tarjetas se dibujan a la misma escala o no se pueden comparar.
    const techos = techosRejilla(app.servidores);
    let s = '';
    for (const srv of app.servidores) s += htmlTarjetaSrv(srv, animar, techos);
    s += '<a class="tarjeta tarjeta-mas" href="#/nuevo">' + ico('mas', 20) + '<span>añadir servidor</span></a>';
    // La entrada escalonada es solo de la primera pintada: el panel se repinta
    // cada sondeo y no puede reanimarse entero cada cinco segundos.
    rejilla.classList.toggle('rejilla-srv--entra', !!animar);
    reemplazarConFoco(rejilla, s);
    if (animar) animarNumeros(rejilla);
  };
  pintarRejilla(true);

  /* El nombre de transición se pone en el clic, no en el pintado: así solo lo
     lleva la tarjeta a la que se va y nunca hay dos iguales en pantalla. El
     listener vive en la rejilla, que sobrevive a los repintados del sondeo. */
  const rejilla = document.getElementById('rejilla');
  rejilla.addEventListener('click', (ev) => {
    const tarjeta = ev.target.closest ? ev.target.closest('.tarjeta-srv') : null;
    if (!tarjeta || !rejilla.contains(tarjeta)) return;
    vtSrv = parseInt(tarjeta.dataset.srv, 10);
    rejilla.querySelectorAll('.tarjeta-srv').forEach((o) => {
      o.style.viewTransitionName = o === tarjeta ? 'srv-' + vtSrv : '';
    });
  });

  alSondeo = () => {
    if (!app.servidores.length) { vistaPanel(); return; }
    pintarRejilla(false);
  };
}

/* ============================================================
   Vista: detalle de servidor (#/srv/<id>) — cronología
   ============================================================ */

function descProg(prog) {
  if (!prog || !prog.cada) return 'sin programación';
  const singular = { minutos: 'minuto', horas: 'hora', dias: 'día', semanas: 'semana', meses: 'mes' };
  const plural = { minutos: 'minutos', horas: 'horas', dias: 'días', semanas: 'semanas', meses: 'meses' };
  const unidad = prog.cada === 1 ? (singular[prog.unidad] || prog.unidad) : (plural[prog.unidad] || prog.unidad);
  let s = 'cada ' + (prog.cada === 1 ? '' : prog.cada + ' ') + unidad;
  const dias = prog.dias_semana || [];
  if (dias.length && dias.length < 7) {
    const letras = ['L', 'M', 'X', 'J', 'V', 'S', 'D'];
    s += ' · solo ' + dias.slice().sort((a, b) => a - b).map((d) => letras[d] || '?').join(' ');
  }
  return s;
}

/* Barra de filtros. `op` deja adaptarla sin duplicarla:
   - `segmentos: false` quita el grupo por tipo de cambio (en el árbol una
     carpeta suele traer una marca sola o ninguna, y cuatro pestañas para eso
     serían tres controles muertos).
   - `busca` cambia el texto del campo, que no es lo mismo buscar en la lista
     de cambios de un escaneo que filtrar dentro de una carpeta.
   - `extra` cuelga a la derecha lo que haga falta (el recuento del árbol). */
function htmlFiltros(tipo, q, op) {
  op = op || {};
  const busca = op.busca || 'buscar ruta…';
  const seg = (valor, etiqueta, clase) =>
    '<button data-tipo="' + valor + '" class="' + clase + '" aria-pressed="' + (tipo === valor) + '">' + etiqueta + '</button>';
  return '<div class="filtros">' +
    (op.segmentos === false ? '' :
      '<div class="segmentos" role="group" aria-label="filtrar por tipo de cambio">' +
      seg('', 'Todos', '') + seg('N', 'Nuevos', 'seg--n') + seg('B', 'Borrados', 'seg--b') + seg('M', 'Modificados', 'seg--m') +
      '</div>') +
    '<div class="buscador">' + ico('buscar', 14) +
    '<input type="text" data-mono id="filtro-q" placeholder="' + esc(busca) + '" value="' + esc(q) +
    '" aria-label="' + esc(busca.split('…').join('')) + '">' +
    '</div>' + (op.extra || '') + '</div>';
}

// Enlaza la barra de filtros; llama a alCambiar() con cada cambio.
function enlazarFiltros(cont, filtros, alCambiar) {
  cont.querySelectorAll('.segmentos button').forEach((b) => {
    b.addEventListener('click', () => {
      filtros.tipo = b.dataset.tipo;
      cont.querySelectorAll('.segmentos button').forEach((o) => o.setAttribute('aria-pressed', String(o === b)));
      alCambiar();
    });
  });
  const campo = cont.querySelector('#filtro-q');
  if (!campo) return;
  campo.addEventListener('input', debounce(() => {
    filtros.q = campo.value.trim();
    alCambiar();
  }, 300));
}

function vistaDetalle(id) {
  const gen = generacion;
  const vista = document.getElementById('vista');
  let srv = srvPorId(id);
  if (!srv) return vista404('Ese servidor no existe (¿borrado desde otra pestaña?).');
  tituloPestana(srv.nombre);
  // La cabecera de esta ficha se queda con el nombre de transición del par:
  // al volver al panel, la tarjeta de este servidor lo recoge y la cabecera se
  // transforma en ella (y no al revés, que sería un salto).
  vtSrv = id;

  const filtros = { tipo: '', q: '' };
  const hrefAviso = (tipo, q) => '#/ajustes/aviso/nuevo' + qs({ srv: id, tipo: tipo, q: q });
  const enlaceAvisoHtml = () => {
    if (!(app.avisos && app.avisos.disponible)) return '';
    const actual = srvPorId(id) || srv;
    const silencio = actual && actual.avisos_modo === 'silencio';
    return '<a class="boton" id="btn-avisarme"' + (silencio ? ' hidden' : '') +
      ' href="' + esc(hrefAviso(filtros.tipo, filtros.q)) + '">' +
      ico('campana', 15) + 'Avisarme de esto</a>';
  };
  const actualizarEnlaceAviso = () => {
    const enlace = document.getElementById('btn-avisarme');
    if (!enlace) return;
    const actual = srvPorId(id) || srv;
    enlace.hidden = !!(actual && actual.avisos_modo === 'silencio');
    enlace.href = hrefAviso(filtros.tipo, filtros.q);
  };
  let escaneos = [];
  let hayMas = false;
  const abiertos = new Set();
  const LIMITE = 50;
  const estadoCambios = new WeakMap();

  /* ----- cabecera del servidor ----- */

  const htmlProgreso = (prog) => {
    if (!prog) return '';
    return '<div class="srv-progreso"><span class="punto punto--escaneando"></span>' +
      '<span>' + esc(prog.fase || 'escaneando') + '</span>' +
      '<span class="mono">' + num(prog.dirs || 0) + ' carpetas · ' + num(prog.entradas || 0) + ' entradas</span></div>';
  };

  const htmlCabSrv = () => {
    srv = srvPorId(id) || srv;
    const u = srv.ultimo;
    const prog = app.escaneando[String(id)];
    /* Tira de datos: cada dato con su etiqueta pequeña encima y el valor
       debajo. Sustituye a la línea corrida de antes, donde ruta, cadencia,
       próximo y totales pesaban exactamente lo mismo y no se veía dónde
       acababa uno y empezaba el siguiente.
       Van <div>/<span> y no <dl>/<dt>/<dd> a posta: los márgenes propios de la
       lista de definiciones (el sangrado de 40 px del <dd>) obligarían a la
       hoja a desmontarlos antes de poder maquetar. */
    const dato = (etiqueta, valor, clase) =>
      '<div class="tira-dato' + (clase ? ' ' + clase : '') + '">' +
      '<span class="et">' + etiqueta + '</span><span class="val">' + valor + '</span></div>';
    let tira = dato('ruta', esc(srv.ruta || '/'), 'tira-dato--ancho') +
      dato('cadencia', esc(descProg(srv.prog))) +
      dato('próximo', lineaProximo(srv));
    if (u && u.num_archivos != null) {
      tira += dato('archivos', num(u.num_archivos)) + dato('tamaño', esc(tam(u.bytes_total)));
    }
    const disponible = !!(app.avisos && app.avisos.disponible);
    const sinVia = !app.avisos || !app.avisos.activo;
    const nAvisos = sinVia ? 0 : (Number(srv.avisos) || 0);
    const modoAvisos = srv.avisos_modo === 'propio' || srv.avisos_modo === 'silencio'
      ? srv.avisos_modo : 'general';
    const textoAvisos = sinVia ? 'sin activar'
      : modoAvisos === 'silencio' ? 'silenciado'
        : modoAvisos === 'propio' ? 'propios'
          : nAvisos === 0 ? 'ninguno' : nAvisos === 1 ? '1 activo' : nAvisos + ' activos';
    const hrefAvisos = disponible ? '#/ajustes/avisos/' + id + '?desde=ficha' : '#/ajustes';
    tira += dato('avisos', '<a href="' + hrefAvisos + '">' + esc(textoAvisos) + '</a>');

    const estado = estadoSrv(srv);
    return '<div class="srv-cab">' +
      '<a class="miga" href="#/">' + ico('flechaIzq', 14) + 'panel</a>' +
      // El nombre de transición envuelve las dos alturas: es esta caja la que
      // se transforma en la tarjeta del panel (y al revés) al navegar.
      '<div class="srv-cab-ficha" style="view-transition-name:srv-' + id + '">' +
      '<div class="srv-cab-linea1">' + puntoSrv(srv, estado) +
      '<h1>' + esc(srv.nombre) + '</h1>' +
      '<span class="mono srv-cab-host">' + esc(srv.host) + ':' + esc(puertoVisible(srv)) + '</span>' +
      candadoSrv(srv, 'tag tag--ico') + (srv.activo ? '' : '<span class="tag">en pausa</span>') +
      '<div class="srv-acciones" id="srv-acciones">' +
      '<button class="boton boton--primario" data-accion="escanear"' + (srv.corriendo || srv.en_cola ? ' disabled' : '') + '>' +
      ico('radar', 15) + (srv.corriendo ? 'Escaneando…' : srv.en_cola ? 'En cola…' : 'Escanear ahora') + '</button>' +
      '<button class="boton" data-accion="pausa">' + ico(srv.activo ? 'pausa' : 'play', 15) + (srv.activo ? 'Pausar' : 'Reanudar') + '</button>' +
      '<a class="boton" href="#/srv/' + id + '/arbol">' + ico('arbol', 15) + 'Explorar</a>' +
      '<a class="boton" href="#/srv/' + id + '/comparar">' + ico('comparar', 15) + 'Comparar</a>' +
      // Editar y Borrar pierden el texto: se usan una vez en la vida de un
      // servidor y no tienen por qué pesar como «Escanear ahora».
      '<span class="srv-acciones-hueco" aria-hidden="true"></span>' +
      '<a class="boton boton--icono" href="#/srv/' + id + '/editar" title="Editar servidor" aria-label="Editar servidor">' +
      ico('editar', 16) + '</a>' +
      '<button class="boton boton--icono srv-borrar" data-accion="borrar" title="Borrar servidor" aria-label="Borrar servidor">' +
      ico('borrar', 16) + '</button>' +
      '</div></div>' +
      '<div class="tira-datos">' + tira + '</div>' +
      '</div><div id="srv-progreso">' + htmlProgreso(prog) + '</div></div>';
  };

  vista.innerHTML = '<div id="det-cab">' + htmlCabSrv() + '</div>' +
    htmlFiltros(filtros.tipo, filtros.q, { extra: enlaceAvisoHtml() }) +
    '<div class="crono" id="crono">' + esqBloques(4) + '</div>';

  /* ----- acciones de cabecera ----- */

  const enlazarAcciones = () => {
    const zona = document.getElementById('det-cab');
    zona.querySelectorAll('[data-accion]').forEach((b) => {
      b.addEventListener('click', async () => {
        const accion = b.dataset.accion;
        try {
          if (accion === 'escanear') {
            b.disabled = true;
            await api('/servidores/' + id + '/escanear', 'POST', {});
            toast('Escaneo encolado', 'ok');
            await sondear();
          } else if (accion === 'pausa') {
            await api('/servidores/' + id + '/pausa', 'POST', { activo: !srv.activo });
            await sondear();
          } else if (accion === 'borrar') {
            const ok = await confirmar('¿Borrar «' + srv.nombre + '»?',
              'Se perderá todo su histórico: escaneos, cambios y fotos. No hay vuelta atrás.', 'Borrar servidor');
            if (!ok) return;
            await api('/servidores/' + id, 'DELETE');
            toast('Servidor borrado', 'ok');
            await pedirEstado();
            location.hash = '#/';
          }
        } catch (e) {
          if (accion === 'escanear') b.disabled = false;
          toast(e.message);
        }
      });
    });
  };
  enlazarAcciones();

  let firmaCab = '';
  let firmaProgreso = '';
  const repintarCab = () => {
    if (gen !== generacion) return;
    const zona = document.getElementById('det-cab');
    if (!zona) return;
    // El progreso cambia cada cinco segundos: se actualiza solo su texto para
    // no repintar la cabecera entera ni tirar el foco al body.
    const firma = JSON.stringify(srvPorId(id)) + JSON.stringify(app.avisos || null);
    const prog = app.escaneando[String(id)] || null;
    const firmaP = JSON.stringify(prog);
    if (firma === firmaCab) {
      if (firmaP !== firmaProgreso) {
        const caja = document.getElementById('srv-progreso');
        if (caja) caja.innerHTML = htmlProgreso(prog);
        firmaProgreso = firmaP;
      }
      return;
    }
    firmaCab = firma;
    firmaProgreso = firmaP;
    reemplazarConFoco(zona, htmlCabSrv());
    enlazarAcciones();
    actualizarEnlaceAviso();
  };
  firmaCab = JSON.stringify(srvPorId(id)) + JSON.stringify(app.avisos || null);
  firmaProgreso = JSON.stringify(app.escaneando[String(id)] || null);

  /* ----- cronología ----- */

  // Agrupa la lista DESC en items del feed, colapsando rachas sin cambios.
  const construirFeed = () => {
    const items = [];
    let quietos = [];
    const cerrar = () => {
      if (quietos.length) { items.push({ clase: 'quieto', grupo: quietos }); quietos = []; }
    };
    for (const e of escaneos) {
      const sinCambios = e.estado === 'ok' && !(e.nuevos || 0) && !(e.borrados || 0) && !(e.modificados || 0);
      if (sinCambios) { quietos.push(e); continue; }
      cerrar();
      items.push({ clase: e.estado, esc: e });
    }
    cerrar();
    return items;
  };

  // bytes_total del escaneo anterior con datos, para el delta de la cabecera.
  const bytesPrevios = () => {
    const mapa = {};
    for (let i = 0; i < escaneos.length; i++) {
      for (let j = i + 1; j < escaneos.length; j++) {
        if (escaneos[j].bytes_total != null) { mapa[escaneos[i].id] = escaneos[j].bytes_total; break; }
      }
    }
    return mapa;
  };

  /* Cada item lleva data-nodo, y ese es el que colorea el punto del raíl.
     Los valores son EXACTAMENTE los del punto de estado de la tarjeta del
     panel (puntoSrv), porque a la ficha se llega pulsando la tarjeta y son dos
     vistas contiguas: si el verde cambiara de «va bien» a «primera foto» y el
     anillo hueco de «en pausa» a «falló», habría que releer cada punto en vez
     de reconocerlo. El léxico único es:
       relleno verde = ocurrió y salió bien   (escaneo con cambios, primera foto)
       relleno rojo  = falló                  (escaneo con error)
       relleno azul  = en marcha              (escaneando ahora)
       anillo hueco  = no pasó nada           (racha sin cambios; en pausa)
     La clase crono-item--<tipo> se queda porque es la que maqueta cada nodo
     (tamaños, sangrías); el color va por data-nodo. */
  const htmlItem = (item, prevMapa) => {
    if (item.clase === 'quieto') {
      const g = item.grupo;
      const texto = g.length === 1
        ? 'escaneo sin cambios · ' + (g[0].fin ? relativo(g[0].fin) : '—')
        : esc(g.length + ' escaneos sin cambios entre el ' + fechaDia(g[g.length - 1].fin) + ' y el ' + fechaDia(g[0].fin));
      return '<div class="crono-item crono-item--quieto" data-nodo="quieto"><div class="crono-quieto" title="' +
        esc(fechaAbs(g[g.length - 1].fin) + ' → ' + fechaAbs(g[0].fin)) + '">' + texto + '</div></div>';
    }
    const e = item.esc;
    if (item.clase === 'corriendo') {
      return '<div class="crono-item crono-item--corriendo" data-nodo="escaneando"><div class="bloque-escaneo"><div class="crono-plano">' +
        '<div class="titu">escaneando ahora <span class="girito"></span></div>' +
        '<div class="sub">empezó ' + relativo(e.inicio) + (e.motivo && e.motivo !== 'programado' ? ' · ' + esc(e.motivo) : '') + '</div>' +
        '</div></div></div>';
    }
    if (item.clase === 'error') {
      return '<div class="crono-item crono-item--error" data-nodo="error"><div class="bloque-escaneo crono-plano--error"><div class="crono-plano">' +
        '<div class="titu">' + ico('alerta', 15) + 'escaneo fallido <span class="sec" style="font-weight:400">· ' + cuando(e.fin || e.inicio) + '</span></div>' +
        '<div class="error-msg">' + esc(e.error || 'error desconocido') + '</div>' +
        '</div></div></div>';
    }
    if (item.clase === 'primero') {
      return '<div class="crono-item crono-item--primero" data-nodo="ok"><div class="bloque-escaneo"><div class="crono-plano">' +
        '<div class="titu">primera foto: ' + num(e.num_archivos) + ' archivos indexados</div>' +
        // Mono para el dato de máquina y sans para la prosa, como en el bloque
        // de escaneo de al lado: son la misma clase de línea y comparten
        // Geist y Geist Mono.
        '<div class="sub"><span class="mono">' + esc(fechaAbs(e.fin)) + '</span> · <span class="mono">' +
        esc(tam(e.bytes_total)) + '</span> en <span class="mono">' + num(e.num_dirs) + '</span> carpetas · ' +
        '<span class="mono">' + esc(duracion(e.inicio, e.fin)) + '</span></div>' +
        '</div></div></div>';
    }
    // escaneo ok con cambios: bloque expandible, cabecera en tres zonas
    // (cuándo · qué hay ahora · cuánto se movió).
    const abierto = abiertos.has(e.id);
    const prev = prevMapa[e.id];
    const delta = prev != null && e.bytes_total != null ? deltaTam(prev, e.bytes_total) : '';
    const motivo = e.motivo && e.motivo !== 'programado' ? '<span class="tag">' + esc(e.motivo) + '</span>' : '';
    const dur = duracion(e.inicio, e.fin);
    return '<div class="crono-item crono-item--cambios" data-nodo="ok">' +
      '<div class="bloque-escaneo" data-id="' + e.id + '" data-abierto="' + (abierto ? 1 : 0) + '">' +
      '<button class="bloque-cab" aria-expanded="' + abierto + '">' +
      '<span class="flechita" aria-hidden="true">' + ico('chevron', 14) + '</span>' +
      '<span class="bloque-cab-centro">' +
      relativo(e.fin, 'bloque-cab-fecha') +
      '<span class="bloque-cab-sub"><span class="mono bloque-cab-abs">' + esc(fechaAbs(e.fin)) + '</span>' +
      (dur ? '<span class="mono bloque-cab-dur">' + esc(dur) + '</span>' : '') + '</span>' +
      '</span>' +
      // El delta va entre paréntesis y pegado a su cifra: suelto detrás del
      // tamaño («200,8 GB −110 GB») se leía como una resta o como un rango.
      '<span class="mono sec bloque-cab-medio">' + num(e.num_archivos) + ' archivos · ' + esc(tam(e.bytes_total)) +
      (delta ? ' <span class="bloque-cab-delta">(' + delta + ')</span>' : '') + '</span>' +
      '<span class="bloque-cab-der">' + motivo + cnts(e.nuevos, e.borrados, e.modificados) + '</span>' +
      '</button></div></div>';
  };

  const pintarCrono = () => {
    if (gen !== generacion) return;
    const crono = document.getElementById('crono');
    if (!crono) return;
    if (!escaneos.length) {
      crono.innerHTML = '<div class="crono-vacio">' +
        '<div class="titu">Todavía sin escaneos</div>' +
        '<div class="sub">Pulsa «Escanear ahora» para sacar la primera foto del servidor.</div></div>';
      return;
    }
    const prevMapa = bytesPrevios();
    let s = '';
    for (const item of construirFeed()) s += htmlItem(item, prevMapa);
    if (hayMas) s += '<div style="padding:.4rem 0 0"><button class="boton" id="cargar-mas">Cargar más</button></div>';
    crono.innerHTML = s;
    // reabrir los que estaban desplegados
    crono.querySelectorAll('.bloque-escaneo[data-abierto="1"]').forEach((el) => cargarCambios(el));
  };

  const cargarCambios = async (bloque, mas) => {
    const escId = parseInt(bloque.dataset.id, 10);
    let est = estadoCambios.get(bloque);
    if (!est) {
      est = { filas: [], total: 0, sec: 0, cargando: false };
      estadoCambios.set(bloque, est);
    }
    if (mas && est.cargando) return;
    const sec = ++est.sec;
    est.cargando = true;
    let cuerpo = bloque.querySelector('.bloque-cuerpo');
    if (!cuerpo) {
      cuerpo = document.createElement('div');
      cuerpo.className = 'bloque-cuerpo';
      bloque.appendChild(cuerpo);
    }
    if (mas) {
      const boton = cuerpo.querySelector('[data-mas-cambios]');
      if (boton) boton.disabled = true;
    } else {
      est.filas = [];
      est.total = 0;
      cuerpo.innerHTML = esqLineas(3);
    }
    const desde = mas ? est.filas.length : 0;
    try {
      const r = await api('/escaneos/' + escId + '/cambios' +
        qs({ tipo: filtros.tipo, q: filtros.q, limite: PASO_LISTA, desde: desde }));
      if (gen !== generacion || est.sec !== sec) return;
      const nuevas = (r && r.filas) || [];
      est.filas = mas ? est.filas.concat(nuevas) : nuevas;
      est.total = (r && r.total) || 0;
      est.cargando = false;
      cuerpo.innerHTML = htmlListaCambios(est.filas, est.total, est.filas.length);
    } catch (e) {
      if (gen !== generacion || est.sec !== sec) return;
      est.cargando = false;
      if (mas) {
        const boton = cuerpo.querySelector('[data-mas-cambios]');
        if (boton) boton.disabled = false;
      } else {
        cuerpo.innerHTML = cajaError('No se pudieron cargar los cambios: ' + e.message);
      }
      toast(e.message);
    }
  };

  // Delegación: desplegar/plegar bloques y cargar más.
  document.getElementById('crono').addEventListener('click', (ev) => {
    const masCambios = ev.target.closest ? ev.target.closest('[data-mas-cambios]') : null;
    if (masCambios) {
      const bloque = masCambios.closest('.bloque-escaneo');
      if (bloque) cargarCambios(bloque, true);
      return;
    }
    const mas = ev.target.closest('#cargar-mas');
    if (mas) { cargarPagina(true); return; }
    const cab = ev.target.closest('.bloque-cab');
    if (!cab) return;
    const bloque = cab.closest('.bloque-escaneo');
    const escId = parseInt(bloque.dataset.id, 10);
    const abierto = bloque.dataset.abierto === '1';
    if (abierto) {
      abiertos.delete(escId);
      bloque.dataset.abierto = '0';
      cab.setAttribute('aria-expanded', 'false');
      const cuerpo = bloque.querySelector('.bloque-cuerpo');
      if (cuerpo) cuerpo.remove();
    } else {
      abiertos.add(escId);
      bloque.dataset.abierto = '1';
      cab.setAttribute('aria-expanded', 'true');
      cargarCambios(bloque);
    }
  });

  enlazarFiltros(vista, filtros, () => {
    actualizarEnlaceAviso();
    // los filtros afectan a lo desplegado: refrescar cada bloque abierto
    document.querySelectorAll('#crono .bloque-escaneo[data-abierto="1"]').forEach((el) => cargarCambios(el));
  });

  let cargandoMas = false;
  // Cada recarga invalida las páginas pedidas antes: una respuesta vieja no
  // puede quedar encima de la lista nueva.
  let secPagina = 0;
  const cargarPagina = async (mas) => {
    const sec = secPagina;
    if (mas && cargandoMas) return;
    if (mas) cargandoMas = true;
    const boton = mas ? document.getElementById('cargar-mas') : null;
    if (boton) boton.disabled = true;
    const antesDe = escaneos.length ? escaneos[escaneos.length - 1].id : null;
    try {
      const filas = await api('/servidores/' + id + '/escaneos' + qs({ limite: LIMITE, antes_de: antesDe }));
      if (gen !== generacion || sec !== secPagina) return;
      const lista = filas || [];
      const vistos = new Set(escaneos.map((e) => e.id));
      const nuevas = [];
      for (const e of lista) {
        if (vistos.has(e.id)) continue;
        vistos.add(e.id);
        nuevas.push(e);
      }
      escaneos = escaneos.concat(nuevas);
      hayMas = lista.length >= LIMITE;
      pintarCrono();
    } catch (e) {
      if (gen !== generacion || sec !== secPagina) return;
      document.getElementById('crono').innerHTML = cajaError('No se pudo cargar la cronología: ' + e.message);
      toast(e.message);
    } finally {
      if (mas) {
        cargandoMas = false;
        const actual = document.getElementById('cargar-mas');
        if (actual) actual.disabled = false;
      }
    }
  };

  const recargar = async () => {
    secPagina++;
    escaneos = [];
    await cargarPagina();
  };

  const firmaUltimo = () => {
    const actual = srvPorId(id) || srv;
    const u = actual && actual.ultimo;
    return u ? String(u.id) + ':' + String(u.estado) : '';
  };
  let ultimoVisto = firmaUltimo();

  cargarPagina();

  alSondeo = (terminados) => {
    repintarCab();
    const firma = firmaUltimo();
    if (terminados.includes(id) || firma !== ultimoVisto) {
      ultimoVisto = firma;
      recargar();
    }
  };
}

/* ============================================================
   Vista: árbol (#/srv/<id>/arbol?ruta=&foto=)
   ============================================================ */

function vistaArbol(id, ruta, foto) {
  const gen = generacion;
  const vista = document.getElementById('vista');
  const srv = srvPorId(id);
  if (!srv) return vista404('Ese servidor no existe.');
  tituloPestana(srv.nombre + ' · árbol');

  // Enlace dentro del árbol conservando la foto que se está mirando: bajar a una
  // carpeta no puede devolverte a la foto más reciente sin avisar.
  const enlace = (rutaDest, fotoDest) =>
    '#/srv/' + id + '/arbol' + qs({ ruta: rutaDest, foto: fotoDest === undefined ? foto : fotoDest });

  const migas = () => {
    let s = '<nav class="migas" aria-label="ruta">';
    // La raíz del servidor lleva su propia clase: no es un tramo más de la
    // ruta, es de dónde cuelga todo lo demás, y el CSS necesita poder decirlo.
    s += ruta
      ? '<a class="miga-raiz" href="' + enlace('') + '">' + esc(srv.ruta || '/') + '</a>'
      : '<span class="actual miga-raiz">' + esc(srv.ruta || '/') + '</span>';
    const partes = ruta ? ruta.split('/') : [];
    let acumulada = '';
    partes.forEach((parte, i) => {
      acumulada = acumulada ? acumulada + '/' + parte : parte;
      s += '<span class="sep">/</span>';
      s += i === partes.length - 1
        ? '<span class="actual">' + esc(parte) + '</span>'
        : '<a href="' + enlace(acumulada) + '">' + esc(parte) + '</a>';
    });
    return s + '</nav>';
  };

  vista.innerHTML =
    '<div class="vista-cab">' +
    '<a class="miga" href="#/srv/' + id + '">' + ico('flechaIzq', 14) + esc(srv.nombre) + '</a>' +
    '<span class="hueco"></span>' +
    '<div class="fotos" id="fotos"><span class="esq esq-selector" aria-hidden="true"></span></div>' +
    '</div>' +
    migas() +
    // La barra de filtros se escribe cuando llega la carpeta, no antes: el
    // recuento va dentro y un «0 elementos» mientras carga es peor que nada.
    '<div id="arbol-filtros"></div>' +
    '<div class="arbol-marco" id="arbol-marco"><div id="arbol-tabla">' + esqBloques(3) + '</div></div>';

  /* La carpeta entera se queda aquí: el filtro no vuelve a pedir nada al
     servidor, se limita a repintar la tabla con lo que deja pasar. */
  let entradas = [];
  let todasIgual = '';        // marca única de la carpeta (o '')
  let rotuloTodo = '';        // el rótulo que la cuenta, ya montado
  let sinMarcas = true;       // ninguna fila lleva insignia
  let proporcion = () => 0;   // barra de tamaño; se rehace con cada carpeta
  let indiceAbierto = null;   // fila con el panel de historia abierto
  let mostradasArbol = PASO_LISTA;
  const filtros = { tipo: '', q: '' };

  /* Pinta la tabla con lo que el filtro deja pasar. El data-i de cada fila es
     el índice en la carpeta ENTERA, no en la lista filtrada: así abrir una
     entrada, resaltar la fila y el panel de historia siguen apuntando al mismo
     archivo con filtro y sin él. */
  const pintarTabla = () => {
    const caja = document.getElementById('arbol-tabla');
    if (!caja) return;
    const q = filtros.q.toLowerCase();
    const visibles = [];
    entradas.forEach((e, i) => {
      if (!q || e.nombre.toLowerCase().indexOf(q) !== -1) visibles.push({ e: e, i: i });
    });

    let filas = '';
    if (!visibles.length) {
      filas = '<tr><td colspan="4" class="sec arbol-vacia" style="text-align:center;padding:1.2rem">' +
        (entradas.length ? 'ningún nombre de esta carpeta coincide' : 'carpeta vacía') + '</td></tr>';
    }
    // Con una foto fijada las marcas son las de ESA foto; sin fijar, las de los
    // últimos escaneos. El title lo dice para no confundir al que mira.
    const rotulo = foto ? 'cambió en esta foto: ' : 'cambio reciente: ';
    const mostradas = visibles.slice(0, mostradasArbol);
    for (const v of mostradas) {
      const e = v.e;
      const insignia = e.cambio && !todasIgual
        ? '<span class="insig insig--' + esc(e.cambio) + '" title="' + rotulo +
          (NOMBRE_CAMBIO[e.cambio] || 'cambio') + '">' + esc(e.cambio) + '</span>'
        : '';
      const p = e.tipo === 'd' ? 0 : proporcion(e.tam);
      filas += '<tr class="fila-entrada" data-i="' + v.i + '" data-tipo="' + esc(e.tipo) +
        '" tabindex="0" role="button">' +
        '<td><span class="celda-nombre">' + icoEntrada(e.tipo, 15, e.nombre) +
        '<span' + (e.tipo === 'd' ? '' : ' class="mono"') + '>' +
        esc(e.nombre) + (e.tipo === 'd' ? '/' : '') + '</span></span></td>' +
        '<td class="num' + (p ? ' num--tam" style="--p:' + p + '"' : '"') + '>' +
        '<span class="tam-val">' + (e.tipo === 'd' ? '—' : esc(tam(e.tam))) + '</span></td>' +
        '<td class="num">' + esc(e.fecha || '—') + '</td>' +
        // el relleno lateral va en línea porque la columna mide 2,75 rem y el
        // de las celdas normales (1 rem por lado) no deja sitio a la insignia
        '<td class="celda-insig" style="padding-inline:0;text-align:center">' + insignia + '</td></tr>';
    }
    const pie = visibles.length > mostradas.length
      ? '<div class="fila-mas"><button type="button" class="boton boton--mini" data-mas-arbol>' +
        esc(textoMas(visibles.length - mostradas.length)) + '</button></div>'
      : '';
    caja.innerHTML = rotuloTodo +
      '<div class="tabla-envoltura"><table class="tabla tabla--arbol' +
      (sinMarcas ? ' tabla--arbol-sin-marcas' : '') + '">' +
      '<thead><tr><th scope="col">Nombre</th>' +
      '<th scope="col" class="num" style="text-align:right">Tamaño</th>' +
      '<th scope="col" class="num" style="text-align:right">Fecha</th>' +
      // sin texto visible (la columna mide 2,75 rem) pero con nombre para quien
      // navegue la tabla a ciegas
      '<th scope="col" aria-label="Cambio"></th></tr></thead>' +
      '<tbody>' + filas + '</tbody></table></div>' + pie;

    const botonMas = caja.querySelector('[data-mas-arbol]');
    if (botonMas) botonMas.addEventListener('click', () => {
      mostradasArbol += PASO_LISTA;
      pintarTabla();
    });

    const abrirEntrada = (i) => {
      const e = entradas[i];
      if (!e) return;
      if (e.tipo === 'd') {
        location.hash = enlace(ruta ? ruta + '/' + e.nombre : e.nombre);
      } else {
        abrirHistoria(e, i);
      }
    };
    caja.querySelectorAll('.fila-entrada').forEach((tr) => {
      tr.addEventListener('click', () => abrirEntrada(parseInt(tr.dataset.i, 10)));
      tr.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); abrirEntrada(parseInt(tr.dataset.i, 10)); }
      });
    });
    // Si el panel de historia sigue abierto, su fila recupera el resalte: el
    // filtro no puede hacer que el panel deje de apuntar a nada.
    if (indiceAbierto != null) {
      const fila = caja.querySelector('.fila-entrada[data-i="' + indiceAbierto + '"]');
      if (fila) fila.setAttribute('aria-selected', 'true');
    }

    const cuenta = document.getElementById('arbol-cuenta');
    if (cuenta) {
      const total = entradas.length;
      const palabra = total === 1 ? 'elemento' : 'elementos';
      cuenta.innerHTML = visibles.length === total
        ? '<b>' + num(total) + '</b> ' + palabra
        : '<b>' + num(visibles.length) + '</b> de <b>' + num(total) + '</b> ' + palabra;
    }
  };

  /* ----- selector de fotos ----- */

  // Pinta el desplegable y las dos flechas. La lista viene de la más reciente a
  // la más vieja, así que la foto «anterior» está una posición más abajo.
  const pintarFotos = (r) => {
    const caja = document.getElementById('fotos');
    if (!caja) return;
    const fotos = (r && r.fotos) || [];
    const usado = r && r.escaneo ? r.escaneo.id : null;
    if (!fotos.length) {
      caja.innerHTML = r && r.escaneo
        ? '<span class="sec" style="font-size:var(--txt-xs)" title="' + esc(fechaAbs(r.escaneo.fin)) + '">foto del ' +
          esc(fechaDia(r.escaneo.fin)) + ' · ' + num(r.escaneo.num_archivos) + ' archivos en total</span>'
        : '';
      return;
    }
    // El escaneo que se está viendo puede no estar en la lista: cuando no hubo
    // cambios reutiliza la foto del anterior, y la lista solo trae el escaneo
    // que la creó. En ese caso vale el primero con id menor o igual.
    let i = fotos.findIndex((f) => f.id === usado);
    if (i < 0) i = fotos.findIndex((f) => f.id <= usado);
    if (i < 0) i = 0;
    /* Los contadores salen del texto del <select> y se pintan al lado como las
       pastillas de siempre. Dentro de la píldora iban en gris plano, con el
       mismo peso que «468 archivos», así que −694 borrados —el dato más
       alarmante que enseña esta pantalla— era indistinguible del recuento; y
       la cadena crecía sin techo hasta chocar con el tope del desplegable.
       Fuera recuperan su color (verde alta, rojo baja, ámbar cambio) y la
       píldora se queda con lo que la identifica: cuándo y cuánto hay. */
    const actual = fotos[i];
    const movido = (actual.nuevos || 0) + (actual.borrados || 0) + (actual.modificados || 0);
    const chips = actual.estado === 'primero'
      ? '<span class="cnt cnt--vacio" title="no había nada anterior con lo que comparar">primera foto</span>'
      : movido
        ? cnts(actual.nuevos, actual.borrados, actual.modificados)
        : '<span class="cnt cnt--vacio">sin cambios</span>';
    // Las dos flechas y el desplegable van dentro de un mando que NO se parte:
    // los tres segmentos se solapan con un margen negativo para compartir
    // borde, así que al envolver en móvil ese margen sacaba la flecha derecha
    // fuera de la columna de contenido y la pieza se rompía en tres líneas.
    caja.innerHTML =
      '<span class="fotos-mando">' +
      '<button class="boton boton--icono" data-paso="1" aria-label="foto anterior" title="Foto anterior"' +
      (i >= fotos.length - 1 ? ' disabled' : '') + '>' + ico('chevronIzq', 16) + '</button>' +
      '<select id="sel-foto" aria-label="foto que se está viendo">' +
      fotos.map((f, k) => '<option value="' + esc(f.id) + '" title="' + esc(fechaAbs(f.fin)) + '"' +
        (k === i ? ' selected' : '') + '>' + esc(textoFoto(f, { actual: k === 0 })) + '</option>').join('') +
      '</select>' +
      '<button class="boton boton--icono" data-paso="-1" aria-label="foto siguiente" title="Foto siguiente"' +
      (i <= 0 ? ' disabled' : '') + '>' + ico('chevron', 16) + '</button>' +
      '</span>' +
      chips +
      (i > 0 ? '<span class="tag tag--ico" title="' + esc('estás viendo la foto del ' + fechaAbs(fotos[i].fin) + ', no la última') +
        '">' + ico('reloj', 12) + 'foto antigua</span>' : '');
    // Volver a la más reciente quita el parámetro: así el árbol vuelve a seguir
    // al vigilante en vez de quedarse clavado en una foto.
    const ir = (k) => {
      if (k < 0 || k >= fotos.length || k === i) return;
      location.hash = enlace(ruta, k === 0 ? '' : fotos[k].id);
    };
    caja.querySelectorAll('[data-paso]').forEach((b) => {
      b.addEventListener('click', () => ir(i + parseInt(b.dataset.paso, 10)));
    });
    caja.querySelector('#sel-foto').addEventListener('change', (ev) => ir(ev.target.selectedIndex));
  };

  const cargar = async () => {
    let r;
    try {
      r = await api('/servidores/' + id + '/arbol' + qs({ ruta: ruta, foto: foto }));
    } catch (e) {
      if (gen !== generacion) return;
      const cajaFotos = document.getElementById('fotos');
      if (cajaFotos) cajaFotos.innerHTML = '';
      const caja = document.getElementById('arbol-tabla');
      if (!caja) return;
      // 404 pidiendo una foto concreta = esa foto ya no está (la retención poda
      // las viejas). Sin foto = todavía no hay ninguna: no es un fallo, es el
      // estado inicial del servidor.
      if (e.codigo === 404) {
        caja.innerHTML = foto
          ? '<div class="vacio vacio--encaja">' + ico('capas', 36) +
            '<h2>Esa foto ya no está</h2>' +
            '<p>Puede que la haya podado la retención de fotos, o que el enlace sea de otro servidor.</p>' +
            '<a class="boton" href="' + enlace(ruta, '') + '">Ver la foto más reciente</a></div>'
          : '<div class="vacio vacio--encaja">' + ico('carpeta', 36) +
            '<h2>Aún no hay ninguna foto</h2>' +
            '<p>Escanea el servidor al menos una vez para poder explorar su árbol.</p>' +
            '<a class="boton" href="#/srv/' + id + '">Ir al servidor</a></div>';
        return;
      }
      caja.innerHTML = cajaError('No se pudo cargar esta carpeta: ' + e.message);
      toast(e.message);
      return;
    }
    if (gen !== generacion) return;
    entradas = ((r && r.entradas) || []).map(normEntrada);
    mostradasArbol = PASO_LISTA;
    pintarFotos(r);

    /* Insignias solo cuando aportan. En la primera foto TODA fila es «N» y la
       columna se convierte en un muro verde que no distingue nada: si todas
       llevan la misma marca, se quitan y se dice una vez arriba. */
    const conMarca = entradas.filter((e) => e.cambio);
    const archivos = entradas.filter((e) => e.tipo !== 'd');
    // Las carpetas suelen venir sin marca, así que la condición es que no
    // quede ningún ARCHIVO sin marcar y que todas las marcas sean la misma.
    const unaSola = conMarca.length > 1 && conMarca.length >= archivos.length &&
      conMarca.every((e) => e.cambio === conMarca[0].cambio);
    const ROTULO_TODO = { N: 'todo es nuevo', B: 'todo se ha borrado', M: 'todo ha cambiado' };
    todasIgual = unaSola && ROTULO_TODO[conMarca[0].cambio] ? conMarca[0].cambio : '';
    rotuloTodo = todasIgual
      ? '<p class="arbol-rotulo arbol-rotulo--' + esc(todasIgual) + '">' +
        '<span class="insig insig--' + esc(todasIgual) + '">' + esc(todasIgual) + '</span>' +
        esc(ROTULO_TODO[todasIgual] + (foto ? ' en esta foto' : ' en los últimos escaneos')) + '</p>'
      : '';
    // Cuando ninguna fila va a llevar marca, la columna de la insignia sobra:
    // se anuncia con una clase para que la hoja pueda cerrarla y los márgenes
    // laterales de la tabla vuelvan a cuadrar.
    sinMarcas = todasIgual || !conMarca.length;

    /* Barra proporcional detrás del tamaño, en escala logarítmica entre el
       archivo más pequeño y el más grande de ESTA carpeta: en un espejo
       conviven firmas de 189 B con tarballs de 1 MB, y en lineal todo lo
       pequeño sería una raya invisible mientras que anclando el logaritmo en
       cero todo saldría medio lleno. La proporción (0…1) viaja en --p y la
       pinta el CSS; sin hoja no se ve nada raro, solo la cifra.
       La escala se calcula con la carpeta ENTERA, no con lo que deja pasar el
       filtro: si cambiara al teclear, las barras dejarían de ser comparables
       con lo que se acaba de ver. */
    let tamMax = 0, tamMin = Infinity;
    for (const e of entradas) {
      if (e.tipo === 'd' || !(e.tam > 0)) continue;
      if (e.tam > tamMax) tamMax = e.tam;
      if (e.tam < tamMin) tamMin = e.tam;
    }
    const suelo = Math.log(1 + tamMin), techoLog = Math.log(1 + tamMax);
    proporcion = (v) => {
      if (!tamMax || !(v > 0)) return 0;
      const p = techoLog > suelo ? (Math.log(1 + v) - suelo) / (techoLog - suelo) : 1;
      return Math.max(0.04, Math.min(1, p)).toFixed(3);
    };

    /* Filtro y recuento. Es la vista con las listas más largas del producto
       —cientos de nombres, sin paginar— y era la única de las tres de listado
       sin buscador y sin decir cuántos elementos hay. Sin segmentado por tipo
       de cambio: una carpeta suele traer una sola marca o ninguna, así que
       serían tres pestañas muertas al lado del campo que sí sirve. */
    const zonaFiltros = document.getElementById('arbol-filtros');
    if (zonaFiltros) {
      zonaFiltros.innerHTML = htmlFiltros('', filtros.q, {
        segmentos: false,
        busca: 'filtrar en esta carpeta…',
        extra: '<span class="filtros-cuenta" id="arbol-cuenta" aria-live="polite"></span>'
      });
      enlazarFiltros(zonaFiltros, filtros, () => { mostradasArbol = PASO_LISTA; pintarTabla(); });
    }
    pintarTabla();
  };

  /* ----- panel lateral con la historia de una ruta ----- */

  const cerrarHistoria = (devolverFoco) => {
    const marco = document.getElementById('arbol-marco');
    const panel = document.getElementById('panel-historia');
    const indice = indiceAbierto;
    if (panel) panel.remove();
    if (marco) marco.classList.remove('arbol-marco--con-panel');
    indiceAbierto = null;
    document.querySelectorAll('.fila-entrada[aria-selected]').forEach((el) => el.removeAttribute('aria-selected'));
    if (devolverFoco !== false && indice != null) {
      const fila = document.querySelector('.fila-entrada[data-i="' + indice + '"]');
      if (fila) fila.focus();
    }
  };

  const abrirHistoria = async (entrada, indice) => {
    const marco = document.getElementById('arbol-marco');
    cerrarHistoria(false);
    indiceAbierto = indice;
    const fila = document.querySelector('.fila-entrada[data-i="' + indice + '"]');
    if (fila) fila.setAttribute('aria-selected', 'true');
    marco.classList.add('arbol-marco--con-panel');
    const panel = document.createElement('aside');
    panel.id = 'panel-historia';
    panel.className = 'panel-historia';
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-label', 'historia de ' + entrada.nombre);
    panel.innerHTML =
      '<div class="panel-historia-cab">' +
      '<span class="ruta">' + esc(entrada.ruta) + '</span>' +
      '<button class="boton boton--icono" data-cerrar aria-label="cerrar">' + ico('x', 15) + '</button></div>' +
      '<div class="panel-historia-cuerpo">' + esqLineas(4) + '</div>';
    marco.appendChild(panel);
    const botonCerrar = panel.querySelector('[data-cerrar]');
    botonCerrar.addEventListener('click', () => cerrarHistoria());
    botonCerrar.focus();

    let hist;
    try {
      hist = await api('/servidores/' + id + '/historia' + qs({ ruta: entrada.ruta }));
    } catch (e) {
      if (gen !== generacion) return;
      panel.querySelector('.panel-historia-cuerpo').innerHTML = cajaError('No se pudo cargar la historia: ' + e.message);
      return;
    }
    if (gen !== generacion) return;
    const cuerpo = panel.querySelector('.panel-historia-cuerpo');
    const filas = Array.isArray(hist) ? hist : (hist && hist.filas) || [];

    /* Todas las filas del panel se escriben con la MISMA plantilla y en la
       misma rejilla: columna de la insignia, columna de lo que pasó y columna
       del tamaño. La fila «estado actual» no lleva marca, pero su hueco sigue
       ahí (lo reserva la rejilla de la hoja), así que ya no arranca 28 px a la
       izquierda de sus hermanas.
       Dos líneas por entrada en vez de dos columnas peleando por 337 px:
       arriba qué pasó y hace cuánto, abajo la fecha exacta a todo lo ancho. Y
       el tamaño SIEMPRE en la misma columna, en todas las filas, para que baje
       leyéndose como lo que es: la serie de tamaños de un archivo. Antes el
       mismo 310,7 MB salía en dos columnas distintas y parecían dos cifras. */
    const filaHist = (marca, que, rel, abs, tamano, titulo) =>
      '<div class="hist-fila"' + (titulo ? ' title="' + esc(titulo) + '"' : '') + '>' + marca +
      '<div class="cuando"><div>' + que + (rel ? ' · ' + rel : '') + '</div>' +
      '<div class="abs">' + abs + '</div></div>' +
      '<div class="que">' + tamano + '</div></div>';

    /* La primera fila no es «ahora»: es el estado del archivo en la foto que se
       está mirando, y la fecha que lleva es su fecha de modificación, no un
       momento del histórico. Decir «ahora» al lado de una fecha de hace siete
       meses rompe el eje temporal justo donde el usuario viene a resolver una
       duda. Y la fecha pasa por fechaAbs() como las de abajo: hasta ahora
       convivían la cadena cruda del FTP y la fecha larga localizada para la
       misma clase de dato, en un panel de cuatro líneas. */
    const epochMtime = epochDeFecha(entrada.fecha);
    let s = filaHist(
      '',
      foto ? 'en esta foto' : 'estado actual',
      epochMtime ? relativo(epochMtime) : '',
      esc(entrada.fecha ? fechaCruda(entrada.fecha) : '—'),
      esc(tam(entrada.tam)),
      'tamaño y fecha de modificación del archivo en la foto que se está viendo');

    if (!filas.length) {
      s += '<div class="hist-fila"><div class="cuando sec">Sin cambios registrados: está igual que en la primera foto.</div></div>';
    }
    for (const f of filas) {
      const epoch = f.fecha || f.fin || f.inicio || null;
      // Siempre el tamaño DESPUÉS del evento: así la columna de la derecha es
      // una sola magnitud comparable de arriba abajo. Lo que cambió va como
      // delta entre paréntesis, no como una resta pegada a la cifra.
      let que, tamano, titulo = '';
      if (f.tipo === 'N') {
        que = 'apareció';
        tamano = esc(tam(f.tam_despues));
      } else if (f.tipo === 'B') {
        que = 'borrado';
        tamano = '—';
        if (f.tam_antes != null) titulo = 'ocupaba ' + tam(f.tam_antes) + ' antes de desaparecer';
      } else {
        que = 'modificado';
        const d = deltaTam(f.tam_antes, f.tam_despues);
        tamano = esc(tam(f.tam_despues)) + (d ? ' <span class="hist-delta">(' + d + ')</span>' : '');
        titulo = 'antes ' + tam(f.tam_antes) + ', después ' + tam(f.tam_despues);
      }
      s += filaHist(
        '<span class="insig insig--' + esc(f.tipo) + '" title="' + (NOMBRE_CAMBIO[f.tipo] || 'cambio') + '">' +
          esc(f.tipo) + '</span>',
        que,
        epoch ? relativo(epoch) : '—',
        esc(epoch ? fechaAbs(epoch) : '—'),
        tamano,
        titulo);
    }
    cuerpo.innerHTML = s;
  };

  // Escape cierra el panel lateral. El listener se quita al cambiar de vista
  // (alSalirVista), no cuando el usuario pulsa una tecla suelta.
  const tecla = (e) => { if (e.key === 'Escape') cerrarHistoria(); };
  document.addEventListener('keydown', tecla);
  alSalirVista = () => document.removeEventListener('keydown', tecla);

  cargar();
}

/* ============================================================
   Vista: comparar (#/srv/<id>/comparar)
   ============================================================ */

function vistaComparar(id, consulta) {
  const gen = generacion;
  const vista = document.getElementById('vista');
  const srv = srvPorId(id);
  if (!srv) return vista404('Ese servidor no existe.');
  tituloPestana(srv.nombre + ' · comparar');

  vista.innerHTML =
    '<div class="vista-cab vista-cab--miga">' +
    '<a class="miga" href="#/srv/' + id + '">' + ico('flechaIzq', 14) + esc(srv.nombre) + '</a>' +
    '</div>' +
    '<div class="vista-cab"><h1>Comparar dos fotos</h1></div>' +
    '<div id="comparar-zona">' + esqBloques(2) + '</div>';

  const sinComparacion = () => {
    const destino = document.getElementById('comparar-zona');
    if (!destino) return;
    destino.innerHTML =
      '<div class="vacio vacio--encaja">' + ico('comparar', 36) +
      '<h2>Aún no hay qué comparar</h2><p>Para comparar hacen falta al menos dos fotos distintas.</p>' +
      '<a class="boton" href="#/srv/' + id + '">Ir al servidor</a></div>';
  };

  const cargarLista = async () => {
    let r;
    try {
      // El árbol ya devuelve las fotos deduplicadas por snapshot (fotos()):
      // varios escaneos sin cambios comparten foto y no deben repetirse aquí.
      r = await api('/servidores/' + id + '/arbol');
    } catch (e) {
      if (gen !== generacion) return;
      if (e.codigo === 404) { sinComparacion(); return; }
      document.getElementById('comparar-zona').innerHTML = cajaError('No se pudo cargar la lista de fotos: ' + e.message);
      toast(e.message);
      return;
    }
    if (gen !== generacion) return;
    const fotos = (r && r.fotos) || [];
    if (fotos.length < 2) { sinComparacion(); return; }
    // La misma gramática que el selector del árbol, letra por letra: es el
    // mismo objeto en dos pantallas hermanas y tiene que reconocerse. Aquí los
    // contadores van dentro del texto porque un <option> nativo no admite
    // marcado, así que no hay sitio para las pastillas.
    const opcion = (e) => '<option value="' + esc(e.id) + '" title="' + esc(fechaAbs(e.fin)) + '">' +
      esc(textoFoto(e, { cambios: true })) + '</option>';
    const qa = parseInt(consulta.get('a') || '0', 10);
    const qb = parseInt(consulta.get('b') || '0', 10);
    document.getElementById('comparar-zona').innerHTML =
      // Una sola pieza «A → B»: la flecha del medio dice en qué dirección se
      // lee la diferencia, que es lo que no contaban dos selectores sueltos.
      '<div class="comparar-selectores">' +
      '<label><span class="sec">antes</span><select id="cmp-a" aria-label="foto más antigua">' +
      fotos.map(opcion).join('') + '</select></label>' +
      ico('flechaDer', 18) +
      '<label><span class="sec">después</span><select id="cmp-b" aria-label="foto más reciente">' +
      fotos.map(opcion).join('') + '</select></label>' +
      '</div>' +
      htmlFiltros('', '') +
      '<div id="cmp-resultado"></div>';
    const selA = document.getElementById('cmp-a');
    const selB = document.getElementById('cmp-b');
    // por defecto: penúltima foto → última (la lista viene de nueva a vieja)
    selA.value = String(qa && fotos.some((f) => f.id === qa) ? qa : fotos[1].id);
    selB.value = String(qb && fotos.some((f) => f.id === qb) ? qb : fotos[0].id);

    const filtros = { tipo: '', q: '' };
    let cambios = [];
    let mostradas = PASO_LISTA;
    let secComparar = 0;

    const pintarResultado = () => {
      const zona = document.getElementById('cmp-resultado');
      if (!zona) return;
      let visibles = cambios;
      if (filtros.tipo) visibles = visibles.filter((c) => c.tipo === filtros.tipo);
      if (filtros.q) {
        const q = filtros.q.toLowerCase();
        visibles = visibles.filter((c) => (c.ruta || '').toLowerCase().includes(q));
      }
      let n = 0, b = 0, m = 0;
      for (const c of cambios) {
        if (c.tipo === 'N') n++; else if (c.tipo === 'B') b++; else m++;
      }
      // El buscador y el segmentado sobran cuando no hay ni una fila que
      // filtrar: dejarlos encima del vacío es lo que hace que la vista parezca
      // a medio cargar. Vuelven en cuanto las dos fotos se diferencian en algo.
      const barra = document.querySelector('#comparar-zona .filtros');
      if (barra) barra.style.display = cambios.length ? '' : 'none';

      // Sin diferencias no se dice dos veces lo mismo (una tira de ceros y, un
      // renglón más abajo, un párrafo repitiéndolo): el vacío es un estado de
      // primera, con su bloque centrado y las dos fotos comparadas, no un
      // descarte que se deja caer al final de una página desierta.
      if (!cambios.length) {
        const fechaDe = (sel) => {
          const f = fotos.filter((x) => String(x.id) === sel.value)[0];
          return f ? fechaFoto(f.fin) : '—';
        };
        zona.innerHTML = '<div class="vacio vacio--encaja">' + ico('comparar', 36) +
          '<h2>Las dos fotos son idénticas</h2>' +
          '<p>Ningún cambio entre <span class="mono">' + esc(fechaDe(selA)) +
          '</span> y <span class="mono">' + esc(fechaDe(selB)) + '</span>.</p></div>';
        return;
      }
      zona.innerHTML =
        '<div class="cmp-resumen">' + cnts(n, b, m) +
        '<span><b>' + num(cambios.length) + '</b> ' +
        (cambios.length === 1 ? 'cambio' : 'cambios') + ' entre las dos fotos</span></div>' +
        htmlListaCambios(visibles, visibles.length, mostradas);
    };

    const comparar = async () => {
      const sec = ++secComparar;
      let a = parseInt(selA.value, 10), b = parseInt(selB.value, 10);
      const zona = document.getElementById('cmp-resultado');
      if (a === b) { zona.innerHTML = '<p class="sec">Elige dos fotos distintas.</p>'; return; }
      if (a > b) { const t = a; a = b; b = t; selA.value = String(a); selB.value = String(b); }
      zona.innerHTML = esqLineas(4);
      try {
        const r = await api('/servidores/' + id + '/comparar' + qs({ a: a, b: b }));
        if (gen !== generacion || sec !== secComparar) return;
        cambios = (r && r.cambios) || [];
        mostradas = PASO_LISTA;
        pintarResultado();
      } catch (e) {
        if (gen !== generacion || sec !== secComparar) return;
        zona.innerHTML = cajaError('No se pudo comparar: ' + e.message);
        toast(e.message);
      }
    };

    document.getElementById('comparar-zona').addEventListener('click', (ev) => {
      const boton = ev.target.closest ? ev.target.closest('[data-mas-cambios]') : null;
      if (!boton) return;
      mostradas += PASO_LISTA;
      pintarResultado();
    });
    selA.addEventListener('change', comparar);
    selB.addEventListener('change', comparar);
    enlazarFiltros(vista, filtros, () => { mostradas = PASO_LISTA; pintarResultado(); });
    comparar();
  };

  cargarLista();
}

/* ============================================================
   Vista: formulario de servidor (#/nuevo y #/srv/<id>/editar)
   ============================================================ */

// Tope del "cada" de la programación: más allá no tiene sentido y el
// planificador tampoco lo acepta (el backend responde 400).
const MAX_CADA = 1000;

function fechaLocalInput(d) {
  const p = (v) => String(v).padStart(2, '0');
  return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) +
    'T' + p(d.getHours()) + ':' + p(d.getMinutes());
}

function formatoDisparo(d) {
  const dia = d.toLocaleDateString('es-ES', { weekday: 'short' }).split('.').join('');
  const mes = d.toLocaleDateString('es-ES', { month: 'short' }).split('.').join('');
  const p = (v) => String(v).padStart(2, '0');
  return dia + ' ' + d.getDate() + ' ' + mes + ' ' + p(d.getHours()) + ':' + p(d.getMinutes());
}

function vistaFormulario(id) {
  const gen = generacion;
  const vista = document.getElementById('vista');
  const editar = id != null;
  const srv = editar ? srvPorId(id) : null;
  if (editar && !srv) return vista404('Ese servidor no existe.');
  tituloPestana(editar ? 'editar ' + srv.nombre : 'nuevo servidor');

  const progBase = { cada: 6, unidad: 'horas', ancla: fechaLocalInput(new Date()), dias_semana: [0, 1, 2, 3, 4, 5, 6] };
  const f = editar ? {
    nombre: srv.nombre, host: srv.host, puerto: srv.puerto, cifrado: srv.cifrado || 'ninguno',
    verificar_tls: !!srv.verificar_tls, anonimo: !!srv.anonimo, usuario: srv.usuario || '',
    ruta: srv.ruta || '/', activo: srv.activo != null ? srv.activo : 1,
    prog: Object.assign({}, progBase, srv.prog || {})
  } : {
    nombre: '', host: '', puerto: null, cifrado: 'ninguno', verificar_tls: false,
    anonimo: true, usuario: '', ruta: '/', activo: 1, prog: progBase
  };
  f.prog.dias_semana = (f.prog.dias_semana || []).slice();
  const ancla = String(f.prog.ancla || progBase.ancla);
  const anclaFecha = ancla.slice(0, 10);
  const anclaHora = ancla.slice(11, 16) || '09:00';

  const CIFRADOS = [
    ['ninguno', 'Sin cifrado', 'FTP plano por el puerto 21; todo viaja en claro.'],
    ['explicito', 'FTPS explícito', 'Se negocia TLS en el puerto 21 (AUTH TLS); lo habitual.'],
    ['implicito', 'FTPS implícito', 'TLS directo desde el primer byte, normalmente puerto 990.'],
    ['auto', 'Automático', 'Prueba TLS explícito y cae a plano si el servidor no lo admite.']
  ];
  const DIAS = ['L', 'M', 'X', 'J', 'V', 'S', 'D'];

  const radioCifrado = (c) =>
    '<label class="radio-tarjeta" data-valor="' + c[0] + '" data-marcada="' + (f.cifrado === c[0] ? 1 : 0) + '">' +
    '<input type="radio" name="cifrado" value="' + c[0] + '"' + (f.cifrado === c[0] ? ' checked' : '') + '>' +
    '<span class="circulo" aria-hidden="true"></span>' +
    '<span><span class="titu">' + c[1] + '</span><span class="expl" style="display:block">' + c[2] + '</span></span>' +
    '</label>';

  const chipDia = (letra, i) =>
    '<button type="button" class="chip-dia" data-dia="' + i + '" aria-pressed="' +
    f.prog.dias_semana.includes(i) + '" aria-label="' +
    ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo'][i] + '">' + letra + '</button>';

  vista.innerHTML =
    '<div class="vista-cab vista-cab--miga">' +
    '<a class="miga" href="' + (editar ? '#/srv/' + id : '#/') + '">' + ico('flechaIzq', 14) + (editar ? esc(srv.nombre) : 'panel') + '</a>' +
    '</div>' +
    '<div class="vista-cab"><h1>' + (editar ? 'Editar servidor' : 'Nuevo servidor') + '</h1></div>' +
    '<form class="form vista-form" id="form-srv" novalidate>' +

    '<div class="form-tarjeta"><h2>Conexión</h2>' +
    '<div class="campo"><label for="f-nombre">Nombre</label>' +
    '<input type="text" id="f-nombre" value="' + esc(f.nombre) + '" placeholder="p. ej. NAS del estudio" autocomplete="off"></div>' +
    '<div class="campo campo-fila campo-fila--3a1">' +
    '<div><label for="f-host">Host</label>' +
    '<input type="text" id="f-host" data-mono value="' + esc(f.host) + '" placeholder="ftp.ejemplo.com" autocomplete="off" spellcheck="false"></div>' +
    '<div><label for="f-puerto">Puerto</label>' +
    '<input type="number" id="f-puerto" data-mono min="1" max="65535" value="' + esc(f.puerto || '') + '" placeholder="' +
    (f.cifrado === 'implicito' ? '990' : '21') + '"></div></div>' +
    '<div class="campo"><label>Cifrado</label>' +
    '<div class="radio-tarjetas" role="radiogroup" aria-label="cifrado">' + CIFRADOS.map(radioCifrado).join('') + '</div></div>' +
    '<div class="campo"><label class="interruptor"><input type="checkbox" id="f-anonimo"' + (f.anonimo ? ' checked' : '') + '>' +
    '<span class="pista" aria-hidden="true"></span><span>Acceso anónimo</span></label></div>' +
    '<div id="f-credenciales"' + (f.anonimo ? ' hidden' : '') + '>' +
    '<div class="campo campo-fila">' +
    '<div><label for="f-usuario">Usuario</label>' +
    '<input type="text" id="f-usuario" data-mono value="' + esc(f.usuario) + '" autocomplete="off" spellcheck="false"></div>' +
    '<div><label for="f-clave">Contraseña</label>' +
    '<input type="password" id="f-clave" data-mono autocomplete="new-password" placeholder="' +
    (editar ? 'en blanco = no cambiarla' : '') + '"></div></div></div>' +
    '<div class="campo"><label for="f-ruta">Ruta vigilada</label>' +
    '<input type="text" id="f-ruta" data-mono value="' + esc(f.ruta) + '" placeholder="/" spellcheck="false">' +
    '<div class="ayuda">Solo se vigila este directorio y todo lo que cuelga de él.</div></div>' +
    '<div class="campo"><label class="casilla"><input type="checkbox" id="f-verificar"' + (f.verificar_tls ? ' checked' : '') + '>' +
    '<span>Verificar el certificado TLS<span class="ayuda" style="display:block">Déjalo sin marcar si el servidor usa un certificado casero (lo normal en FTPS).</span></span></label></div>' +
    '<button type="button" class="boton" id="btn-probar">' + ico('radar', 15) + 'Probar conexión</button>' +
    '<div id="probar-caja"></div>' +
    '</div>' +

    '<div class="form-tarjeta"><h2>Programación</h2>' +
    '<div class="campo"><div class="prog-frase">' +
    '<span>cada</span><input type="number" id="f-cada" min="1" max="' + MAX_CADA + '" value="' +
    esc(f.prog.cada || 6) + '" aria-label="cada cuántas unidades (de 1 a ' + MAX_CADA + ')">' +
    '<select id="f-unidad" aria-label="unidad">' +
    ['minutos', 'horas', 'dias', 'semanas', 'meses'].map((u) =>
      '<option value="' + u + '"' + (f.prog.unidad === u ? ' selected' : '') + '>' + (u === 'dias' ? 'días' : u) + '</option>').join('') +
    '</select>' +
    // Cada rotulo va pegado a su control dentro de un par que no se parte: la
    // frase envuelve cuando no cabe, y sin esto se quedaba un «a las» huerfano
    // al final de una linea con su hora en la siguiente.
    '<span class="prog-par"><span>empezando el</span>' +
    '<input type="date" id="f-fecha" value="' + esc(anclaFecha) + '" aria-label="fecha de ancla"></span>' +
    '<span class="prog-par"><span>a las</span>' +
    '<input type="time" id="f-hora" value="' + esc(anclaHora) + '" aria-label="hora de ancla"></span>' +
    '</div></div>' +
    '<div class="campo"><label>Días de la semana</label>' +
    '<div class="chips-dias">' + DIAS.map(chipDia).join('') + '</div>' +
    '<div class="ayuda">Un disparo que caiga en un día sin marcar se salta, no se mueve.</div></div>' +
    '<div class="prog-previa" id="f-previa" aria-live="polite">' + ico('calendario', 13) + ' calculando próximos disparos…</div>' +
    '</div>' +

    '<div id="form-error" role="alert" hidden></div>' +
    '<div class="form-acciones">' +
    '<button type="submit" class="boton boton--primario" id="btn-guardar">' + (editar ? 'Guardar cambios' : 'Crear servidor') + '</button>' +
    '<a class="boton boton--fantasma" href="' + (editar ? '#/srv/' + id : '#/') + '">Cancelar</a>' +
    '</div></form>';

  const $id = (s) => document.getElementById(s);

  /* ----- lecturas del formulario ----- */

  const leerProg = () => {
    const dias = [];
    document.querySelectorAll('.chip-dia[aria-pressed="true"]').forEach((c) => dias.push(parseInt(c.dataset.dia, 10)));
    dias.sort((a, b) => a - b);
    return {
      cada: parseInt($id('f-cada').value, 10) || 0,
      unidad: $id('f-unidad').value,
      ancla: $id('f-fecha').value + 'T' + ($id('f-hora').value || '00:00'),
      dias_semana: dias
    };
  };

  const leerCampos = () => {
    const puertoTxt = $id('f-puerto').value.trim();
    return {
      nombre: $id('f-nombre').value.trim(),
      host: $id('f-host').value.trim(),
      puerto: puertoTxt ? parseInt(puertoTxt, 10) : null,
      cifrado: (document.querySelector('input[name="cifrado"]:checked') || {}).value || 'ninguno',
      verificar_tls: $id('f-verificar').checked ? 1 : 0,
      anonimo: $id('f-anonimo').checked ? 1 : 0,
      usuario: $id('f-anonimo').checked ? '' : $id('f-usuario').value.trim(),
      clave: $id('f-anonimo').checked ? '' : $id('f-clave').value,
      ruta: $id('f-ruta').value.trim() || '/',
      activo: f.activo,
      prog: leerProg()
    };
  };

  /* ----- interacciones ----- */

  document.querySelectorAll('.radio-tarjeta').forEach((tarjeta) => {
    tarjeta.querySelector('input').addEventListener('change', () => {
      document.querySelectorAll('.radio-tarjeta').forEach((t) => {
        t.dataset.marcada = t.querySelector('input').checked ? '1' : '0';
      });
      const cifrado = leerCampos().cifrado;
      $id('f-puerto').placeholder = cifrado === 'implicito' ? '990' : '21';
    });
  });

  $id('f-anonimo').addEventListener('change', () => {
    $id('f-credenciales').hidden = $id('f-anonimo').checked;
  });

  document.querySelectorAll('.chip-dia').forEach((chip) => {
    chip.addEventListener('click', () => {
      chip.setAttribute('aria-pressed', chip.getAttribute('aria-pressed') !== 'true');
      previa();
    });
  });

  /* ----- vista previa de próximos disparos ----- */

  const previa = debounce(async () => {
    const caja = $id('f-previa');
    if (!caja) return;
    const prog = leerProg();
    if (!prog.dias_semana.length) {
      caja.innerHTML = ico('alerta', 13) + ' ningún día marcado: no se disparará nunca';
      return;
    }
    if (prog.cada > MAX_CADA) {
      caja.innerHTML = ico('alerta', 13) + ' el intervalo no puede pasar de ' + MAX_CADA;
      return;
    }
    if (!prog.cada || prog.cada < 1 || prog.ancla.length < 16) {
      caja.innerHTML = ico('calendario', 13) + ' completa el intervalo y el ancla para ver los próximos disparos';
      return;
    }
    try {
      const r = await api('/prog/proximos?prog=' + encodeURIComponent(JSON.stringify(prog)) + '&n=3');
      if (gen !== generacion) return;
      let lista = Array.isArray(r) ? r : (r && (r.proximos || r.disparos)) || [];
      const fechas = lista.map((x) => {
        if (typeof x === 'number') return new Date(x * 1000);
        if (typeof x === 'string') { const d = new Date(x.split(' ').join('T')); return isNaN(d.getTime()) ? null : d; }
        return null;
      }).filter(Boolean);
      caja.innerHTML = fechas.length
        ? ico('calendario', 13) + ' próximos: <span class="mono">' + fechas.map(formatoDisparo).map(esc).join(' · ') + '</span>'
        : ico('alerta', 13) + ' la programación no produce ningún disparo';
    } catch (e) {
      if (gen !== generacion) return;
      // Si el backend rechaza la programación, su mensaje es más útil que el nuestro.
      caja.innerHTML = ico('alerta', 13) + ' ' +
        esc(e.codigo === 400 ? e.message : 'no se pudo calcular la vista previa');
    }
  }, 250);

  ['f-cada', 'f-unidad', 'f-fecha', 'f-hora'].forEach((cid) => {
    $id(cid).addEventListener('change', previa);
    $id(cid).addEventListener('input', previa);
  });
  previa();

  /* ----- probar conexión ----- */

  $id('btn-probar').addEventListener('click', async () => {
    const boton = $id('btn-probar');
    const caja = $id('probar-caja');
    const campos = leerCampos();
    if (!campos.host) {
      caja.innerHTML = '<div class="probar-resultado probar-resultado--mal"><div class="titu">' +
        ico('alerta', 15) + 'Falta el host</div></div>';
      return;
    }
    if (editar && !campos.anonimo && !campos.clave) {
      caja.innerHTML = '<div class="probar-resultado"><div class="titu sec">' + ico('llave', 15) +
        'Escribe la contraseña para probar</div>' +
        '<div class="bienvenida">La guardada no se reenvía al navegador; para probar hace falta teclearla.</div></div>';
      return;
    }
    boton.disabled = true;
    boton.innerHTML = '<span class="girito"></span>Probando…';
    try {
      const r = await api('/probar', 'POST', campos);
      if (gen !== generacion) return;
      const rasgo = (v, texto) => '<span class="tag' + (v ? ' tag--azul' : '') + '">' + texto + (v ? ' sí' : ' no') + '</span>';
      if (r && r.ok) {
        caja.innerHTML = '<div class="probar-resultado probar-resultado--ok">' +
          '<div class="titu">' + ico('check', 15) + 'Conexión correcta</div>' +
          (r.bienvenida ? '<div class="bienvenida">' + esc(r.bienvenida) + '</div>' : '') +
          '<div class="rasgos">' + rasgo(r.tls, 'TLS') + rasgo(r.mlsd, 'MLSD') + '</div>' +
          (r.muestra && r.muestra.length
            ? '<div class="muestra">' + r.muestra.slice(0, 8).map((n) => '<span>' + esc(n) + '</span>').join('') + '</div>'
            : '') +
          '</div>';
      } else {
        caja.innerHTML = '<div class="probar-resultado probar-resultado--mal">' +
          '<div class="titu">' + ico('alerta', 15) + 'No se pudo conectar</div>' +
          '<div class="bienvenida">' + esc((r && r.mensaje) || 'sin detalle') + '</div></div>';
      }
    } catch (e) {
      if (gen !== generacion) return;
      caja.innerHTML = '<div class="probar-resultado probar-resultado--mal">' +
        '<div class="titu">' + ico('alerta', 15) + 'No se pudo probar</div>' +
        '<div class="bienvenida">' + esc(e.message) + '</div></div>';
    }
    boton.disabled = false;
    boton.innerHTML = ico('radar', 15) + 'Probar conexión';
  });

  /* ----- guardar con validación ----- */

  const marcarError = (cid, mensaje) => {
    const campo = $id(cid);
    campo.classList.add('invalido');
    const aviso = document.createElement('div');
    aviso.className = 'error-campo';
    aviso.textContent = mensaje;
    campo.parentElement.appendChild(aviso);
  };

  // Aviso a pie de formulario (validación de conjunto y errores del servidor).
  const decirEnForm = (mensaje) => {
    const caja = $id('form-error');
    if (!caja) return;
    caja.innerHTML = mensaje ? cajaError(mensaje) : '';
    caja.hidden = !mensaje;
  };

  $id('form-srv').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    document.querySelectorAll('.error-campo').forEach((e) => e.remove());
    document.querySelectorAll('.invalido').forEach((e) => e.classList.remove('invalido'));
    decirEnForm('');
    const campos = leerCampos();
    let mal = false, aviso = '';
    if (!campos.nombre) { marcarError('f-nombre', 'Ponle un nombre.'); mal = true; }
    if (!campos.host) { marcarError('f-host', 'Falta el host.'); mal = true; }
    if (campos.puerto != null && (isNaN(campos.puerto) || campos.puerto < 1 || campos.puerto > 65535)) {
      marcarError('f-puerto', 'Entre 1 y 65535 (o en blanco).'); mal = true;
    }
    if (!campos.anonimo && !campos.usuario) { marcarError('f-usuario', 'Falta el usuario (o activa el acceso anónimo).'); mal = true; }
    if (!campos.prog.cada || campos.prog.cada < 1 || campos.prog.cada > MAX_CADA) {
      marcarError('f-cada', 'Un número entre 1 y ' + MAX_CADA + '.'); mal = true;
    }
    if (campos.prog.ancla.length < 16) { marcarError('f-fecha', 'Completa fecha y hora.'); mal = true; }
    if (!campos.prog.dias_semana.length) { aviso = 'Marca al menos un día de la semana.'; mal = true; }
    if (mal) { decirEnForm(aviso || 'Revisa los campos marcados.'); return; }
    const boton = $id('btn-guardar');
    boton.disabled = true;
    try {
      let sid = id;
      if (editar) {
        await api('/servidores/' + id, 'PUT', campos);
      } else {
        const r = await api('/servidores', 'POST', campos);
        sid = r && r.id;
      }
      await pedirEstado();
      toast('Servidor guardado', 'ok');
      location.hash = sid != null ? '#/srv/' + sid : '#/';
    } catch (e) {
      // El servidor valida también (programación imposible, campos vacíos…):
      // su mensaje se enseña en el formulario, no en un toast que se escapa.
      decirEnForm(e.message);
      if (/programaci|intervalo|unidad|ancla|cada/i.test(e.message || '')) {
        $id('f-cada').classList.add('invalido');
      }
      boton.disabled = false;
    }
  });
}

/* ============================================================
   Vista: ajustes (#/ajustes)
   ============================================================ */

// Una fila por servidor con lo que ocupa su histórico, y el total aparte. La
// lista llega ya ordenada de mayor a menor; el que aún no ocupa nada sale igual.
function htmlEspacio(aj) {
  const filas = (aj && aj.espacio) || [];
  if (!filas.length) {
    return '<p class="sec" style="font-size:var(--txt-xs);margin:0">Aún no hay servidores que ocupen sitio.</p>';
  }
  // Barra proporcional al que más ocupa, muy tenue: la lista se lee como un
  // ranking sin dejar de ser una lista de cifras. La proporción va en --p.
  let mayor = 0;
  for (const f of filas) mayor = Math.max(mayor, f.bytes || 0);
  let s = '<div class="espacio">';
  for (const f of filas) {
    const detalle = num(f.n_snapshots || 0) + ' fotos · ' + num(f.n_cambios || 0) +
      ' cambios · ' + num(f.n_escaneos || 0) + ' escaneos';
    const p = mayor && f.bytes ? (f.bytes / mayor).toFixed(3) : 0;
    s += '<div class="espacio-fila" title="' + esc(detalle) + '"' +
      (p ? ' style="--p:' + p + '"' : '') + '>' +
      '<span class="nom">' + esc(f.nombre) + '</span>' +
      '<span class="mono val">' + (f.bytes ? esc(tam(f.bytes)) : '—') + '</span></div>';
  }
  return s + '<div class="espacio-fila espacio-fila--total"><span class="nom">Total</span>' +
    '<span class="mono val">' + esc(tam(aj.espacio_total || 0)) + '</span></div></div>';
}

function dependenciasAvisos(gen) {
  return {
    api: api, esc: esc, ico: ico, toast: toast, confirmar: confirmar,
    cajaError: cajaError, app: app, vigente: function () { return gen === generacion; }
  };
}

async function vistaAjustes() {
  const gen = generacion;
  const vista = document.getElementById('vista');
  tituloPestana('ajustes');
  vista.innerHTML = '<div class="vista-cab"><h1>Ajustes</h1></div><div class="ajustes">' + esqBloques(3) + '</div>';

  let aj;
  try {
    aj = await api('/ajustes');
  } catch (e) {
    if (gen !== generacion) return;
    vista.querySelector('.ajustes').innerHTML = cajaError('No se pudieron cargar los ajustes: ' + e.message);
    toast(e.message);
    return;
  }
  if (gen !== generacion) return;

  vista.querySelector('.ajustes').innerHTML =
    htmlAjustesAvisos() +
    '<div class="form-tarjeta"><h2>Cuenta</h2>' +
    '<form id="form-usuario">' +
    '<div class="campo"><label for="aj-usuario">Nombre de usuario</label>' +
    '<input type="text" id="aj-usuario" maxlength="64" autocomplete="username" spellcheck="false" value="' +
    esc(aj.usuario || '') + '"></div>' +
    '<div class="campo"><label for="aj-usuario-clave">Tu contraseña</label>' +
    '<input type="password" id="aj-usuario-clave" autocomplete="current-password">' +
    '<div class="ayuda">Hace falta para cambiar el nombre, aunque la sesión esté abierta.</div></div>' +
    '<button type="submit" class="boton">' + ico('usuario', 15) + 'Cambiar nombre</button>' +
    '</form>' +
    '<div class="ajuste-separa"></div>' +
    '<form id="form-clave">' +
    '<div class="campo"><label for="aj-actual">Contraseña actual</label>' +
    '<input type="password" id="aj-actual" autocomplete="current-password"></div>' +
    '<div class="campo campo-fila">' +
    '<div><label for="aj-nueva">Nueva contraseña</label>' +
    '<input type="password" id="aj-nueva" autocomplete="new-password"></div>' +
    '<div><label for="aj-repite">Repítela</label>' +
    '<input type="password" id="aj-repite" autocomplete="new-password"></div></div>' +
    '<button type="submit" class="boton">' + ico('llave', 15) + 'Cambiar contraseña</button>' +
    '</form></div>' +

    '<div class="form-tarjeta"><h2>Histórico</h2>' +
    '<div class="campo"><label for="aj-retencion">Retención de fotos (snapshots)</label>' +
    '<div style="display:flex;gap:.6rem;align-items:center">' +
    '<input type="number" id="aj-retencion" min="0" style="width:6.5rem" value="' + esc(aj.retencion_snapshots != null ? aj.retencion_snapshots : '90') + '">' +
    '<button type="button" class="boton" id="btn-retencion">Guardar</button></div>' +
    '<div class="ayuda">Cuántas fotos completas se conservan por servidor; 0 = todas. El registro de cambios no se borra nunca.</div>' +
    '</div></div>' +

    '<div class="form-tarjeta"><h2>Espacio en disco</h2>' +
    htmlEspacio(aj) +
    '<div class="ayuda">Lo que ocupa el histórico de cada servidor dentro de la base de datos: sus fotos, sus cambios y sus escaneos.</div>' +
    '</div>' +

    '<div class="form-tarjeta"><h2>Apariencia</h2>' +
    // La fila reparte rótulo a un lado y control al otro; sin descripción, el
    // hueco del medio quedaba muerto y era el único control de la página que
    // no caía en la columna de los demás.
    '<div class="ajuste-fila"><div><div>Tema</div>' +
    '<div class="desc">Se guarda en este navegador, no en el servidor.</div></div>' +
    '<div class="segmentos" role="group" aria-label="tema">' +
    '<button type="button" data-t="oscuro" aria-pressed="' + (temaActual() === 'oscuro') + '">' + ico('luna', 13) + ' Oscuro</button>' +
    '<button type="button" data-t="claro" aria-pressed="' + (temaActual() === 'claro') + '">' + ico('sol', 13) + ' Claro</button>' +
    '</div></div></div>' +

    '<div class="ajuste-fila ajuste-fila--pie">' +
    '<span class="terc" style="font-size:var(--txt-xs)">ftpstalker ' + esc(app.version ? 'v' + app.version : '') + '</span>' +
    '<button type="button" class="boton boton--fantasma" id="btn-salir">' + ico('salir', 15) + 'Cerrar sesión</button></div>';

  document.getElementById('form-usuario').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const campo = document.getElementById('aj-usuario');
    const campoClave = document.getElementById('aj-usuario-clave');
    const nuevo = campo.value.trim();
    if (!nuevo) { toast('El nombre de usuario no puede quedar vacío'); campo.focus(); return; }
    if (nuevo.length > 64) { toast('El nombre de usuario no puede pasar de 64 caracteres'); campo.focus(); return; }
    if (!campoClave.value) { toast('Escribe tu contraseña para confirmar el cambio'); campoClave.focus(); return; }
    const boton = ev.target.querySelector('button[type="submit"]');
    boton.disabled = true;
    try {
      const r = await api('/usuario', 'POST', { usuario: nuevo, clave: campoClave.value });
      // el servidor manda el nombre tal y como lo ha guardado: manda el suyo
      campo.value = (r && r.usuario) || nuevo;
      campoClave.value = '';
      toast('Ahora entras como «' + campo.value + '»', 'ok');
    } catch (e) { toast(e.message); }
    boton.disabled = false;
  });

  document.getElementById('form-clave').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const actual = document.getElementById('aj-actual').value;
    const nueva = document.getElementById('aj-nueva').value;
    const repite = document.getElementById('aj-repite').value;
    if (!actual) { toast('Escribe la contraseña actual'); return; }
    if (nueva.length < 8) { toast('La nueva contraseña necesita al menos 8 caracteres'); return; }
    if (nueva !== repite) { toast('Las dos copias de la nueva contraseña no coinciden'); return; }
    try {
      await api('/clave', 'POST', { actual: actual, nueva: nueva });
      // El servidor cierra todas las sesiones (también esta): al login.
      toast('Contraseña cambiada. Entra de nuevo con la nueva', 'ok');
      app.auth = false;
      pintarCabecera();
      location.hash = '#/login';
    } catch (e) { toast(e.message); }
  });

  document.getElementById('btn-retencion').addEventListener('click', async () => {
    const v = parseInt(document.getElementById('aj-retencion').value, 10);
    if (isNaN(v) || v < 0) { toast('La retención debe ser 0 o más'); return; }
    try {
      await api('/ajustes', 'PUT', { retencion_snapshots: v });
      toast('Retención guardada', 'ok');
    } catch (e) { toast(e.message); }
  });

  vista.querySelectorAll('[data-t]').forEach((b) => {
    b.addEventListener('click', () => {
      ponerTema(b.dataset.t);
      vista.querySelectorAll('[data-t]').forEach((o) => o.setAttribute('aria-pressed', String(o === b)));
    });
  });

  document.getElementById('btn-salir').addEventListener('click', async () => {
    try { await api('/logout', 'POST', {}); } catch (e) { /* da igual: fuera */ }
    app.auth = false;
    pintarCabecera();
    location.hash = '#/login';
  });

  const limpiarAvisos = enlazarAjustesAvisos(vista.querySelector('.ajustes'), dependenciasAvisos(gen));
  if (typeof limpiarAvisos === 'function') alSalirVista = limpiarAvisos;
}

/* ============================================================
   Vistas: login y setup
   ============================================================ */

function vistaLogin() {
  const vista = document.getElementById('vista');
  tituloPestana('entrar');
  vista.innerHTML =
    '<div class="acceso">' +
    '<form class="acceso-tarjeta" id="form-login">' +
    '<h1>Entrar</h1>' +
    '<div class="campo"><label for="l-usuario">Usuario</label>' +
    '<input type="text" id="l-usuario" autocomplete="username" autofocus></div>' +
    '<div class="campo"><label for="l-clave">Contraseña</label>' +
    '<input type="password" id="l-clave" autocomplete="current-password"></div>' +
    '<button type="submit" class="boton boton--primario">Entrar</button>' +
    '<div class="acceso-error" id="l-error" hidden></div>' +
    '</form>' +
    // El título ya está arriba: repetir «ftpstalker» en el pie no aporta
    // nada. Se queda la versión, que sí se busca alguna vez.
    '<div class="acceso-pie">' + (app.version ? 'v' + esc(app.version) : '') + '</div></div>';

  document.getElementById('l-usuario').focus();
  document.getElementById('form-login').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const errorCaja = document.getElementById('l-error');
    errorCaja.hidden = true;
    const boton = ev.target.querySelector('button[type="submit"]');
    boton.disabled = true;
    try {
      await api('/login', 'POST', {
        usuario: document.getElementById('l-usuario').value.trim(),
        clave: document.getElementById('l-clave').value
      });
      await pedirEstado();
      pintarCabecera();
      location.hash = '#/';
    } catch (e) {
      errorCaja.textContent = e.codigo === 401 ? 'Usuario o contraseña incorrectos.' : e.message;
      errorCaja.hidden = false;
      boton.disabled = false;
    }
  });
}

function vistaSetup() {
  const vista = document.getElementById('vista');
  tituloPestana('primer arranque');
  vista.innerHTML =
    '<div class="acceso">' +
    '<form class="acceso-tarjeta" id="form-setup">' +
    '<h1>Primer arranque</h1>' +
    '<p class="intro">Crea la cuenta de administración. Solo puede haber una.</p>' +
    '<div class="campo"><label for="s-usuario">Usuario</label>' +
    '<input type="text" id="s-usuario" autocomplete="username" autofocus></div>' +
    '<div class="campo"><label for="s-clave">Contraseña <span class="terc">(mínimo 8)</span></label>' +
    '<input type="password" id="s-clave" autocomplete="new-password"></div>' +
    '<div class="campo"><label for="s-repite">Repite la contraseña</label>' +
    '<input type="password" id="s-repite" autocomplete="new-password"></div>' +
    '<button type="submit" class="boton boton--primario">Crear cuenta y empezar</button>' +
    '<div class="acceso-error" id="s-error" hidden></div>' +
    '</form>' +
    '<div class="acceso-pie">Vigila servidores FTP y recuerda cada archivo nuevo, borrado o modificado.</div></div>';

  document.getElementById('s-usuario').focus();
  document.getElementById('form-setup').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const errorCaja = document.getElementById('s-error');
    const usuario = document.getElementById('s-usuario').value.trim();
    const clave = document.getElementById('s-clave').value;
    const repite = document.getElementById('s-repite').value;
    errorCaja.hidden = true;
    const decir = (m) => { errorCaja.textContent = m; errorCaja.hidden = false; };
    if (!usuario) return decir('Elige un nombre de usuario.');
    if (clave.length < 8) return decir('La contraseña necesita al menos 8 caracteres.');
    if (clave !== repite) return decir('Las dos contraseñas no coinciden.');
    const boton = ev.target.querySelector('button[type="submit"]');
    boton.disabled = true;
    try {
      await api('/setup', 'POST', { usuario: usuario, clave: clave });
      await pedirEstado();
      pintarCabecera();
      location.hash = '#/';
    } catch (e) {
      decir(e.message);
      boton.disabled = false;
    }
  });
}

/* ============================================================
   404 y router
   ============================================================ */

function vista404(mensaje) {
  const vista = document.getElementById('vista');
  tituloPestana('no encontrado');
  vista.innerHTML =
    '<div class="vacio vacio--alto">' + ico('buscar', 40) +
    '<h2>Página no encontrada</h2>' +
    '<p>' + esc(mensaje || 'Esa dirección no existe.') + '</p>' +
    '<a class="boton" href="#/">Volver al panel</a></div>';
}

function renderRuta() {
  generacion++;
  alSondeo = null;
  // La vista que se va se lleva sus listeners globales (si no, cada paseo por
  // el árbol dejaba un keydown vivo reteniendo el snapshot entero).
  if (alSalirVista) {
    const limpiar = alSalirVista;
    alSalirVista = null;
    try { limpiar(); } catch (e) { /* una vista rota no impide pintar la siguiente */ }
  }
  if (modalActual) cerrarModal(false, false);
  document.getElementById('modal').innerHTML = '';
  const crudo = (location.hash || '#/').slice(1);
  const separador = crudo.indexOf('?');
  const camino = separador === -1 ? crudo : crudo.slice(0, separador);
  const consulta = new URLSearchParams(separador === -1 ? '' : crudo.slice(separador + 1));

  if (!app.auth) {
    if (camino === '/setup') return app.configurado ? vistaLogin() : vistaSetup();
    if (camino === '/login') return app.configurado ? vistaLogin() : vistaSetup();
    location.hash = app.configurado ? '#/login' : '#/setup';
    return;
  }
  if (camino === '/login' || camino === '/setup') { location.hash = '#/'; return; }

  const partes = camino.split('/').filter(Boolean);

  /* El nombre de transición compartido solo tiene sentido entre el panel y la
     ficha de ESE servidor. Yendo a cualquier otra vista se suelta: si se
     quedara puesto, una tarjeta del panel podría llevarlo a la vez que la
     cabecera de otra pantalla y la transición se rompería entera. */
  if (vtSrv != null) {
    const enElPar = !partes.length ||
      (partes[0] === 'srv' && !partes[2] && parseInt(partes[1], 10) === vtSrv);
    if (!enElPar) vtSrv = null;
  }

  if (!partes.length) return vistaPanel();
  if (partes[0] === 'nuevo') return vistaFormulario(null);
  if (partes[0] === 'ajustes') {
    if (partes[1] === 'avisos') {
      if (partes[2] && /^\d+$/.test(partes[2])) {
        const gen = generacion;
        return vistaAvisosServidor(parseInt(partes[2], 10), consulta, dependenciasAvisos(gen));
      }
      return vista404();
    }
    if (partes[1] === 'aviso') {
      const gen = generacion;
      if (partes[2] === 'nuevo') return vistaRegla(null, consulta, dependenciasAvisos(gen));
      if (partes[2] && /^\d+$/.test(partes[2])) {
        return vistaRegla(parseInt(partes[2], 10), consulta, dependenciasAvisos(gen));
      }
      return vista404();
    }
    if (!partes[1]) return vistaAjustes();
    return vista404();
  }
  if (partes[0] === 'srv' && partes[1]) {
    const id = parseInt(partes[1], 10);
    if (isNaN(id)) return vista404();
    const sub = partes[2] || '';
    if (sub === '') return vistaDetalle(id);
    if (sub === 'arbol') return vistaArbol(id, consulta.get('ruta') || '', consulta.get('foto') || '');
    if (sub === 'comparar') return vistaComparar(id, consulta);
    if (sub === 'editar') return vistaFormulario(id);
  }
  return vista404();
}

// Cambia de vista con View Transitions si el navegador las trae.
function pintar() {
  // Con la pestaña oculta las transiciones abortan (InvalidStateError): mejor
  // pintar a pelo. Y el finished rechazado hay que tragarlo o ensucia consola.
  if (document.startViewTransition && !movimientoReducido() && !document.hidden) {
    try {
      const t = document.startViewTransition(() => { renderRuta(); });
      // Si la transición se aborta (pestaña oculta, otra transición encima)
      // rechazan las tres promesas: hay que tragarlas o ensucian la consola.
      if (t) {
        ['ready', 'finished', 'updateCallbackDone'].forEach((k) => {
          if (t[k] && t[k].catch) t[k].catch(() => {});
        });
      }
    } catch (e) {
      renderRuta();
    }
  } else {
    renderRuta();
  }
}

/* ============================================================
   Arranque
   ============================================================ */

async function arrancar() {
  const vista = document.getElementById('vista');
  vista.innerHTML = esqTarjetas(3);
  try {
    await pedirEstado();
  } catch (e) {
    vista.innerHTML =
      '<div class="vacio vacio--alto">' + ico('alerta', 40) +
      '<h2>Sin conexión</h2><p>No se pudo conectar con el servidor de ftpstalker. Comprueba que está en marcha.</p>' +
      '<button class="boton" id="btn-reintentar">Reintentar</button></div>';
    vista.querySelector('#btn-reintentar').addEventListener('click', () => location.reload());
    setTimeout(arrancar, 8000);
    return;
  }
  pintarCabecera();
  renderRuta();
  window.addEventListener('hashchange', pintar);
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') sondear();
  });
  programarSondeo();
}

// Las fechas relativas envejecen solas: refresco global cada minuto que solo
// reescribe el texto de los nodos marcados, sin volver a pintar la vista.
setInterval(() => actualizarRelativos(document), 60000);

animarLogo(document.querySelector('.marca'), document.getElementById('logo-trazo'));
document.getElementById('marca-icono').addEventListener('click', (e) => {
  // sin sesión el servidor no dice su versión: tampoco la que quedó de antes de salir
  abrirAcerca(e.currentTarget, app.auth ? esc(app.version) : '', ico('x', 20));
});
arrancar();
