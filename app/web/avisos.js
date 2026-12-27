/* Panel de avisos: campana, ajustes de notificaciones y editor de reglas.

   No importa de app.js para no crear un ciclo: las piezas que necesitan la
   aplicación reciben sus dependencias en `dep` (api, esc, ico, toast, confirmar,
   cajaError, app y vigente). */

const API_NOTIF = '/api/notificaciones';
const MAX_NOMBRE = 80;   // el mismo tope que valida el servidor
const EVENTO_CAMBIO = 'notificaciones:cambio';
const NIVELES = [['urgent', 'Urgente'], ['normal', 'Normal'], ['info', 'Informativo']];
const TIPOS = [['N', 'Nuevos', 'nuevos'], ['B', 'Borrados', 'borrados'], ['M', 'Modificados', 'modificados']];

function unirTexto(partes) {
  if (!partes.length) return '';
  if (partes.length === 1) return partes[0];
  return partes.slice(0, -1).join(', ') + ' y ' + partes[partes.length - 1];
}

function cuerpoRegla(regla) {
  return {
    nombre: regla.nombre,
    activa: !!regla.activa,
    clase: regla.clase,
    todos: !!regla.todos,
    servidores: Array.isArray(regla.servidores) ? regla.servidores.slice() : [],
    tipos: Array.isArray(regla.tipos) ? regla.tipos.slice() : ['N', 'B', 'M'],
    incluye: regla.incluye || '',
    excluye: regla.excluye || '',
    carpeta: regla.carpeta || '',
    minimo: regla.minimo != null ? regla.minimo : 1,
    fallos: regla.fallos != null ? regla.fallos : 2,
    nivel: regla.nivel || 'normal'
  };
}

function nombreServidor(id, app, servidoresAvisos) {
  const propios = (app && app.servidores) || [];
  const s = propios.find((x) => x.id === id) ||
    (servidoresAvisos || []).find((x) => x.id === id);
  return s ? (s.nombre || ('Servidor ' + id)) : ('Servidor ' + id);
}

function resumenRegla(regla, app, servidoresAvisos) {
  const partes = [];
  if (regla.todos) {
    const lista = servidoresAvisos && servidoresAvisos.length
      ? servidoresAvisos
      : ((app && app.servidores) || []);
    const exceptuados = lista.filter((s) => {
      const modo = s.modo || s.avisos_modo || 'general';
      return modo === 'propio' || modo === 'silencio';
    });
    if (!exceptuados.length) {
      partes.push('todos los servidores');
    } else if (exceptuados.length === 1) {
      partes.push('todos los servidores menos ' +
        (exceptuados[0].nombre || ('Servidor ' + exceptuados[0].id)));
    } else {
      partes.push('todos los servidores menos ' + exceptuados.length);
    }
  } else {
    const ids = Array.isArray(regla.servidores) ? regla.servidores : [];
    if (!ids.length) {
      partes.push('ningún servidor');
    } else if (ids.length > 3) {
      partes.push(ids.length + ' servidores');
    } else {
      const nombres = ids.map((id) => nombreServidor(id, app, servidoresAvisos));
      partes.push(unirTexto(nombres));
    }
  }
  if (regla.clase === 'averia') {
    const fallos = Number(regla.fallos) || 1;
    partes.push('tras ' + fallos + (fallos === 1 ? ' fallo seguido' : ' fallos seguidos'));
  } else {
    const tipos = TIPOS.filter((t) => (regla.tipos || []).includes(t[0])).map((t) => t[2]);
    partes.push(tipos.length ? unirTexto(tipos) : 'ningún cambio');
    const filtro = String(regla.incluye || '').trim().replace(/\s*\n+\s*/g, ', ');
    if (filtro) partes.push(filtro);
  }
  const nivel = (NIVELES.find((n) => n[0] === regla.nivel) || ['', 'Normal'])[1];
  partes.push(nivel);
  return partes.join(' · ');
}

function nombreAutomatico(datos, app) {
  let base = 'Avería';
  if (datos.clase !== 'averia') {
    const tipos = TIPOS.filter((t) => (datos.tipos || []).includes(t[0]));
    base = tipos.length === 1 ? tipos[0][1] : 'Cambios';
  }
  let donde = '';
  if (datos.todos) {
    donde = ' en cualquier servidor';
  } else if ((datos.servidores || []).length === 1) {
    const id = datos.servidores[0];
    const srv = ((app && app.servidores) || []).find((s) => s.id === id);
    donde = ' en ' + (srv ? (srv.nombre || ('Servidor ' + id)) : ('Servidor ' + id));
  } else if ((datos.servidores || []).length > 1) {
    donde = ' en ' + datos.servidores.length + ' servidores';
  }
  const filtro = String(datos.incluye || '').trim();
  const nombre = base + donde + (filtro ? ': ' + filtro : '');
  return nombre.length > MAX_NOMBRE ? nombre.slice(0, MAX_NOMBRE - 1) + '…' : nombre;
}

function fechaLegible(epoch) {
  if (!epoch) return '';
  try {
    return new Date(epoch * 1000).toLocaleString('es-ES', {
      day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit'
    }).split('.').join('');
  } catch (e) {
    return '';
  }
}

function htmlEnsayo(resultado, esc) {
  const dias = resultado && resultado.dias != null ? Number(resultado.dias) : 30;
  const avisos = resultado && resultado.avisos != null ? Number(resultado.avisos) : 0;
  const veces = avisos === 0 ? 'ninguna vez'
    : avisos === 1 ? 'una vez'
      : avisos.toLocaleString('es-ES') + ' veces';
  let s = '<p class="aviso-ensayo-texto">' +
    (dias === 1 ? 'En el último día' : 'En los últimos ' + esc(dias) + ' días') +
    (avisos === 0 ? ' no' : '') + ' te habría avisado ' + esc(veces) + '.</p>';
  if (dias > 0 && avisos / dias > 5) {
    s += '<p class="aviso-ensayo-muchos">Son muchos: sube el mínimo o baja la importancia.</p>';
  }
  const ejemplo = resultado && resultado.ejemplo;
  if (ejemplo) {
    s += '<div class="aviso-ensayo-ejemplo">' +
      '<strong>' + esc(ejemplo.titulo || '') + '</strong>' +
      '<div class="aviso-ensayo-cuerpo mono">' + esc(ejemplo.cuerpo || '') + '</div>' +
      '<div class="aviso-ensayo-cuando">' + esc(fechaLegible(ejemplo.cuando)) + '</div>' +
      '</div>';
  }
  return s;
}

function fijarModoEnApp(dep, id, modo) {
  const servidores = (dep.app && dep.app.servidores) || [];
  for (const s of servidores) {
    if (s.id === id) s.avisos_modo = modo;
  }
}

function reglaNombra(regla, sid) {
  return !!regla && regla.todos === false &&
    Array.isArray(regla.servidores) && regla.servidores.indexOf(sid) !== -1;
}

function resumenServidor(entrada, reglas) {
  const modo = entrada.modo === 'propio' || entrada.modo === 'silencio' ? entrada.modo : 'general';
  const activas = (reglas || []).filter((r) => r && r.activa);
  if (modo === 'silencio') return 'no avisa de nada';
  if (modo === 'general') {
    return activas.some((r) => !!r.todos || reglaNombra(r, entrada.id))
      ? 'los generales' : 'ninguno';
  }
  const partes = [];
  const c = entrada.cambios || {};
  if (c.activa !== false) {
    const tipos = TIPOS.filter((t) => {
      const elegidos = Array.isArray(c.tipos) && c.tipos.length ? c.tipos : ['N', 'B', 'M'];
      return elegidos.indexOf(t[0]) !== -1;
    }).map((t) => t[2]);
    let texto = tipos.length ? unirTexto(tipos) : 'ningún cambio';
    const filtro = String(c.incluye || '').trim().replace(/\s*\n+\s*/g, ', ');
    if (filtro) texto += ', ' + filtro;
    partes.push(texto);
  }
  const a = entrada.averia || {};
  if (a.activa !== false) {
    const fallos = Number(a.fallos) || 2;
    partes.push('tras ' + fallos + (fallos === 1 ? ' fallo seguido' : ' fallos seguidos'));
  }
  const nombran = activas.filter((r) => reglaNombra(r, entrada.id)).length;
  if (nombran) partes.push(nombran === 1 ? 'y 1 que lo nombra' : 'y ' + nombran + ' que lo nombran');
  return partes.length ? partes.join(' · ') : 'ninguno';
}

function htmlListaReglas(reglas, dep, vacio, servidoresAvisos) {
  if (!reglas.length) return '<p class="ayuda">' + dep.esc(vacio) + '</p>';
  return '<div class="avisos-regla-lista">' +
    reglas.map((r) =>
      '<div class="aviso-regla">' +
      '<div class="aviso-regla-cuerpo">' +
      '<a class="aviso-regla-nombre" href="#/ajustes/aviso/' + r.id + '">' +
      dep.esc(r.nombre || 'Aviso') + '</a>' +
      '<div class="ayuda aviso-regla-resumen">' +
      dep.esc(resumenRegla(r, dep.app, servidoresAvisos)) + '</div>' +
      '</div></div>').join('') +
    '</div>';
}

function htmlCamposCambios(d, dep, pref) {
  const chip = (t) => '<button type="button" class="chip-dia" data-tipo="' + t[0] +
    '" aria-pressed="' + (d.tipos.includes(t[0]) ? 'true' : 'false') + '" title="' +
    dep.esc(t[2]) + '">' + dep.esc(t[1]) + '</button>';
  const abierto = String(d.excluye || '').trim() || String(d.carpeta || '').trim() ||
    Number(d.minimo) !== 1;
  return '<div class="campo"><div class="chips-dias avisos-chips" role="group" aria-label="Qué cambios">' +
    TIPOS.map(chip).join('') + '</div></div>' +
    '<div class="campo"><label for="' + pref + '-incluye">Solo si el nombre o la ruta contiene</label>' +
    '<input type="text" id="' + pref + '-incluye" data-campo="incluye" data-mono maxlength="500" autocomplete="off" spellcheck="false" ' +
    'value="' + dep.esc(d.incluye) + '" placeholder="*.iso, debian-12">' +
    '<div class="ayuda">En blanco, todo. Separa varios con comas; vale el asterisco: *.iso.</div></div>' +
    '<details id="' + pref + '-afinar"' + (abierto ? ' open' : '') + '>' +
    '<summary>Afinar más</summary>' +
    '<div class="campo"><label for="' + pref + '-excluye">Salvo si contiene</label>' +
    '<input type="text" id="' + pref + '-excluye" data-campo="excluye" data-mono maxlength="500" autocomplete="off" spellcheck="false" ' +
    'value="' + dep.esc(d.excluye) + '"></div>' +
    '<div class="campo"><label for="' + pref + '-carpeta">Solo dentro de la carpeta</label>' +
    '<input type="text" id="' + pref + '-carpeta" data-campo="carpeta" data-mono maxlength="500" autocomplete="off" spellcheck="false" ' +
    'value="' + dep.esc(d.carpeta) + '"></div>' +
    '<div class="campo"><label for="' + pref + '-minimo">Avisar a partir de N cambios</label>' +
    '<input type="number" id="' + pref + '-minimo" data-campo="minimo" min="1" max="100000" value="' +
    dep.esc(d.minimo) + '"></div>' +
    '</details>';
}

function htmlSegmentosNivel(nivel) {
  return '<div class="segmentos" role="group" aria-label="Importancia" data-importancia>' +
    NIVELES.map((n) => '<button type="button" data-nivel="' + n[0] + '" aria-pressed="' +
      (nivel === n[0]) + '">' + n[1] + '</button>').join('') + '</div>';
}

function htmlCampoFallos(fallos, dep, pref) {
  return '<div class="campo"><label for="' + pref + '-fallos">Avisar tras N fallos seguidos</label>' +
    '<input type="number" id="' + pref + '-fallos" data-campo="fallos" min="1" max="50" value="' +
    dep.esc(fallos) + '">' +
    '<div class="ayuda">Con 2 o más te ahorras los avisos por cortes pasajeros.</div></div>';
}

function leerNivel(raiz) {
  const b = raiz.querySelector('[data-importancia] button[aria-pressed="true"]');
  return b ? b.dataset.nivel : 'normal';
}

function leerCampoTexto(raiz, campo) {
  const el = raiz.querySelector('[data-campo="' + campo + '"]');
  return el ? String(el.value || '').trim() : '';
}

function leerCampoEntero(raiz, campo) {
  const el = raiz.querySelector('[data-campo="' + campo + '"]');
  const v = parseInt(el ? el.value : '', 10);
  return isNaN(v) ? 0 : v;
}

function leerCamposCambios(raiz, clase) {
  const tipos = [];
  raiz.querySelectorAll('.avisos-chips .chip-dia[aria-pressed="true"]').forEach((c) => {
    tipos.push(c.dataset.tipo);
  });
  if (clase !== 'cambios' && !tipos.length) {
    for (const t of TIPOS) tipos.push(t[0]);
  }
  return {
    tipos: tipos,
    incluye: leerCampoTexto(raiz, 'incluye'),
    excluye: leerCampoTexto(raiz, 'excluye'),
    carpeta: leerCampoTexto(raiz, 'carpeta'),
    minimo: clase === 'averia' ? 1 : leerCampoEntero(raiz, 'minimo'),
    nivel: leerNivel(raiz)
  };
}

function leerCamposAveria(raiz) {
  return {
    fallos: leerCampoEntero(raiz, 'fallos'),
    nivel: leerNivel(raiz)
  };
}

function enlazarControlesRegla(raiz, alCambiar) {
  raiz.addEventListener('input', alCambiar);
  raiz.addEventListener('change', (ev) => {
    if (ev.target && ev.target.matches && ev.target.matches('input[type="radio"]')) {
      raiz.querySelectorAll('.radio-tarjeta').forEach((t) => {
        const inp = t.querySelector('input[type="radio"]');
        t.dataset.marcada = inp && inp.checked ? '1' : '0';
      });
    }
    alCambiar();
  });
  raiz.querySelectorAll('.avisos-chips .chip-dia').forEach((b) => {
    b.addEventListener('click', () => {
      b.setAttribute('aria-pressed', b.getAttribute('aria-pressed') === 'true' ? 'false' : 'true');
      alCambiar();
    });
  });
  raiz.querySelectorAll('[data-importancia]').forEach((grupo) => {
    grupo.querySelectorAll('button[data-nivel]').forEach((b) => {
      b.addEventListener('click', () => {
        grupo.querySelectorAll('button[data-nivel]').forEach((o) => {
          o.setAttribute('aria-pressed', String(o === b));
        });
        alCambiar();
      });
    });
  });
}

function crearEnsayo(dep, caja, obtenerDatos, ruta) {
  let timer = null;
  let secuencia = 0;
  const ensayar = async () => {
    if (!dep.vigente()) return;
    const numero = ++secuencia;
    const datos = obtenerDatos();
    if (!datos) return;
    try {
      const r = await dep.api(ruta, 'POST', datos);
      if (numero !== secuencia || !dep.vigente()) return;
      caja.innerHTML = htmlEnsayo(r || {}, dep.esc);
    } catch (e) {
      if (numero !== secuencia || !dep.vigente()) return;
      caja.innerHTML = '<p class="aviso-ensayo-error">' + dep.esc(e.message) + '</p>';
    }
  };
  const programar = () => {
    clearTimeout(timer);
    secuencia++;
    timer = setTimeout(() => { timer = null; ensayar(); }, 400);
  };
  return { ensayar: ensayar, programar: programar };
}

/** Monta la campana de la librería dentro de `contenedor`. Sin el global, no hace nada. */
export function montarCampana(contenedor) {
  const vacio = { actualizar() {}, destruir() {} };
  if (!contenedor) return vacio;
  if (!window.Notificaciones || typeof window.Notificaciones.campana !== 'function') return vacio;
  try {
    return window.Notificaciones.campana(contenedor, { api: API_NOTIF });
  } catch (e) {
    return vacio;
  }
}

/** Esqueleto HTML de las tres tarjetas de avisos en Ajustes. */
export function htmlAjustesAvisos() {
  return '<div class="form-tarjeta avisos-tarjeta" id="av-notificaciones">' +
    '<div id="av-menu"></div>' +
    '<form id="av-url-form" class="av-url-form" hidden>' +
    '<div class="campo"><label for="av-url">Dirección del panel</label>' +
    '<div class="avisos-url-fila">' +
    '<input type="url" id="av-url" autocomplete="off" spellcheck="false">' +
    '<button type="submit" class="boton">Guardar</button></div>' +
    '<div class="ayuda">Los avisos enlazan aquí. Pon la dirección con la que entras desde el móvil.</div>' +
    '</div></form></div>' +
    '<div class="form-tarjeta avisos-tarjeta" id="av-reglas">' +
    '<h2>Avisos generales</h2>' +
    '<div class="ayuda">Valen para todos los servidores, salvo los que cambies abajo.</div>' +
    '<p class="avisos-sin-via" id="av-sin-via" hidden>Nada saldrá todavía: activa arriba una vía.</p>' +
    '<div id="av-reglas-lista" class="avisos-regla-lista"></div>' +
    '<div class="form-acciones">' +
    '<a class="boton" href="#/ajustes/aviso/nuevo">Nuevo aviso</a>' +
    '</div></div>' +
    '<div class="form-tarjeta avisos-tarjeta" id="av-servidores">' +
    '<h2>Avisos de cada servidor</h2>' +
    '<div class="ayuda">Cada servidor sigue los avisos generales. Aquí puedes darle los suyos o silenciarlo.</div>' +
    '<div id="av-servidores-lista" class="avisos-srv-lista"></div>' +
    '</div>';
}

/** Carga las tarjetas de avisos dentro de `raiz`. Devuelve la limpieza de listeners. */
export function enlazarAjustesAvisos(raiz, dep) {
  let vivo = true;
  let menuCtl = null;
  let estado = null;
  const esc = dep.esc;

  const notifCard = raiz.querySelector('#av-notificaciones');
  const reglasCard = raiz.querySelector('#av-reglas');
  const servidoresCard = raiz.querySelector('#av-servidores');
  const menuEl = raiz.querySelector('#av-menu');
  const formUrl = raiz.querySelector('#av-url-form');
  const inputUrl = raiz.querySelector('#av-url');
  const lista = raiz.querySelector('#av-reglas-lista');
  const listaServidores = raiz.querySelector('#av-servidores-lista');
  const sinVia = raiz.querySelector('#av-sin-via');

  const vigente = () => vivo && (!dep.vigente || dep.vigente());

  const pintarSinVia = () => {
    if (sinVia) sinVia.hidden = !!(estado && estado.activo);
  };

  const pintarReglas = () => {
    if (!lista) return;
    const reglas = (estado && estado.reglas) || [];
    if (!reglas.length) {
      lista.innerHTML = '<p class="ayuda">No hay ningún aviso. Crea uno para enterarte de lo que cambia.</p>';
      return;
    }
    let s = '';
    for (const r of reglas) {
      s += '<div class="aviso-regla" data-id="' + r.id + '">' +
        '<label class="interruptor" title="' + (r.activa ? 'Desactivar aviso' : 'Activar aviso') + '">' +
        '<input type="checkbox" data-aviso-activar="' + r.id + '"' +
        (r.activa ? ' checked' : '') +
        ' aria-label="' + esc('Activar ' + (r.nombre || 'aviso')) + '">' +
        '<span class="pista" aria-hidden="true"></span></label>' +
        '<div class="aviso-regla-cuerpo">' +
        '<a class="aviso-regla-nombre" href="#/ajustes/aviso/' + r.id + '">' +
        esc(r.nombre || 'Aviso') + '</a>' +
        '<div class="ayuda aviso-regla-resumen">' +
        esc(resumenRegla(r, dep.app, estado && estado.servidores)) + '</div>' +
        '</div></div>';
    }
    lista.innerHTML = s;
  };

  const pintarServidores = () => {
    if (!listaServidores) return;
    const servidores = (estado && estado.servidores) || [];
    if (!servidores.length) {
      listaServidores.innerHTML = '<p class="ayuda">Aún no hay servidores.</p>';
      return;
    }
    const reglas = (estado && estado.reglas) || [];
    let s = '';
    for (const srv of servidores) {
      const modo = srv.modo === 'propio' || srv.modo === 'silencio' ? srv.modo : 'general';
      const nombre = srv.nombre || ('Servidor ' + srv.id);
      s += '<div class="ajuste-fila" data-aviso-srv="' + srv.id + '">' +
        '<div class="aviso-regla-cuerpo">' +
        '<a class="aviso-regla-nombre" href="#/ajustes/avisos/' + srv.id + '">' +
        esc(nombre) + '</a>' +
        '<div class="ayuda aviso-regla-resumen">' +
        esc(resumenServidor(srv, reglas)) + '</div>' +
        '</div>' +
        '<select data-srv-modo="' + srv.id + '" aria-label="' + esc('Avisos de ' + nombre) + '">' +
        '<option value="general"' + (modo === 'general' ? ' selected' : '') + '>Generales</option>' +
        '<option value="propio"' + (modo === 'propio' ? ' selected' : '') + '>Propios</option>' +
        '<option value="silencio"' + (modo === 'silencio' ? ' selected' : '') + '>Silenciado</option>' +
        '</select></div>';
    }
    listaServidores.innerHTML = s;
  };

  const montarMenu = () => {
    if (!menuEl) return;
    if (!window.Notificaciones || typeof window.Notificaciones.menu !== 'function') {
      menuEl.innerHTML = '<h2>Notificaciones</h2><p class="ayuda">No se pudo cargar el menú de notificaciones.</p>';
      return;
    }
    try {
      menuCtl = window.Notificaciones.menu(menuEl, {
        api: API_NOTIF,
        titulo: 'Notificaciones',
        ejemplos: {
          urgent: 'Un servidor deja de responder',
          normal: 'Archivos nuevos',
          info: 'Resumen de cambios menores'
        }
      });
    } catch (e) {
      menuEl.innerHTML = '<h2>Notificaciones</h2><p class="ayuda">' +
        esc(String(e && e.message || e)) + '</p>';
    }
  };

  const alCambiarVias = async () => {
    try {
      const nuevo = await dep.api('/avisos');
      if (!vigente() || !nuevo) return;
      estado = nuevo;
      if (dep.app) {
        dep.app.avisos = { disponible: !!nuevo.disponible, activo: !!nuevo.activo };
      }
      pintarSinVia();
    } catch (e) {
      /* El menú ya muestra su propio error; la línea se queda como estaba. */
    }
  };

  const alCambiarRegla = async (ev) => {
    const input = ev.target && ev.target.closest ? ev.target.closest('[data-aviso-activar]') : null;
    if (!input || !estado || !Array.isArray(estado.reglas)) return;
    const id = parseInt(input.dataset.avisoActivar, 10);
    const regla = estado.reglas.find((r) => r.id === id);
    if (!regla) { input.checked = !input.checked; return; }
    const anterior = !!regla.activa;
    const nueva = input.checked;
    if (nueva === anterior) return;
    input.disabled = true;
    try {
      const r = await dep.api('/avisos/reglas/' + id, 'PUT',
        cuerpoRegla(Object.assign({}, regla, { activa: nueva })));
      if (!vigente()) return;
      if (r && r.regla) Object.assign(regla, r.regla);
      else regla.activa = nueva;
      input.checked = !!regla.activa;
      pintarServidores();
    } catch (e) {
      if (!vigente()) return;
      regla.activa = anterior;
      input.checked = anterior;
      dep.toast(e.message);
    } finally {
      input.disabled = false;
    }
  };

  // Un <select> cerrado cambia a cada flecha: ir de «Generales» a «Silenciado»
  // pasa por «Propios», y ahí no se puede saltar de vista.
  let ultimaTecla = '';
  const alPulsarTecla = (ev) => { ultimaTecla = ev.key; };
  const alPulsarPuntero = () => { ultimaTecla = ''; };
  const eligioDeVerdad = () => ultimaTecla === '' || ultimaTecla === 'Enter' || ultimaTecla === ' ';

  const alCambiarModoServidor = async (ev) => {
    const sel = ev.target && ev.target.closest ? ev.target.closest('select[data-srv-modo]') : null;
    if (!sel || !estado || !Array.isArray(estado.servidores)) return;
    const id = parseInt(sel.dataset.srvModo, 10);
    const entrada = estado.servidores.find((s) => s.id === id);
    if (!entrada) return;
    const anterior = entrada.modo === 'propio' || entrada.modo === 'silencio' ? entrada.modo : 'general';
    const nuevo = sel.value;
    if (nuevo === anterior) return;
    const abrirVista = nuevo === 'propio' && eligioDeVerdad();
    if (nuevo === 'propio' && !entrada.cambios.activa && !entrada.averia.activa) {
      // sin nada encendido el servidor no lo aceptaría: se enciende en su vista
      location.hash = '#/ajustes/avisos/' + id + '?modo=propio';
      return;
    }
    sel.disabled = true;
    try {
      const r = await dep.api('/avisos/servidores/' + id, 'PUT', { modo: nuevo });
      if (!vigente()) return;
      if (r && r.servidor) Object.assign(entrada, r.servidor);
      else entrada.modo = nuevo;
      fijarModoEnApp(dep, id, entrada.modo || nuevo);
      pintarServidores();
      pintarReglas();
      // al repintar se pierde el foco: quien va con teclado sigue donde estaba
      const repintado = listaServidores.querySelector('select[data-srv-modo="' + id + '"]');
      if (repintado) repintado.focus();
      if (abrirVista) location.hash = '#/ajustes/avisos/' + id;
    } catch (e) {
      if (!vigente()) return;
      sel.value = anterior;
      dep.toast(e.message);
    } finally {
      sel.disabled = false;
    }
  };

  const guardarUrl = async (ev) => {
    ev.preventDefault();
    if (!inputUrl) return;
    const boton = formUrl ? formUrl.querySelector('button[type="submit"]') : null;
    if (boton) boton.disabled = true;
    try {
      const r = await dep.api('/avisos', 'PUT', { url_panel: inputUrl.value.trim() });
      if (!vigente()) return;
      if (r && r.url_panel !== undefined) inputUrl.value = r.url_panel || '';
      dep.toast('Dirección guardada', 'ok');
    } catch (e) {
      if (!vigente()) return;
      dep.toast(e.message);
    } finally {
      if (boton) boton.disabled = false;
    }
  };

  if (lista) lista.addEventListener('change', alCambiarRegla);
  if (listaServidores) {
    listaServidores.addEventListener('change', alCambiarModoServidor);
    listaServidores.addEventListener('keydown', alPulsarTecla);
    listaServidores.addEventListener('pointerdown', alPulsarPuntero);
  }
  if (formUrl) formUrl.addEventListener('submit', guardarUrl);
  document.addEventListener(EVENTO_CAMBIO, alCambiarVias);

  (async () => {
    let est;
    try {
      est = await dep.api('/avisos');
    } catch (e) {
      if (!vigente()) return;
      if (reglasCard) reglasCard.remove();
      if (servidoresCard) servidoresCard.remove();
      if (notifCard) notifCard.innerHTML = dep.cajaError('No se pudieron cargar los avisos: ' + e.message);
      dep.toast(e.message);
      return;
    }
    if (!vigente()) return;
    estado = est || {};
    if (dep.app) {
      dep.app.avisos = { disponible: !!estado.disponible, activo: !!estado.activo };
    }
    if (!estado.disponible) {
      if (reglasCard) reglasCard.remove();
      if (servidoresCard) servidoresCard.remove();
      if (notifCard) {
        notifCard.innerHTML = '<h2>Notificaciones</h2><div class="ayuda">' +
          esc(estado.motivo || 'Las notificaciones no están disponibles en este servidor.') + '</div>';
      }
      return;
    }
    if (inputUrl) {
      inputUrl.value = estado.url_panel || '';
      inputUrl.placeholder = location.origin || '';
    }
    if (formUrl) formUrl.hidden = false;
    montarMenu();
    pintarReglas();
    pintarServidores();
    pintarSinVia();
  })();

  return function limpiar() {
    vivo = false;
    document.removeEventListener(EVENTO_CAMBIO, alCambiarVias);
    if (lista) lista.removeEventListener('change', alCambiarRegla);
    if (listaServidores) {
      listaServidores.removeEventListener('change', alCambiarModoServidor);
      listaServidores.removeEventListener('keydown', alPulsarTecla);
      listaServidores.removeEventListener('pointerdown', alPulsarPuntero);
    }
    if (formUrl) formUrl.removeEventListener('submit', guardarUrl);
    if (menuCtl && typeof menuCtl.destruir === 'function') {
      try { menuCtl.destruir(); } catch (e) { /* la vista ya se va */ }
    }
    menuCtl = null;
  };
}

function radioTarjeta(grupo, valor, titulo, explicacion, marcada) {
  return '<label class="radio-tarjeta" data-valor="' + valor + '" data-marcada="' + (marcada ? '1' : '0') + '">' +
    '<input type="radio" name="' + grupo + '" value="' + valor + '"' + (marcada ? ' checked' : '') + '>' +
    '<span class="circulo" aria-hidden="true"></span>' +
    '<span><span class="titu">' + titulo + '</span>' +
    (explicacion ? '<span class="expl" style="display:block">' + explicacion + '</span>' : '') +
    '</span></label>';
}

/** Vista de una regla: #/ajustes/aviso/nuevo y #/ajustes/aviso/<id>. */
export async function vistaRegla(id, consulta, dep) {
  const vista = document.getElementById('vista');
  const nuevo = id == null;
  const titulo = nuevo ? 'Nuevo aviso' : 'Editar aviso';
  document.title = titulo + ' — ftpstalker';
  const qGet = (k) => {
    if (!consulta) return '';
    if (typeof consulta.get === 'function') return consulta.get(k) || '';
    return consulta[k] || '';
  };
  const srvQ = qGet('srv');
  const srvId = /^\d+$/.test(srvQ) ? parseInt(srvQ, 10) : null;
  const srvOrigen = srvId && ((dep.app && dep.app.servidores) || []).find((s) => s.id === srvId);
  const volver = srvOrigen ? '#/srv/' + srvId : '#/ajustes';
  const migas = '<div class="vista-cab vista-cab--miga">' +
    '<a class="miga" href="' + volver + '">' + dep.ico('flechaIzq', 14) +
    dep.esc(srvOrigen ? srvOrigen.nombre || 'Servidor ' + srvId : 'Ajustes') + '</a>' +
    '</div>';
  const cabecera = migas + '<div class="vista-cab"><h1>' + titulo + '</h1></div>';

  vista.innerHTML = cabecera +
    '<div class="form vista-form avisos-form"><div class="form-tarjeta">Cargando…</div></div>';

  let regla = null;
  if (!nuevo) {
    let est;
    try {
      est = await dep.api('/avisos');
    } catch (e) {
      if (!dep.vigente()) return;
      vista.innerHTML = cabecera + dep.cajaError('No se pudo cargar el aviso: ' + e.message);
      dep.toast(e.message);
      return;
    }
    if (!dep.vigente()) return;
    regla = ((est && est.reglas) || []).find((r) => r.id === id) || null;
    if (!regla) {
      vista.innerHTML = cabecera +
        '<div class="form-tarjeta"><p class="ayuda">Ese aviso no existe.</p>' +
        '<div class="form-acciones"><a class="boton" href="' + volver + '">Volver</a></div></div>';
      return;
    }
  }

  const d = {
    clase: regla && regla.clase === 'averia' ? 'averia' : 'cambios',
    todos: regla ? regla.todos !== false : true,
    servidores: regla && Array.isArray(regla.servidores) ? regla.servidores.slice() : [],
    tipos: regla && Array.isArray(regla.tipos) && regla.tipos.length ? regla.tipos.slice() : ['N', 'B', 'M'],
    incluye: regla && regla.incluye ? regla.incluye : '',
    excluye: regla && regla.excluye ? regla.excluye : '',
    carpeta: regla && regla.carpeta ? regla.carpeta : '',
    minimo: regla && regla.minimo != null ? regla.minimo : 1,
    fallos: regla && regla.fallos != null ? regla.fallos : 2,
    nivel: regla && regla.nivel ? regla.nivel : 'normal',
    nombre: regla && regla.nombre ? regla.nombre : '',
    activa: regla ? regla.activa !== false : true
  };
  if (nuevo) {
    if (srvOrigen) {
      d.todos = false;
      d.servidores = [srvId];
    }
    const tipoQ = qGet('tipo');
    if (tipoQ === 'N' || tipoQ === 'B' || tipoQ === 'M') {
      d.clase = 'cambios';
      d.tipos = [tipoQ];
    }
    const qQ = qGet('q');
    if (qQ) d.incluye = qQ;
  }

  const servidores = (dep.app && dep.app.servidores) || [];
  let casillasServidores = servidores.map((s) => {
    const marcada = d.servidores.includes(s.id);
    return '<label class="casilla"><input type="checkbox" data-srv="' + s.id + '"' +
      (marcada ? ' checked' : '') + '><span>' + dep.esc(s.nombre || ('Servidor ' + s.id)) +
      '</span></label>';
  }).join('');
  if (!servidores.length) {
    casillasServidores = '<div class="ayuda">Todavía no hay servidores.</div>';
  }

  const segmentos = htmlSegmentosNivel(d.nivel);

  vista.innerHTML = cabecera +
    '<form class="form vista-form avisos-form" id="aviso-form" novalidate>' +
    '<div class="form-tarjeta"><h2>Qué vigilar</h2>' +
    '<div class="radio-tarjetas" role="radiogroup" aria-label="Qué vigilar">' +
    radioTarjeta('clase', 'cambios', 'Cambios en los archivos',
      'Aparecen, desaparecen o cambian archivos.', d.clase === 'cambios') +
    radioTarjeta('clase', 'averia', 'Un servidor falla',
      'No se puede conectar o escanear. También se avisa cuando se recupera.', d.clase === 'averia') +
    '</div></div>' +

    '<div class="form-tarjeta"><h2>En qué servidores</h2>' +
    '<div class="radio-tarjetas" role="radiogroup" aria-label="En qué servidores">' +
    radioTarjeta('srv-modo', 'todos', 'Todos',
      'También los que añadas más adelante. No cuentan los que tengan avisos propios o estén silenciados.', d.todos) +
    radioTarjeta('srv-modo', 'solo', 'Solo los que elija', '', !d.todos) +
    '</div>' +
    '<div id="av-srv-lista" class="avisos-srv-lista"' + (d.todos ? ' hidden' : '') + '>' +
    casillasServidores + '</div></div>' +

    '<div class="form-tarjeta" id="av-tarjeta-cambios"' + (d.clase === 'cambios' ? '' : ' hidden') + '>' +
    '<h2>Qué cambios</h2>' +
    htmlCamposCambios(d, dep, 'av') +
    '</div>' +

    '<div class="form-tarjeta" id="av-tarjeta-cuando"' + (d.clase === 'averia' ? '' : ' hidden') + '>' +
    '<h2>Cuándo</h2>' +
    htmlCampoFallos(d.fallos, dep, 'av') +
    '</div>' +

    '<div class="form-tarjeta"><h2>Importancia</h2>' + segmentos +
    '<div class="ayuda">Por dónde y cuándo llega cada importancia se elige en Ajustes, en «Notificaciones».</div>' +
    '</div>' +

    '<div class="form-tarjeta"><h2>Nombre</h2>' +
    '<div class="campo"><label for="av-nombre">Nombre del aviso <span class="terc">(opcional)</span></label>' +
    '<input type="text" id="av-nombre" maxlength="80" autocomplete="off" value="' + dep.esc(d.nombre) + '"></div>' +
    '<div class="ayuda">Si lo dejas en blanco se usará el nombre propuesto.</div></div>' +

    '<div class="form-tarjeta"><h2>Prueba con tu histórico</h2>' +
    '<div id="av-ensayo" class="aviso-ensayo" aria-live="polite">Comprobando con tu histórico…</div></div>' +

    '<div id="form-error" role="alert" hidden></div>' +
    '<div class="form-acciones">' +
    '<button type="submit" class="boton boton--primario" id="av-guardar">' +
    (nuevo ? 'Crear aviso' : 'Guardar cambios') + '</button>' +
    '<a class="boton boton--fantasma" href="' + volver + '">Cancelar</a>' +
    (nuevo ? '' : '<button type="button" class="boton aviso-borrar" id="av-borrar">Borrar</button>') +
    '</div></form>';

  const form = document.getElementById('aviso-form');
  const $ = (cid) => document.getElementById(cid);
  const nombreInput = $('av-nombre');
  const ensayoCaja = $('av-ensayo');

  const leer = () => {
    const claseEl = form.querySelector('input[name="clase"]:checked');
    const modoEl = form.querySelector('input[name="srv-modo"]:checked');
    const clase = claseEl ? claseEl.value : 'cambios';
    const todos = !modoEl || modoEl.value !== 'solo';
    const servs = [];
    form.querySelectorAll('input[data-srv]').forEach((c) => {
      if (c.checked) servs.push(parseInt(c.dataset.srv, 10));
    });
    const campos = leerCamposCambios(form, clase);
    const fallos = clase === 'cambios' ? (d.fallos || 2) : leerCampoEntero(form, 'fallos');
    return {
      clase: clase,
      todos: todos,
      servidores: servs,
      tipos: campos.tipos,
      incluye: campos.incluye,
      excluye: campos.excluye,
      carpeta: campos.carpeta,
      minimo: clase === 'averia' ? 1 : campos.minimo,
      fallos: fallos,
      nivel: campos.nivel,
      nombre: (nombreInput && nombreInput.value.trim()) || '',
      activa: d.activa
    };
  };

  const actualizarVisibilidad = () => {
    const claseEl = form.querySelector('input[name="clase"]:checked');
    const clase = claseEl ? claseEl.value : 'cambios';
    const tCambios = $('av-tarjeta-cambios');
    const tCuando = $('av-tarjeta-cuando');
    if (tCambios) tCambios.hidden = clase !== 'cambios';
    if (tCuando) tCuando.hidden = clase !== 'averia';
    const modoEl = form.querySelector('input[name="srv-modo"]:checked');
    const listaSrv = $('av-srv-lista');
    if (listaSrv) listaSrv.hidden = !modoEl || modoEl.value !== 'solo';
  };

  const decirError = (mensaje) => {
    const caja = $('form-error');
    if (!caja) return;
    caja.innerHTML = mensaje ? dep.cajaError(mensaje) : '';
    caja.hidden = !mensaje;
  };

  const ensayo = crearEnsayo(dep, ensayoCaja, () => {
    const datos = leer();
    datos.nombre = datos.nombre || nombreAutomatico(datos, dep.app);
    return datos;
  }, '/avisos/ensayo');

  const cambio = () => {
    actualizarVisibilidad();
    if (nombreInput) nombreInput.placeholder = nombreAutomatico(leer(), dep.app);
    ensayo.programar();
  };

  enlazarControlesRegla(form, cambio);

  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    decirError('');
    const datos = leer();
    datos.nombre = datos.nombre || nombreAutomatico(datos, dep.app);
    const boton = $('av-guardar');
    if (boton) boton.disabled = true;
    try {
      if (nuevo) await dep.api('/avisos/reglas', 'POST', datos);
      else await dep.api('/avisos/reglas/' + id, 'PUT', datos);
      if (!dep.vigente()) return;
      dep.toast(nuevo ? 'Aviso creado' : 'Aviso guardado', 'ok');
      location.hash = volver;
    } catch (e) {
      if (!dep.vigente()) return;
      decirError(e.message);
      if (boton) boton.disabled = false;
    }
  });

  const botonBorrar = $('av-borrar');
  if (botonBorrar) {
    botonBorrar.addEventListener('click', async () => {
      const nombre = (nombreInput && nombreInput.value.trim()) || d.nombre || 'este aviso';
      const ok = await dep.confirmar('¿Borrar «' + nombre + '»?',
        'El aviso dejará de existir. No hay vuelta atrás.', 'Borrar aviso');
      if (!ok || !dep.vigente()) return;
      botonBorrar.disabled = true;
      try {
        await dep.api('/avisos/reglas/' + id, 'DELETE');
        if (!dep.vigente()) return;
        dep.toast('Aviso borrado', 'ok');
        location.hash = volver;
      } catch (e) {
        if (!dep.vigente()) return;
        decirError(e.message);
        botonBorrar.disabled = false;
      }
    });
  }

  actualizarVisibilidad();
  if (nombreInput) nombreInput.placeholder = nombreAutomatico(leer(), dep.app);
  ensayo.ensayar();
}

/** Vista de los avisos de un servidor: #/ajustes/avisos/<id>. */
export async function vistaAvisosServidor(id, consulta, dep) {
  const vista = document.getElementById('vista');
  const qGet = (k) => {
    if (!consulta) return '';
    if (typeof consulta.get === 'function') return consulta.get(k) || '';
    return consulta[k] || '';
  };
  const desdeFicha = qGet('desde') === 'ficha';
  const volver = desdeFicha ? '#/srv/' + id : '#/ajustes';
  const servidorApp = ((dep.app && dep.app.servidores) || []).find((s) => s.id === id) || null;
  const nombreApp = (servidorApp && servidorApp.nombre) || '';

  const migaHtml = (nombre) =>
    '<div class="vista-cab vista-cab--miga">' +
    '<a class="miga" href="' + volver + '">' + dep.ico('flechaIzq', 14) +
    dep.esc(desdeFicha ? (nombre || 'Servidor ' + id) : 'Ajustes') + '</a></div>';
  const cabeceraHtml = (nombre) =>
    migaHtml(nombre) + '<div class="vista-cab"><h1>' +
    dep.esc('Avisos de ' + nombre) + '</h1></div>';

  document.title = 'Avisos — ftpstalker';
  vista.innerHTML = (desdeFicha && nombreApp
    ? cabeceraHtml(nombreApp)
    : migaHtml(desdeFicha ? ('Servidor ' + id) : 'Ajustes') +
      '<div class="vista-cab"><h1>Avisos</h1></div>') +
    '<div class="form vista-form avisos-form"><div class="form-tarjeta">Cargando…</div></div>';

  let est;
  try {
    est = await dep.api('/avisos');
  } catch (e) {
    if (!dep.vigente()) return;
    vista.innerHTML = migaHtml(desdeFicha ? (nombreApp || ('Servidor ' + id)) : 'Ajustes') +
      dep.cajaError('No se pudo cargar el aviso: ' + e.message);
    dep.toast(e.message);
    return;
  }
  if (!dep.vigente()) return;

  const entrada = ((est && est.servidores) || []).find((s) => s.id === id);
  if (!entrada) {
    vista.innerHTML = migaHtml(desdeFicha ? (nombreApp || ('Servidor ' + id)) : 'Ajustes') +
      '<div class="form"><div class="form-tarjeta"><p class="ayuda">Ese servidor no existe.</p>' +
      '<div class="form-acciones"><a class="boton" href="' + volver + '">Volver</a></div></div></div>';
    return;
  }

  const nombre = entrada.nombre || nombreApp || ('Servidor ' + id);
  document.title = 'Avisos de ' + nombre + ' — ftpstalker';

  const reglas = (est && est.reglas) || [];
  const activas = reglas.filter((r) => r && r.activa);
  const nombran = activas.filter((r) => reglaNombra(r, id));
  const generales = activas.filter((r) => !!r.todos || reglaNombra(r, id));

  const modoIni = qGet('modo') === 'propio' ? 'propio'
    : entrada.modo === 'propio' || entrada.modo === 'silencio' ? entrada.modo : 'general';
  const cRaw = entrada.cambios || {};
  const dCambios = {
    activa: cRaw.activa !== false,
    tipos: Array.isArray(cRaw.tipos) && cRaw.tipos.length ? cRaw.tipos.slice() : ['N', 'B', 'M'],
    incluye: cRaw.incluye || '',
    excluye: cRaw.excluye || '',
    carpeta: cRaw.carpeta || '',
    minimo: cRaw.minimo != null ? cRaw.minimo : 1,
    nivel: cRaw.nivel || 'normal'
  };
  const aRaw = entrada.averia || {};
  const dAveria = {
    activa: aRaw.activa !== false,
    fallos: aRaw.fallos != null ? aRaw.fallos : 2,
    nivel: aRaw.nivel || 'urgent'
  };

  vista.innerHTML = cabeceraHtml(nombre) +
    '<form class="form vista-form avisos-form" id="avs-form" novalidate>' +
    '<div class="form-tarjeta"><h2>Qué avisos sigue</h2>' +
    '<div class="radio-tarjetas" role="radiogroup" aria-label="Qué avisos sigue">' +
    radioTarjeta('modo-avisos-srv', 'general', 'Los generales',
      'Los mismos que los demás servidores.', modoIni === 'general') +
    radioTarjeta('modo-avisos-srv', 'propio', 'Los suyos',
      'Sustituyen a los generales solo en este servidor.', modoIni === 'propio') +
    radioTarjeta('modo-avisos-srv', 'silencio', 'Ninguno',
      'Silenciado: no avisa de nada, tampoco si deja de responder.', modoIni === 'silencio') +
    '</div></div>' +

    '<div class="form-tarjeta" id="avs-tarjeta-generales"' + (modoIni === 'general' ? '' : ' hidden') + '>' +
    '<h2>Avisos que recibe</h2>' +
    htmlListaReglas(generales, dep, 'Ningún aviso general lo incluye.', est && est.servidores) +
    '</div>' +

    '<div id="avs-tarjeta-propio"' + (modoIni === 'propio' ? '' : ' hidden') + '>' +
    '<div class="form-tarjeta" id="avs-tarjeta-cambios">' +
    '<h2>Cambios en los archivos</h2>' +
    '<label class="interruptor">' +
    '<input type="checkbox" data-campo="cambios-activa"' + (dCambios.activa ? ' checked' : '') + '>' +
    '<span class="pista" aria-hidden="true"></span><span>Avisar de los cambios</span>' +
    '</label>' +
    '<div id="avs-campos-cambios"' + (dCambios.activa ? '' : ' hidden') + '>' +
    htmlCamposCambios(dCambios, dep, 'avs') +
    '<div class="campo"><div class="sec">Importancia</div>' +
    htmlSegmentosNivel(dCambios.nivel) + '</div>' +
    '</div></div>' +

    '<div class="form-tarjeta" id="avs-tarjeta-averia">' +
    '<h2>Si el servidor falla</h2>' +
    '<label class="interruptor">' +
    '<input type="checkbox" data-campo="averia-activa"' + (dAveria.activa ? ' checked' : '') + '>' +
    '<span class="pista" aria-hidden="true"></span><span>Avisar si falla</span>' +
    '</label>' +
    '<div id="avs-campos-averia"' + (dAveria.activa ? '' : ' hidden') + '>' +
    htmlCampoFallos(dAveria.fallos, dep, 'avs') +
    '<div class="campo"><div class="sec">Importancia</div>' +
    htmlSegmentosNivel(dAveria.nivel) + '</div>' +
    '</div></div>' +

    (nombran.length
      ? '<div class="form-tarjeta"><h2>También recibe</h2>' +
        htmlListaReglas(nombran, dep, '', est && est.servidores) + '</div>'
      : '') +
    '</div>' +

    '<div class="form-tarjeta" id="avs-tarjeta-ensayo"' + (modoIni === 'silencio' ? ' hidden' : '') + '>' +
    '<h2>Prueba con tu histórico</h2>' +
    '<div id="avs-ensayo" class="aviso-ensayo" aria-live="polite">Comprobando con tu histórico…</div>' +
    '</div>' +

    '<div id="form-error" role="alert" hidden></div>' +
    '<div class="form-acciones">' +
    '<button type="submit" class="boton boton--primario" id="avs-guardar">Guardar cambios</button>' +
    '<a class="boton boton--fantasma" href="' + volver + '">Cancelar</a>' +
    '</div></form>';

  const form = document.getElementById('avs-form');
  const $ = (cid) => document.getElementById(cid);
  const tarjetaCambios = $('avs-tarjeta-cambios');
  const tarjetaAveria = $('avs-tarjeta-averia');
  const ensayoCaja = $('avs-ensayo');

  const leerModo = () => {
    const el = form.querySelector('input[name="modo-avisos-srv"]:checked');
    return el ? el.value : 'general';
  };

  const leer = () => {
    const modo = leerModo();
    if (modo !== 'propio') return { modo: modo };
    const chkC = tarjetaCambios
      ? tarjetaCambios.querySelector('[data-campo="cambios-activa"]') : null;
    const chkA = tarjetaAveria
      ? tarjetaAveria.querySelector('[data-campo="averia-activa"]') : null;
    // apagado, solo viaja el interruptor: sus campos no se ven y el servidor conserva los guardados
    return {
      modo: 'propio',
      cambios: chkC && chkC.checked
        ? Object.assign({ activa: true }, leerCamposCambios(tarjetaCambios, 'cambios'))
        : { activa: false },
      averia: chkA && chkA.checked
        ? Object.assign({ activa: true }, leerCamposAveria(tarjetaAveria))
        : { activa: false }
    };
  };

  const actualizarVisibilidad = () => {
    const modo = leerModo();
    const tg = $('avs-tarjeta-generales');
    const tp = $('avs-tarjeta-propio');
    const te = $('avs-tarjeta-ensayo');
    if (tg) tg.hidden = modo !== 'general';
    if (tp) tp.hidden = modo !== 'propio';
    if (te) te.hidden = modo === 'silencio';
    const chkC = tarjetaCambios
      ? tarjetaCambios.querySelector('[data-campo="cambios-activa"]') : null;
    const camposC = $('avs-campos-cambios');
    if (camposC) camposC.hidden = !(chkC && chkC.checked);
    const chkA = tarjetaAveria
      ? tarjetaAveria.querySelector('[data-campo="averia-activa"]') : null;
    const camposA = $('avs-campos-averia');
    if (camposA) camposA.hidden = !(chkA && chkA.checked);
  };

  const decirError = (mensaje) => {
    const caja = $('form-error');
    if (!caja) return;
    caja.innerHTML = mensaje ? dep.cajaError(mensaje) : '';
    caja.hidden = !mensaje;
  };

  const ensayo = crearEnsayo(dep, ensayoCaja, () => {
    if (leerModo() === 'silencio') return null;
    return leer();
  }, '/avisos/servidores/' + id + '/ensayo');

  const cambio = () => {
    actualizarVisibilidad();
    ensayo.programar();
  };

  enlazarControlesRegla(form, cambio);

  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    decirError('');
    const datos = leer();
    const boton = $('avs-guardar');
    if (boton) boton.disabled = true;
    try {
      const r = await dep.api('/avisos/servidores/' + id, 'PUT', datos);
      if (!dep.vigente()) return;
      const modoFinal = (r && r.servidor && r.servidor.modo) || datos.modo;
      fijarModoEnApp(dep, id, modoFinal);
      dep.toast('Avisos guardados', 'ok');
      location.hash = volver;
    } catch (e) {
      if (!dep.vigente()) return;
      decirError(e.message);
      if (boton) boton.disabled = false;
    }
  });

  actualizarVisibilidad();
  if (leerModo() !== 'silencio') ensayo.ensayar();
}
