'use strict';
/* Liberar espacio: elegir, confirmar, ver cómo se vacía. */
const PLAZOS = [[1, 'Más de 1 mes'], [6, 'Más de 6 meses'], [12, 'Más de 1 año'], [24, 'Más de 2 años'], [0, 'Antes de una fecha'], [-1, 'Todo']];
const PESOS = [[0, 'Cualquiera'], [1, 'Más de 1 MB'], [5, 'Más de 5 MB'], [10, 'Más de 10 MB']];
const DEPOSITO = '<div class="envase" id="envase" tabindex="0" role="img"><div class="tanque"><div class="liquido libera" id="n-libera"></div><div class="liquido queda" id="n-queda"></div></div></div>';
const cuenta = texto => { $('envase').dataset.tip = texto; $('envase').setAttribute('aria-label', texto); };
const porciento = (parte, todo) => todo ? Math.min(100, Math.round(parte / todo * 100)) : 0;

// deja sitio arriba y abajo para que la onda se vea también lleno o casi vacío
const altura = parte => parte > 0 ? 6 + Math.min(1, parte) * 86 + '%' : '0';
function niveles(queda, libera, total) {
  $('n-libera').style.height = altura(total ? (queda + libera) / total : 0);
  $('n-queda').style.height = altura(total ? queda / total : 0);
}

const segundos = d => d.getTime() / 1000;
function antesDe(f) {
  if (f.meses > 0) { const d = new Date(); d.setMonth(d.getMonth() - f.meses); return segundos(d); }
  return f.fecha ? segundos(new Date(f.fecha + 'T00:00:00')) : null;
}

let liberando = null; // lo elegido, para no perderlo al volver

async function liberarEspacio(id) {
  datos = await api.inicio();
  const b = datos.buzones.find(x => x.id === id);
  if (!b) return inicio();
  const plan = await api.liberar_plan(id);
  if (plan.error) { await ficha(id); const e = $('e-' + id); if (e) error(e, plan.error); return; }
  if (!liberando || liberando.id !== id) {
    liberando = {id, meses: 12, fecha: '', leidos: false, estrella: b.proteger !== false, peso: 0,
      marcadas: new Set(plan.carpetas.filter(c => !c.borradores).map(c => c.dir))};
  }
  const f = liberando;
  f.estrella = b.proteger !== false;
  const total = plan.carpetas.reduce((s, c) => s + c.correos.reduce((t, m) => t + m[1], 0), 0);
  const chips = (nombre, opciones, valor) => opciones.map(([v, t]) =>
    `<label class="chip"><input type="radio" name="${nombre}" value="${v}" ${v === valor ? 'checked' : ''}><span>${t}</span></label>`).join('');

  pinta(`${VOLVER}<h1>Liberar <em>espacio</em></h1>${quien(plan.correo)}
    <div class="dos">
      <div class="tarjeta resumen">${DEPOSITO}
        <p class="cifra" id="gana"></p><p class="quieta">vas a liberar</p>
        <ul class="leyenda">
          <li><span><i class="c-queda"></i>Se queda</span><b id="l-queda"></b></li>
          <li><span><i class="c-libera"></i>Se libera</span><b id="l-libera"></b></li>
          <li id="l-despues" hidden><span><i class="c-libre"></i>Libre después</span><b id="l-libre"></b></li>
        </ul>
        <button class="btn naranja ancho" id="seguir"></button>
        <p class="pie"><button class="enlace" type="button" id="muestra" data-tip="Los cien más grandes de los que se van">Ver qué se borra</button></p>
      </div>
      <form class="tarjeta" id="filtros">
        <fieldset class="chips"><legend>¿Qué borramos del servidor?</legend>${chips('meses', PLAZOS, f.meses)}</fieldset>
        <label class="campo" id="c-fecha">Borrar lo anterior a<input type="date" id="fecha" value="${esc(f.fecha)}"></label>
        <div class="cabecera"><b>Carpetas</b><button type="button" class="enlace" id="todas"></button></div>
        <ul class="filas">${arbolArchivo(plan.carpetas,(c, i) => `<li><label class="check">
          <input type="checkbox" data-i="${i}" ${f.marcadas.has(c.dir) ? 'checked' : ''}><span>${esc(c.nombre)}</span><small id="n-${i}"></small></label>
          <span class="barrita"><span id="b-${i}"></span></span></li>`).html}</ul>
        <details ${f.leidos || f.peso || !f.estrella ? 'open' : ''}><summary class="enlace">Más filtros</summary>
          <label class="check"><input type="checkbox" id="leidos" ${f.leidos ? 'checked' : ''}> Solo los leídos</label>
          <label class="check"><input type="checkbox" id="estrella" disabled ${f.estrella ? 'checked' : ''}> Conservar destacados (se cambia en Ajustes del buzón)</label>
          <fieldset class="chips"><legend>Tamaño</legend>${chips('peso', PESOS, f.peso)}</fieldset>
        </details>
      </form>
    </div>`);
  app.querySelector('.pantalla').classList.add('ancha');

  let elegidos = {n: 0, bytes: 0, carpetas: 0};
  const pasa = (m, corte) => (!f.leidos || m[2]) && !(f.estrella && m[3]) && m[1] >= f.peso * 1e6
    && (f.meses === -1 || (corte !== null && m[0] !== null && m[0] < corte));
  const calcula = () => {
    const corte = antesDe(f), por = plan.carpetas.map(c => c.correos.filter(m => pasa(m, corte)));
    const pesos = por.map(v => v.reduce((s, m) => s + m[1], 0)), mayor = Math.max(1, ...pesos);
    elegidos = {n: 0, bytes: 0, carpetas: 0};
    por.forEach((v, i) => {
      $('n-' + i).textContent = `${miles(v.length)} · ${v.length ? tamano(pesos[i]) : '0 MB'}`;
      const marcada = f.marcadas.has(plan.carpetas[i].dir);
      $('b-' + i).style.width = marcada ? pesos[i] / mayor * 100 + '%' : '0';
      $('n-' + i).closest('li').dataset.tip = `Se van ${porciento(v.length, plan.carpetas[i].correos.length)} de cada 100 correos de ${plan.carpetas[i].nombre}`;
      if (marcada && v.length) { elegidos.n += v.length; elegidos.bytes += pesos[i]; elegidos.carpetas++; }
    });
    const gana = elegidos.n ? tamano(elegidos.bytes) : '0 MB';
    const [usado, limite] = plan.cuota || [total, total];
    const queda = Math.max(0, usado - elegidos.bytes);
    niveles(queda, Math.min(elegidos.bytes, usado), limite);
    $('gana').textContent = $('l-libera').textContent = gana;
    cuenta(elegidos.n ? `Liberas el ${porciento(elegidos.bytes, usado)} % · ${plural(elegidos.n, 'correo', 'correos')}` : 'Con estos filtros no se libera nada');
    $('l-queda').textContent = queda ? tamano(queda) : '0 MB';
    $('l-despues').hidden = !plan.cuota;
    if (plan.cuota) $('l-libre').textContent = tamano(Math.max(0, limite - queda));
    $('seguir').disabled = !elegidos.n;
    $('seguir').textContent = elegidos.n ? `Continuar con ${plural(elegidos.n, 'correo', 'correos')}` : 'Nada con estos filtros';
    $('muestra').hidden = !elegidos.n;
    $('c-fecha').hidden = f.meses !== 0;
    $('todas').textContent = f.marcadas.size === plan.carpetas.length ? 'Desmarcar todas' : 'Marcar todas';
  };
  const elegido = () => ({todos: f.meses === -1, antes: antesDe(f), carpetas: [...f.marcadas],
    solo_leidos: f.leidos, conservar_destacados: f.estrella, minimo: f.peso * 1e6});

  $('filtros').onsubmit = e => e.preventDefault();
  $('filtros').oninput = e => {
    const c = e.target;
    if (c.name === 'meses') f.meses = +c.value;
    else if (c.name === 'peso') f.peso = +c.value;
    else if (c.id === 'fecha') f.fecha = c.value;
    else if (c.id === 'leidos') f.leidos = c.checked;
    else if (c.id === 'estrella') f.estrella = c.checked;
    else if (c.dataset.i) c.checked ? f.marcadas.add(plan.carpetas[c.dataset.i].dir) : f.marcadas.delete(plan.carpetas[c.dataset.i].dir);
    calcula();
  };
  $('todas').onclick = () => {
    const todas = f.marcadas.size !== plan.carpetas.length;
    f.marcadas = new Set(todas ? plan.carpetas.map(c => c.dir) : []);
    app.querySelectorAll('.filas input').forEach(c => { c.checked = todas; });
    calcula();
  };
  $('muestra').onclick = async () => {
    const r = await api.liberar_muestra(id, elegido());
    if (r.error) return;
    $('m-cuantos').textContent = r.total > r.correos.length ? `Los ${r.correos.length} más grandes de ${miles(r.total)}.` : plural(r.total, 'correo', 'correos') + ', los más grandes primero.';
    $('m-lista').innerHTML = r.correos.map(m => `<li><div><b>${esc(m.de || '(sin remitente)')}</b><span>${esc(m.asunto || '(sin asunto)')}</span>
      <small>${m.fecha ? esc(new Date(m.fecha * 1000).toLocaleDateString('es-ES')) + ' · ' : ''}${tamano(m.bytes)}</small></div></li>`).join('');
    $('dlg-muestra').showModal();
  };
  $('seguir').onclick = () => confirmar(b, plan, elegido(), elegidos, f.meses === -1 && f.marcadas.size === plan.carpetas.length && !f.leidos && !f.peso);
  calcula();
}

/* Borrar exige insistir: mantener pulsado, o cuatro clics seguidos. Uno solo se deshace. */
function insistir(d, boton, pista, hecho) {
  pista.textContent = '';
  let lleno = 0, pulsado = 0, ultimo = 0, antes = performance.now(), cuadro = 0;
  const pinta = () => boton.style.setProperty('--lleno', Math.min(1, lleno) * 100 + '%');
  const sube = v => {
    lleno += v;
    ultimo = performance.now();
    pinta();
    if (lleno >= 1 && d.open) { cancelAnimationFrame(cuadro); d.close(); hecho(); }
  };
  const late = t => {
    const paso = (t - antes) / 1000;
    antes = t;
    if (!d.open) return;
    if (pulsado && t - pulsado > 200) sube(paso / 1.6);         // mantenido
    else if (!pulsado && lleno && t - ultimo > 500) { lleno = Math.max(0, lleno - paso / 2); pinta(); }
    if (d.open) cuadro = requestAnimationFrame(late);
  };
  const apretar = () => { pulsado = pulsado || performance.now(); };
  const soltar = () => {
    if (!pulsado) return;
    const corto = performance.now() - pulsado <= 200;
    pulsado = 0;
    ultimo = performance.now();
    pista.textContent = 'Mantenlo pulsado o haz varios clics seguidos.';
    if (corto) sube(.3);
  };
  boton.onpointerdown = e => { if (e.button === 0) apretar(); };
  boton.onpointerup = soltar;
  boton.onpointerleave = boton.onpointercancel = boton.onblur = () => { pulsado = 0; };
  boton.onkeydown = e => { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); if (!e.repeat) apretar(); } };
  boton.onkeyup = e => { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); soltar(); } };
  boton.onclick = e => { if (e.detail === 0) sube(.3); };  // lectores de pantalla y control por voz
  boton.oncontextmenu = e => e.preventDefault();
  d.onclose = () => { cancelAnimationFrame(cuadro); pulsado = 0; };
  pinta();
  d.showModal();
  d.querySelector('[data-cerrar]').focus();
  cuadro = requestAnimationFrame(late);
}

// lo que se borra o se quita en este ordenador, con el mismo gesto de insistir
function preguntaBorrar(titulo, texto, boton, {nota = ''}, hecho) {
  $('q-titulo').textContent = titulo;
  $('q-texto').textContent = texto;
  $('q-boton').textContent = boton;
  $('q-nota').textContent = nota;
  $('q-nota').hidden = !nota;
  insistir($('dlg-copia'), $('q-boton'), $('q-pista'), hecho);
}

function confirmar(b, plan, filtro, elegidos, entero) {
  const d = $('dlg-borrar'), boton = $('mantener');
  $('b-titulo').textContent = entero ? `¿Vaciar el buzón entero de ${plan.correo}?`
    : `¿Borrar ${plural(elegidos.n, 'correo', 'correos')} de ${plan.correo}?`;
  $('b-texto').textContent = `${plural(elegidos.n, 'correo', 'correos')}, ${tamano(elegidos.bytes)} en ${plural(elegidos.carpetas, 'carpeta', 'carpetas')}. También desaparecerán del móvil, Outlook y el webmail.`;
  const ahora = async () => {
    let r = await api.liberar(b.id, filtro);
    if (r.falta_clave) {
      const clave = await preguntar('Contraseña', `Escribe la de ${b.correo}.`, 'Seguir', true);
      if (!clave) return;
      r = await api.liberar(b.id, filtro, clave);
    }
    if (r.error) { await ficha(b.id); const e = $('e-' + b.id); if (e) error(e, r.error); return; }
    liberando = null;
    trabajo();
  };
  insistir(d, boton, $('b-pista'), ahora);
}

async function trabajoLiberar(t0) {
  pinta(`<h1 id="titulo">Antes de borrar, <em>copiamos</em></h1>${quien(t0.correo)}
    <div class="tarjeta centrada">${DEPOSITO}
      <p class="cifra" id="hechos">…</p><p class="quieta" id="pie-cifra">comprobando la copia</p>
      <p class="haciendo" id="haciendo" aria-live="polite">Preparando…</p>
      <div class="fila centro"><button class="btn claro" id="parar">Parar</button></div></div>`);
  $('lado').inert = true;
  niveles(1, 0, 1);
  cuenta('Comprobando la copia antes de borrar');
  $('parar').onclick = async () => {
    if (await preguntar('¿Paramos?', 'Lo que ya se ha borrado está en tu copia. El resto se queda en el servidor.', 'Parar', false, 'Seguir')) {
      await api.cancelar();
      if ($('parar')) { $('parar').disabled = true; $('parar').textContent = 'Parando…'; }
    }
  };
  const mira = async () => {
    const t = await api.estado_trabajo();
    if (!$('pie-cifra')) return;
    if (!t.activo) { if ($('dlg-pregunta').open) $('dlg-pregunta').close('no'); return resultadoLiberar(t); }
    const nombre = (t.carpeta || '').replace(/^INBOX$/i, 'Entrada').replace(/^INBOX[./]/i, '');
    if (t.fase === 'borrado') {
      $('titulo').innerHTML = 'Liberando <em>espacio</em>';
      $('hechos').textContent = t.bytes ? tamano(t.bytes) : '0 MB';
      $('pie-cifra').textContent = 'liberados';
      $('haciendo').textContent = t.total ? `${miles(t.hechos)} de ${miles(t.total)} · ${nombre}` : 'Comprobando uno a uno…';
      niveles(1 - (t.total ? t.hechos / t.total : 0), 0, 1);
      if (t.total) cuenta(`${porciento(t.hechos, t.total)} % · quedan ${miles(t.total - t.hechos)}`);
    } else {
      $('haciendo').textContent = t.comprobando ? 'Comprobando que está todo…' : nombre ? `Guardando ${nombre}` : 'Preparando…';
    }
    sondeo = setTimeout(mira, 300);
  };
  mira();
}

function resultadoLiberar(t) {
  const r = t.resultado, algo = r.borrados > 0, problemas = r.problemas || [], revisar = algo || r.incierto;
  const titulo = algo ? `Has liberado <em>${tamano(r.bytes)}</em>` : r.incierto ? 'Hay que <em>revisarlo</em>' : r.estado === 'cancelada' ? 'No se ha borrado <em>nada</em>' : 'No se ha podido <em>liberar</em>';
  pinta(`<h1>${titulo}</h1>${quien(t.correo)}
    ${algo ? `<div class="firma hecha" aria-hidden="true"></div><p class="sub">${plural(r.borrados, 'correo borrado del servidor, y está', 'correos borrados del servidor, y todos están')} en tu copia.</p>` : ''}
    ${r.cuota ? `<p class="sub">Buzón al ${Math.round(r.cuota[0] / r.cuota[1] * 100)} %.</p>` : ''}
    ${r.dudosos ? `<p class="nota">${plural(r.dudosos, 'correo se ha quedado', 'correos se han quedado')} en el servidor por prudencia: no cuadraba con la copia.</p>` : ''}
    ${problemas.length ? `<div class="tarjeta">${lista(problemas.map(esc))}</div>` : ''}
    <div class="fila centro"><button class="btn" data-ficha="${t.id}">Ver el buzón</button><button class="btn claro" data-accion="inicio">Ir a Inicio</button>
      ${revisar ? `<button class="btn claro" id="devolver-ya">Recuperarlos</button>` : ''}</div>
    <p class="error" hidden id="fallo" role="alert"></p>`);
  if (revisar) $('devolver-ya').onclick = async () => {
    if (!await preguntar('¿Los recuperamos?', 'Vuelven a su carpeta en el servidor y ocupan otra vez el mismo espacio.', 'Recuperar')) return;
    intento = {devolver: t.id};
    const res = await api.devolver(t.id);
    if (res.error) return error($('fallo'), res.error);
    trabajo();
  };
}
