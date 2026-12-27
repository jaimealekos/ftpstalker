/* Animación del logo: una comparación completa en dos segundos y medio.

   El dibujo son dos fotos del servidor, la de antes y la de ahora, sin su
   cruce. La animación hace lo mismo que el programa:

   1. Las fotos se deslizan hasta coincidir. Lo que tienen en común se anula,
      así que los brazos de las dos adelgazan hasta desaparecer y en el hueco
      asoman sus nueve ficheros.
   2. Una pasada en diagonal los revisa: los iguales se apagan y los que han
      cambiado crecen. Durante un instante solo se ve lo que importa.
   3. La foto de ahora se lleva los cambios y las dos vuelven a su sitio.

   Todo se calcula en unidades del dibujo (viewBox "1 1 14 14") y se escribe en
   un único <path>: sirve igual a cualquier tamaño y hereda el color. */

const LADO = 9;          // lado de cada foto
const SEPARACION = 5;    // distancia en reposo entre las dos, en cada eje
const AIRE = 1;          // blanco que separa una foto de la otra
const CENTRO = 8;        // centro del dibujo: ahí coinciden
const PUNTO = 1.05;      // fichero aún sin revisar
const HALLAZGO = 2.5;    // fichero que ha cambiado

/* Los cambiados están en la columna derecha o la fila de abajo a propósito:
   es la parte de la foto de ahora que se ve en reposo, y al volver los tapa sin
   que haya que hacerlos desaparecer. */
const CAMBIADOS = new Set(['2,0', '1,2']);

const T_JUNTAR = 900;
const T_REVISAR = 980;
const PASO_REVISAR = 95;   // retraso entre diagonales
const DURA_REVISAR = 420;
const T_SEPARAR = 1880;
export const DURACION = 2800;

const tramo = (t, inicio, dura) => Math.min(1, Math.max(0, (t - inicio) / dura));
const suave = (x) => (x < .5 ? 4 * x ** 3 : 1 - (2 - 2 * x) ** 3 / 2);
// se pasa un poco del final y vuelve; `s` es cuánto
const rebote = (x, s) => 1 + (s + 1) * (x - 1) ** 3 + s * (x - 1) ** 2;

function separacion(t) {
  if (t >= T_SEPARAR) {
    // el exponente retrasa el arranque: sin él las fotos saldrían de golpe
    return SEPARACION * rebote(tramo(t, T_SEPARAR, DURACION - T_SEPARAR) ** 1.8, 1.1);
  }
  // toma impulso hacia fuera antes de cerrarse
  const impulso = .35 * Math.sin(Math.PI * tramo(t, 0, 260));
  return SEPARACION * (1 - suave(tramo(t, 120, T_JUNTAR - 120))) + impulso;
}

function ladoFichero(col, fila, t) {
  // asoman del centro hacia fuera, según se abre el hueco que comparten
  const anillo = Math.abs(col - 1) + Math.abs(fila - 1);
  const punto = PUNTO * rebote(tramo(t, 520 + anillo * 110, 260), 1.7);
  const x = tramo(t, T_REVISAR + (col + fila) * PASO_REVISAR, DURA_REVISAR);
  if (CAMBIADOS.has(col + ',' + fila)) return punto + (HALLAZGO - PUNTO) * rebote(x, 2.2);
  // el igual da un respingo cuando la pasada lo toca y se apaga
  return punto * (1 - suave(x) + .45 * Math.sin(Math.PI * Math.min(1, x * 2)));
}

const n = (v) => +v.toFixed(3);

function cuadrado(cx, cy, lado) {
  return `M${n(cx - lado / 2)} ${n(cy - lado / 2)}h${n(lado)}v${n(lado)}h${n(-lado)}Z`;
}

/** Trazado (atributo `d`) del logo en el milisegundo `t` de la animación. */
export function fotograma(t) {
  const d = separacion(t);
  const antes = CENTRO - LADO / 2 - d / 2;
  const ahora = antes + d;
  const brazo = d - AIRE;
  let trazo = '';
  if (brazo > 0) {
    const resto = n(LADO - brazo), l = LADO, b = n(brazo), a = n(antes), f = n(ahora + LADO);
    trazo += `M${a} ${a}h${l}v${b}h${-resto}v${resto}h${-b}Z`;
    trazo += `M${f} ${f}h${-l}v${-b}h${resto}v${-resto}h${b}Z`;
  }
  if (t <= 0 || t >= DURACION) return trazo;
  for (let fila = 0; fila < 3; fila++) {
    for (let col = 0; col < 3; col++) {
      const lado = ladoFichero(col, fila, t);
      if (lado > .02) trazo += cuadrado(ahora + 1.5 + col * 3, ahora + 1.5 + fila * 3, lado);
    }
  }
  return trazo;
}

/** Anima `trazo` (el <path> del dibujo) cada vez que el ratón entra en `zona`.
    La pasada siempre termina, aunque el ratón salga: cortarla a medias dejaría
    el logo dando un salto. */
export function animarLogo(zona, trazo) {
  const quieto = window.matchMedia('(prefers-reduced-motion: reduce)');
  let enMarcha = false;
  zona.addEventListener('pointerenter', (e) => {
    // en táctil no hay «pasar por encima»: el toque ya es la navegación
    if (enMarcha || e.pointerType === 'touch' || quieto.matches) return;
    enMarcha = true;
    let inicio = null;
    const paso = (ahora) => {
      if (inicio === null) inicio = ahora;
      const t = ahora - inicio;
      trazo.setAttribute('d', fotograma(t));
      if (t < DURACION) requestAnimationFrame(paso);
      else enMarcha = false;
    };
    requestAnimationFrame(paso);
  });
}
