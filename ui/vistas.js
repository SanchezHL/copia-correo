'use strict';
/* La interfaz: menú, ayudas, inicio, buzones, ficha, actividad, ajustes y ayuda. */

const lado = $('lado'), tip = $('tip');
const PROBLEMA_CLAVE = 'El servidor no acepta la contraseña';
const nada = texto => `<p class="quieta">${texto}</p>`;
const pesa = b => b ? tamano(b) : '0 MB';
const estaBien = b => !!(b.ultima && b.ultima.estado === 'bien' && !b.atrasado && !b.falta);

/* ---- Ayudas al pasar el cursor: una sola ventanita, nunca dos a la vez ---- */
const AYUDAS = {
  'Copiar ahora': 'Hace la copia en este momento', 'Terminar copia': 'Baja lo que falta y comprueba la copia',
  'Crear copia': 'Prueba la cuenta y hace la primera copia', 'Copiar todos ahora': 'Copia todos los buzones, uno detrás de otro',
  'Arreglar': 'Abre el buzón para corregirlo', 'Recuperar': 'Devuelve correos al buzón, sin duplicar',
  'Probar conexión': 'Comprueba servidor y contraseña sin copiar nada', 'Ver correos': 'Busca en los correos de este buzón',
  'Revisar toda la copia': 'Comprueba que los archivos guardados se pueden abrir', 'Revisión rápida (25 correos)': 'Abre 25 correos al azar para ver que están bien', 'Abrir carpeta': 'Enseña los archivos en el Explorador',
  'Liberar espacio': 'Borra correo antiguo del servidor, después de copiarlo', 'Repetir cada semana': 'Se copiará sola cada lunes',
  'Quitar del programa': 'Deja de copiarlo. No borra nada del servidor', 'Copiar datos técnicos': 'Sin contraseñas'
};

function ayudas(raiz) {
  for (const b of raiz.querySelectorAll('button:not([data-tip]):not([data-nombre])')) {
    const t = AYUDAS[b.textContent.trim()];
    if (t) b.dataset.tip = t;
  }
}

let conAyuda = null;
function esconde() { tip.hidden = true; conAyuda = null; }
function muestra(e) {
  const x = e.target.closest && e.target.closest('[data-tip], #lado [data-nombre]');
  const texto = x && (x.dataset.tip || (document.body.classList.contains('iconos') ? x.dataset.nombre : ''));
  if (!texto) return esconde();
  conAyuda = x;
  (x.closest('dialog') || document.body).append(tip);
  tip.textContent = texto;
  tip.hidden = false;
  const r = x.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight, menu = !!x.closest('#lado');
  tip.style.left = (menu ? r.right + 8 : Math.max(8, Math.min(innerWidth - w - 8, r.left + r.width / 2 - w / 2))) + 'px';
  tip.style.top = (menu ? r.top + r.height / 2 - h / 2 : r.top - h - 8 < 8 ? r.bottom + 8 : r.top - h - 8) + 'px';
}
document.addEventListener('mouseover', muestra);
document.addEventListener('focusin', muestra);
document.addEventListener('mouseout', e => { if (conAyuda && !conAyuda.contains(e.relatedTarget)) esconde(); });
document.addEventListener('focusout', esconde);
$('app').addEventListener('scroll', esconde);
new MutationObserver(() => {
  if (conAyuda && !conAyuda.isConnected) esconde();
  ayudas(document.body);
}).observe(document.body, {subtree: true, childList: true});

/* ---- Menú, tema y secciones ---- */
const oscuro = matchMedia('(prefers-color-scheme: dark)');
let preferencias = {menu: 'iconos', tema: 'sistema', ocultos: []};

function aplica() {
  const b = document.body, abierto = preferencias.menu === 'completo';
  b.classList.toggle('abierto', abierto);
  b.classList.toggle('iconos', !abierto);
  b.classList.toggle('oscuro', ['oscuro', 'azul'].includes(preferencias.tema) || (preferencias.tema === 'sistema' && oscuro.matches));
  b.classList.toggle('azul', preferencias.tema === 'azul'); // oscuro con los colores de la marca
  $('pliega').setAttribute('aria-expanded', abierto);
  $('pliega').dataset.nombre = abierto ? 'Plegar el menú' : 'Desplegar el menú';
}
oscuro.addEventListener('change', aplica);

function seccion(nombre) {
  for (const b of lado.querySelectorAll('[data-ir]')) {
    if (b.dataset.ir === nombre) b.setAttribute('aria-current', 'page');
    else b.removeAttribute('aria-current');
  }
}

async function carga() {
  datos = await api.inicio();
  Object.assign(preferencias, datos.preferencias);
  aplica();
  lado.querySelector('[data-ir=inicio]').hidden = !datos.buzones.length;
  $('version').textContent = datos.version ? ' · v' + datos.version : '';
  return datos;
}

const guardaPreferencias = cambios => { Object.assign(preferencias, cambios); aplica(); return api.preferir(cambios); };

let vuelta = {vista: 'inicio'}; // adonde lleva «Volver»
function ir(vista, id) {
  if (vista === 'ficha') return ficha(id);
  if (vista === 'explorar') return explorar(id);
  return ({importar: () => importarCorreo(), inicio, buzones, nuevo: () => nuevo(), buscar, recuperar, actividad, ajustes: ajustesPrograma, ayuda}[vista] || inicio)();
}
const volver = () => ir(vuelta.vista, vuelta.id);

const titulo = (t, extra = '', explica = '') => `<div class="titulo"><h1>${t}</h1>${extra}${explica && `<p class="explica">${explica}</p>`}</div>`;

const dibujo = trazos => `<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${trazos}</svg>`;
const DIBUJOS = {
  suyo: '<path d="M4 6h16v12H4Z"/><path d="m4 7 8 6 8-6"/>',
  otra: '<path d="M3 7h11v10H3Z"/><path d="m3 8 5.500 4L14 8M17 9l4 3-4 3M21 12h-6"/>',
  archivo: '<path d="M6 3h8l4 4v14H6Z"/><path d="M14 3v4h4M12 11v6m-3-3 3 3 3-3"/>',
  varias: '<path d="M7 9h13v10H7Z"/><path d="m7 10 6.500 4.500L20 10M4 15V5h13"/>',
  mudanza: '<path d="M4 8h14l-3-3M20 16H6l3 3"/>',
  carpeta: '<path d="M3 6h6l2 2h10v11H3Z"/>',
};
// fichas a lo ancho: un dibujo, qué es y para qué sirve
const opcion = (atributos, icono, nombre, explica) => `<button type="button" ${atributos}>${dibujo(DIBUJOS[icono])}<span><b>${nombre}</b><small>${explica}</small></span><i aria-hidden="true">›</i></button>`;

// un refresco solo, mientras se copia: no mueve la pantalla ni quita lo que se está mirando
function refresca(vista) {
  const otra = () => {
    if (document.querySelector('dialog[open]') || conAyuda || app.querySelector('input:focus, input:checked[data-marca]')) sondeo = setTimeout(otra, 4000);
    else vista(true);
  };
  if (datos.buzones.some(b => b.copiando)) sondeo = setTimeout(otra, 4000);
}

/* ---- Lo que hay pendiente de cada buzón ---- */
// lo que está mal; null si está bien o copiándose
function problema(b) {
  const u = b.ultima;
  if (b.copiando || b.archivado) return null;
  if (b.alerta) return {que: b.alerta.texto, corto: 'Aviso', boton: 'Revisar', detalle: 'Ábrelo, compruébalo y pulsa «Entendido».'};
  if (b.ensayo && b.ensayo.fallos) return {que: `La revisión encontró ${plural(b.ensayo.fallos, 'correo dañado', 'correos dañados')}`,
    corto: 'Dañada', boton: 'Copiar ahora', copia: true};
  if (estaBien(b)) return null;
  if (b.falta) return {que: 'No encontramos la carpeta de la copia', corto: 'Sin carpeta', boton: 'Arreglar',
    detalle: 'Conecta el disco donde la guardaste y vuelve a probar.'};
  if (u && u.clave_mal) return {que: PROBLEMA_CLAVE, corto: 'Contraseña', boton: 'Arreglar', detalle: (u.problemas || [])[0]};
  if (!u) return {que: 'Todavía sin copia', corto: 'Sin copia', boton: 'Crear copia', copia: true};
  if (u.estado !== 'bien') return {que: (u.problemas || [])[0] || 'La copia se quedó a medias', corto: 'Incompleta',
    boton: 'Terminar copia', copia: true, detalle: (u.problemas || []).join('\n')};
  return {que: 'Hace demasiado que no se copia', corto: 'Atrasada', boton: 'Copiar ahora', copia: true};
}

const lleno = b => b.cuota && b.cuota[1] ? Math.round(b.cuota[0] / b.cuota[1] * 100) : null;
const detalle = (b, p) => [p.detalle || p.que, `Última copia correcta: ${fecha(b.ultima_correcta)}`].join('\n');

function etiquetas(b) {
  const p = problema(b), e = (clase, texto, ayuda) => `<span class="etiqueta ${clase}"${ayuda ? ` data-tip="${esc(ayuda)}" tabindex="0"` : ''}>${esc(texto)}</span>`;
  const repetida = datos.buzones.filter(x => x.correo === b.correo).length > 1;
  return `<div class="etiquetas">${p ? e('mal', p.corto, detalle(b, p)) : ''}${b.archivado ? e('', 'Archivado') : ''}${(b.etiquetas || []).map(chip).join('')}${e('', b.proveedor || b.servidor, b.servidor)}
    ${lleno(b) > 75 ? e('aviso-e', `Lleno ${lleno(b)}%`) : ''}${repetida ? e('aviso-e', 'En 2 servidores') : ''}${b.repetir === 'no' && !b.archivado && !preferencias.ocultos.includes(b.id + ':repite') ? e('aviso-e', 'No se repite') : ''}</div>`;
}

const barra = p => p == null ? '<span></span>' : `<div class="espacio ${p > 75 ? 'lleno' : ''}" data-tip="Buzón ${p}% lleno"><i style="width:${Math.min(100, p)}%"></i></div>`;

function proxima() {
  const programados = datos.buzones.filter(b => b.repetir !== 'no');
  if (!programados.length) return '';
  const momentos = programados.map(b => {
    const [h, m] = (b.hora || '09:00').split(':').map(Number), d = new Date();
    d.setHours(h, m, 0, 0);
    const toca = () => b.repetir === 'dia' || (b.repetir === 'semana' ? d.getDay() === 1 : d.getDate() === 1);
    while (d < new Date() || !toca()) d.setDate(d.getDate() + 1);
    return d;
  });
  const d = new Date(Math.min(...momentos));
  return 'Próxima copia: ' + d.toLocaleDateString('es-ES', {weekday: 'long', day: 'numeric', month: 'short'}) + ', ' + d.toTimeString().slice(0, 5);
}

function portada() {
  pinta(`<div class="portada"><div class="firma hecha" aria-hidden="true"></div>
    <h1>Guarda una copia de tu <em>correo</em></h1>
    <p class="sub">Se queda en tu ordenador. Puedes recuperarla cuando quieras.</p>
    <div class="fila centro"><button class="btn naranja" data-accion="nuevo">Añadir buzón</button></div>
    <p class="pie"><button class="enlace" data-accion="restaurar">Recuperar una copia que ya tengo</button> <button class="enlace" data-accion="importar">Importar de Outlook u otro programa</button></p></div>`);
}

/* ---- Inicio ---- */
function pendientes() {
  const fila = (b, que, boton, attr, mal, ayuda, clave) => `<div class="pendiente ${mal ? 'mal' : ''}">
    <button type="button" class="quien-es" data-ficha="${b.id}"${ayuda ? ` data-tip="${esc(ayuda)}"` : ''}><b>${esc(b.nombre || b.correo)}</b><small>${esc(que)}</small></button>
    <div class="fila"><button class="btn ${mal ? 'naranja' : 'claro'} mini" ${attr}>${boton}</button>${clave ? `<button type="button" class="quita" data-oculta="${clave}" aria-label="No volver a avisar" data-tip="No volver a avisar">×</button>` : ''}</div></div>`;
  const filas = [], oculto = new Set(preferencias.ocultos);
  for (const b of activos()) {
    const p = problema(b);
    if (p) filas.push(fila(b, p.que, p.boton, p.copia ? `data-accion="copiar" data-id="${b.id}"` : `data-ficha="${b.id}"`, true, detalle(b, p)));
  }
  for (const b of datos.buzones) {
    if (b.archivado) {
      if (b.conservar_hasta && b.conservar_hasta <= new Date().toISOString().slice(0, 10) && !oculto.has(b.id + ':plazo'))
        filas.push(fila(b, 'Ha cumplido su plazo: ya puedes borrar el archivo', 'Verlo', `data-ficha="${b.id}"`, false, '', b.id + ':plazo'));
      continue;
    }
    if (b.conservar && b.por_vencer && !oculto.has(b.id + ':vencidos'))
      filas.push(fila(b, `${plural(b.por_vencer.correos, 'correo ha pasado', 'correos han pasado')} del plazo: decide si los borras`, 'Verlo', `data-ficha="${b.id}"`, false, '', b.id + ':vencidos'));
    const c = b.copia2 || {};
    if (preferencias.segunda && !oculto.has(b.id + ':segunda') && (c.error || c.fecha && Date.now() - new Date(c.fecha) > 14 * 864e5))
      filas.push(fila(b, c.error || 'La segunda copia lleva semanas sin actualizarse', 'Actualizar', 'data-accion="segunda-ahora"', false, '', b.id + ':segunda'));
    if (b.repetir === 'no' && !oculto.has(b.id + ':repite')) filas.push(fila(b, 'No se repite sola', 'Repetir cada semana', `data-repite="${b.id}"`, false, '', b.id + ':repite'));
    if (lleno(b) > 75 && b.tipo !== 'google' && !problema(b) && !oculto.has(b.id + ':lleno')) filas.push(fila(b, `Buzón ${lleno(b)}% lleno en el servidor`, 'Liberar espacio', `data-accion="liberar" data-id="${b.id}"`, false, '', b.id + ':lleno'));
  }
  if (!preferencias.segunda && !oculto.has('segunda') && activos().some(b => b.ultima_correcta))
    filas.push(`<div class="pendiente"><div><b>Recomendado: una segunda copia</b><small class="quieta">En un disco USB o NAS, por si falla este ordenador.</small></div>
      <div class="fila"><button class="btn claro mini" data-accion="segunda">Elegir</button><button type="button" class="quita" data-oculta="segunda" aria-label="No volver a avisar" data-tip="No volver a avisar">×</button></div></div>`);
  const ocupado = datos.buzones.reduce((s, b) => s + (b.bytes || 0), 0);
  if (preferencias.aviso_gb && ocupado > preferencias.aviso_gb * 1e9)
    filas.unshift(`<div class="pendiente mal"><div><b>Las copias ocupan ${pesa(ocupado)}</b><small>Tu aviso está en ${preferencias.aviso_gb} GB. Nada se borra solo.</small></div></div>`);
  const mal = datos.buzones.filter(problema).length;
  return (filas.slice(0, 8).join('') || nada('Nada pendiente.'))
    + (filas.length > 8 ? `<div class="otras"><button type="button" class="enlace" data-accion="buzones" ${mal > 8 ? 'data-filtro="mal"' : ''}>Y ${filas.length - 8} más</button></div>` : '');
}

const ESTADOS = {ok: ['✓', 'Copia correcta'], no: ['×', 'Falló'], nada: ['–', 'Sin copia']};
const dia = iso => new Date(iso + 'T00:00:00').toLocaleDateString('es-ES', {day: 'numeric', month: 'short'});

function semanas(lista) {
  const cuando_ = datos.semanas || [];
  const celda = (s, n) => {
    const t = `${dia(cuando_[n])} · ${ESTADOS[s.estado][1]}` + (s.estado === 'ok' ? `\n${plural(s.correos, 'correo', 'correos')}` : s.problema ? '\n' + s.problema : '');
    return `<span class="celda ${s.estado}" data-tip="${esc(t)}" tabindex="0" aria-label="${esc(t)}">${ESTADOS[s.estado][0]}</span>`;
  };
  return `<table class="semanas"><thead><tr><th></th>${cuando_.map((f, i) => `<th scope="col">${i % 7 ? '' : dia(f)}</th>`).join('')}</tr></thead>
    <tbody>${lista.map(b => `<tr><th scope="row"><button type="button" data-ficha="${b.id}">${esc(b.correo)}</button></th>${(b.semanas || []).map((s, n) => `<td>${celda(s, n)}</td>`).join('')}</tr>`).join('')}</tbody></table>
    <p class="leyenda">${Object.keys(ESTADOS).map(e => `<span><span class="celda ${e}" aria-hidden="true">${ESTADOS[e][0]}</span>${ESTADOS[e][1]}</span>`).join('')}</p>`;
}

async function inicio(quieto) {
  await carga();
  seccion('inicio');
  vuelta = {vista: 'inicio'};
  const todos = datos.buzones;
  if (!todos.length) { seccion('buzones'); return portada(); }
  const mal = todos.filter(problema).length, copiando = todos.some(b => b.copiando);
  const suma = f => todos.reduce((t, b) => t + (f(b) || 0), 0);
  const correos = b => (b.guardados || 0) + (b.liberados || 0);
  const mayores = [...todos].sort((a, b) => (b.bytes || 0) - (a.bytes || 0)), resto = mayores.slice(4);
  const barras = mayores.slice(0, 4).map(b => ({texto: b.correo, bytes: b.bytes || 0, n: correos(b), id: b.id}));
  if (resto.length) barras.push({texto: 'Los demás', bytes: resto.reduce((t, b) => t + (b.bytes || 0), 0), n: resto.reduce((t, b) => t + correos(b), 0), otros: resto.length});
  const tope = Math.max(1, ...barras.map(x => x.bytes)), total = suma(b => b.bytes);
  const reciente = (datos.actividad || []).slice(0, 4);
  const orden = [...activos()].sort((a, b) => !!problema(b) - !!problema(a));
  const vivos = activos().length;
  pinta(`${titulo(copiando ? 'Copiando tu <em>correo</em>' : mal ? `${mal} <em>por revisar</em>` : 'Todo <em>a salvo</em>', `<div class="fila"><span>${proxima()}</span>${vivos > 1 ? '<button class="btn mini" data-accion="todos">Copiar todos ahora</button>' : vivos ? `<button class="btn mini" data-accion="copiar" data-id="${orden[0].id}">Copiar ahora</button>` : ''}</div>`)}
  <div class="maestro">
    <section class="caja"><h2>Protección</h2><p class="explica">Cuántos buzones tienen su copia al día.</p><div class="contadores">
      <button type="button" class="bien" data-accion="buzones"><b>${vivos - mal}</b>a salvo</button><button type="button" class="${mal ? 'mal' : ''}" data-accion="buzones" data-filtro="mal"><b>${mal}</b>por revisar</button><button type="button" data-accion="buzones"><b>${vivos}</b>en total</button></div>
      ${pendientes()}</section>
    <section class="caja"><h2>Contenido guardado</h2><p class="explica">Lo que hay dentro de tus copias.</p><table class="tabla"><tbody>
      <tr><th scope="row">Correos</th><td>${miles(suma(correos))}</td></tr><tr><th scope="row">Contactos</th><td>${miles(suma(b => b.contactos))}</td></tr><tr><th scope="row">Citas</th><td>${miles(suma(b => b.citas))}</td></tr></tbody></table>
      </section>
    <section class="caja"><h2>Actividad reciente</h2><p class="explica">Las últimas copias y recuperaciones.</p>${reciente.length ? `<ul class="filas-a">${reciente.map(s => `<li><button type="button" class="quien-es" data-ficha="${s.id}"><b>${esc(s.correo)}</b><small>${esc(fecha(s.fecha))}</small></button>
      <span class="etiqueta ${s.estado === 'bien' ? 'bien' : 'mal'}" data-tip="${esc(textoSuceso(s) + (s.problema ? '\n' + s.problema : ''))}" tabindex="0">${s.estado !== 'bien' ? 'Falló' : {restauracion: 'Recuperados', liberar: 'Borrados del servidor', comprobacion: 'Comprobada'}[s.tipo] || 'Correcta'}</span></li>`).join('')}</ul>
      <div class="otras"><button type="button" class="enlace" data-accion="actividad">Ver la actividad</button></div>` : nada('Todavía no hay nada anotado.')}</section>
    <section class="caja"><h2>Almacenamiento</h2><p class="explica">Lo que ocupa cada buzón en el disco.</p><p class="usado"><b>${pesa(total)}</b> en copias${datos.libre == null ? '' : ` · ${tamano(datos.libre)} libres`}</p>
      ${datos.lleno_el ? `<p class="quieta">Al ritmo actual, el disco se llena hacia ${new Date(datos.lleno_el + 'T00:00:00').toLocaleDateString('es-ES', {month: 'long', year: 'numeric'})}.</p>` : ''}
      <ul class="barras">${barras.map(x => `<li><button type="button" ${x.otros ? 'data-accion="buzones"' : `data-ficha="${x.id}"`} data-tip="${x.otros ? x.otros + ' buzones\n' : ''}${esc(plural(x.n, 'correo', 'correos'))}\n${pesa(x.bytes)}"><span>${esc(x.texto)}</span><span><i style="width:${x.bytes / tope * 100}%"></i></span><span>${pesa(x.bytes)}</span></button></li>`).join('')}</ul></section>
    <section class="caja entera"><h2>Últimas 8 semanas</h2><p class="explica">Si cada buzón se ha copiado, semana a semana.</p>${semanas(orden.slice(0, 6))}
      ${todos.length > 6 ? `<div class="otras"><button type="button" class="enlace" data-accion="buzones">Ver los ${todos.length} buzones</button></div>` : ''}</section>
  </div>`, quieto, true);
  refresca(inicio);
}

/* ---- Buzones ---- */
const lista_ = {filtro: '', texto: '', etiqueta: '', archivo: false, marcados: new Set()};

async function buzones(quieto, filtro) {
  await carga();
  seccion('buzones');
  vuelta = {vista: 'buzones'};
  if (!datos.buzones.length) return portada();
  if (filtro !== undefined) lista_.filtro = filtro;
  const arriba = app.scrollTop;
  for (const id of [...lista_.marcados]) if (!datos.buzones.some(b => b.id === id)) lista_.marcados.delete(id);
  const nombres = secciones(), manual = nombres.length || datos.buzones.some(b => b.orden != null);
  const etiquetasU = todasLasEtiquetas();
  if (lista_.etiqueta && !etiquetasU.includes(lista_.etiqueta)) lista_.etiqueta = '';
  const filtros = [['mal', 'Por revisar', activos().some(problema)], ['lleno', 'Casi llenos', activos().some(b => lleno(b) > 75)]].filter(f => f[2]);
  if (lista_.filtro && !filtros.some(f => f[0] === lista_.filtro)) lista_.filtro = '';
  pinta(`${titulo('Buzones', `<div class="fila"><span>${plural(activos().length, 'buzón', 'buzones')}</span><button type="button" class="btn naranja mini" data-accion="nuevo">+ Añadir buzón</button><button type="button" class="icono" id="mas-lista" aria-label="Más opciones" data-tip="Nueva sección e informe">⋯</button></div>`, 'Tus cuentas de correo. Desde aquí las copias, las ordenas y entras en cada una.')}
    <input type="search" class="buscador" id="q" placeholder="Filtrar buzones" aria-label="Filtrar buzones" value="${esc(lista_.texto)}">
    ${filtros.length ? `<div class="fichas">${[['', 'Todos'], ...filtros].map(([v, t]) => `<button type="button" data-ver="${v}" aria-pressed="${v === lista_.filtro}">${t}</button>`).join('')}</div>` : ''}
    ${etiquetasU.length ? `<div class="etiquetas filtro">${etiquetasU.map(n => `<button type="button" class="etiqueta color-${colorDe(n)}" data-etiqueta="${esc(n)}" aria-pressed="${n === lista_.etiqueta}">${esc(n)}</button>`).join('')}</div>` : ''}
    <div class="seleccion"><label class="check"><input type="checkbox" id="marca-todos"> Seleccionar todos</label><button type="button" class="enlace" id="desmarcar" hidden>Desmarcar</button><span class="quieta">Clic para marcar · arrastra para ordenar · clic derecho: más</span></div>
    <ul class="lista" id="filas"></ul>
    <div class="barra-marcados" id="barra" hidden><b id="cuantos-marcados"></b><button type="button" id="m-copiar">Copiar ahora</button><button type="button" id="m-mover">Mover a…</button><button type="button" id="m-etiquetar">Etiquetar…</button><button type="button" id="m-mas" aria-label="Más acciones">⋯</button><span class="mas-barra"><button type="button" id="m-repetir">Repetir cada semana</button><button type="button" data-varios="quitar">Quitar del programa</button><button type="button" data-varios="borrar">Borrar las copias</button><button type="button" data-varios="todo">Quitar y borrar copias</button></span></div>
    <p class="error" id="fallo" role="alert" hidden></p>`, quieto);
  const dibuja = () => {
    const t = lista_.texto.toLowerCase(), filtrando = t || lista_.filtro || lista_.etiqueta;
    const vale = b => `${b.correo} ${b.nombre || ''} ${(b.etiquetas || []).join(' ')} ${b.seccion || ''} ${b.proveedor || ''}`.toLowerCase().includes(t)
      && (!lista_.etiqueta || (b.etiquetas || []).includes(lista_.etiqueta))
      && (lista_.filtro === 'mal' ? problema(b) : lista_.filtro === 'lleno' ? lleno(b) > 75 : true);
    const ver = enOrden(activos().filter(vale));
    if (!manual) ver.sort((a, b) => !!problema(b) - !!problema(a));
    const fila = b => {
      const p = problema(b);
      return `<li class="buzon ${p ? 'mal' : ''} ${recien.has(b.id) ? 'recien' : ''}" data-ficha="${b.id}" ${b.archivado ? '' : 'draggable="true"'}>
        <input type="checkbox" data-marca="${b.id}" aria-label="Marcar ${esc(b.correo)}" ${lista_.marcados.has(b.id) ? 'checked' : ''}>
        <div><b class="cuenta">${esc(b.correo)}</b>${b.nombre ? `<small class="alias">${esc(b.nombre)}</small>` : ''}${etiquetas(b)}
        <small class="estado">${esc(b.copiando ? 'Se está copiando ahora…' : p ? p.que : `${b.archivado ? 'Archivado el ' + dia_(b.archivado) : 'Copiado ' + fecha(b.ultima_correcta).toLowerCase()} · ${plural((b.guardados || 0) + (b.liberados || 0), 'correo', 'correos')}`)}</small></div>
        ${barra(b.archivado ? null : lleno(b))}
        <div class="botones">${b.copiando || b.archivado ? '' : p && !p.copia ? `<button type="button" class="btn naranja mini" data-ficha="${b.id}">Arreglar</button>` : `<button type="button" class="btn ${p ? 'naranja' : 'claro'} mini" data-accion="copiar" data-id="${b.id}">Copiar ahora</button>`}<button type="button" class="btn claro mini" data-ficha="${b.id}" aria-label="Abrir ${esc(b.correo)}">Abrir ›</button></div></li>`;
    };
    const plegadas = new Set(preferencias.plegadas);
    const grupo = (s, los) => {
      const cerrada = plegadas.has(s) && !filtrando;
      return `<li class="grupo-t" data-sec="${esc(s)}" ${s ? 'draggable="true"' : ''}>${s ? `<input type="checkbox" data-marca-sec="${esc(s)}" aria-label="Marcar la sección ${esc(s)}">` : ''}<button type="button" class="pliegue" data-pliega="${esc(s)}" aria-expanded="${!cerrada}">${cerrada ? '▸' : '▾'} ${esc(s || 'Sin sección')} <small>${los.length}</small></button>
        ${s ? `<button type="button" class="icono" data-opciones="${esc(s)}" aria-label="Opciones de la sección ${esc(s)}" data-tip="Opciones de la sección">⋯</button>` : ''}</li>` + (cerrada ? '' : los.map(fila).join(''));
    };
    let html = '';
    if (nombres.length) {
      for (const s of nombres) { const los = ver.filter(b => b.seccion === s); if (los.length || !filtrando) html += grupo(s, los); }
      const sueltos = ver.filter(b => !b.seccion);
      if (sueltos.length) html += grupo('', sueltos);
    } else html = ver.map(fila).join('');
    const guardados_ = datos.buzones.filter(b => b.archivado && vale(b));
    if (guardados_.length) html += `<li class="grupo-t"><button type="button" class="pliegue" id="ver-archivo" aria-expanded="${lista_.archivo}">${lista_.archivo ? '▾' : '▸'} Archivados <small>${guardados_.length}</small></button></li>` + (lista_.archivo ? guardados_.map(fila).join('') : '');
    $('filas').innerHTML = html || '<li><span></span><div>Ningún buzón con ese filtro.</div></li>';
    marcados();
  };
  const casillas = () => [...$('filas').querySelectorAll('[data-marca]')];
  const marcados = () => {
    const vistas = casillas();
    for (const c of vistas) {
      c.checked = lista_.marcados.has(c.dataset.marca);
      c.closest('li').classList.toggle('marcado', c.checked);
    }
    const n = vistas.filter(c => c.checked).length, todas = $('marca-todos');
    todas.checked = !!n && n === vistas.length;
    todas.indeterminate = !!n && n < vistas.length;
    $('desmarcar').hidden = !lista_.marcados.size;
    $('barra').hidden = !lista_.marcados.size;
    for (const c of $('filas').querySelectorAll('[data-marca-sec]')) {
      const suyos = activos().filter(x => x.seccion === c.dataset.marcaSec), m = suyos.filter(x => lista_.marcados.has(x.id)).length;
      c.checked = !!m && m === suyos.length;
      c.indeterminate = !!m && m < suyos.length;
    }
    $('cuantos-marcados').textContent = plural(lista_.marcados.size, 'marcado', 'marcados');
  };
  $('mas-lista').onclick = () => {
    const r = $('mas-lista').getBoundingClientRect();
    menu(r.right - 220, r.bottom + 4, [['Nueva sección…', () => nuevaSeccion([...lista_.marcados])], ['Informe PDF', () => informe('')]]);
  };
  for (const x of app.querySelectorAll('.filtro [data-etiqueta]')) x.onclick = () => { lista_.etiqueta = lista_.etiqueta === x.dataset.etiqueta ? '' : x.dataset.etiqueta; buzones(true); };
  arrastre($('filas'));
  $('filas').ondblclick = e => {
    const li = e.target.closest('li.buzon');
    if (!li || e.target.closest('button, input')) return;
    const c = li.querySelector('[data-marca]');  // el primer clic la marcó: abrir no cambia lo marcado
    if (c) { c.checked = !c.checked; c.checked ? lista_.marcados.add(c.dataset.marca) : lista_.marcados.delete(c.dataset.marca); }
    ficha(li.dataset.ficha);
  };
  let ultima = '';
  $('marca-todos').onchange = () => {
    for (const c of casillas()) $('marca-todos').checked ? lista_.marcados.add(c.dataset.marca) : lista_.marcados.delete(c.dataset.marca);
    marcados();
  };
  $('desmarcar').onclick = () => { lista_.marcados.clear(); marcados(); };
  // clic derecho: las mismas acciones de la barra, donde está el ratón
  $('filas').oncontextmenu = e => {
    const li = e.target.closest('li.buzon');
    if (!li) return;
    e.preventDefault();
    const id = li.dataset.ficha;
    if (!lista_.marcados.has(id)) { lista_.marcados.clear(); lista_.marcados.add(id); }
    marcados();
    const uno = lista_.marcados.size === 1;
    const pulsa = sel => () => $('barra').querySelector(sel).click();
    const r = li.getBoundingClientRect();
    menu(e.clientX || r.left + 48, e.clientY || r.bottom, [
      uno && ['Abrir', () => ficha(id)],
      uno && ['Abrir carpeta', async () => { const x = await api.abrir_carpeta(id); if (x.error) error($('fallo'), x.error); }],
      ['Copiar ahora', pulsa('#m-copiar')], ['Mover a…', pulsa('#m-mover')], ['Etiquetar…', pulsa('#m-etiquetar')],
      ['Repetir cada semana', pulsa('#m-repetir')], null,
      ['Quitar del programa', pulsa('[data-varios=quitar]')], ['Borrar las copias', pulsa('[data-varios=borrar]')], ['Quitar y borrar copias', pulsa('[data-varios=todo]')],
    ].filter(x => x !== false));
  };
  $('filas').onclick = async e => {
    const b = e.target.closest('button');
    const casilla = e.target.closest('[data-marca]');
    if (casilla && e.shiftKey && ultima) { // con Mayús se marca todo el tramo
      const todas = casillas().map(c => c.dataset.marca), i = todas.indexOf(ultima), j = todas.indexOf(casilla.dataset.marca);
      if (i >= 0) for (const id of todas.slice(Math.min(i, j), Math.max(i, j) + 1)) casilla.checked ? lista_.marcados.add(id) : lista_.marcados.delete(id);
      marcados();
    }
    if (casilla) ultima = casilla.dataset.marca;
    const suya = !casilla && !b && e.target.closest('li.buzon');
    if (suya) { // un clic en cualquier parte de la fila la marca o desmarca
      const c = suya.querySelector('[data-marca]');
      if (e.detail > 1) return; // el doble clic abre
      c.checked = !c.checked;
      if (e.shiftKey && ultima) {
        const todas = casillas().map(x => x.dataset.marca), i = todas.indexOf(ultima), j = todas.indexOf(c.dataset.marca);
        if (i >= 0) for (const id of todas.slice(Math.min(i, j), Math.max(i, j) + 1)) c.checked ? lista_.marcados.add(id) : lista_.marcados.delete(id);
      }
      c.checked ? lista_.marcados.add(c.dataset.marca) : lista_.marcados.delete(c.dataset.marca);
      ultima = c.dataset.marca;
      return marcados();
    }
    const sec = e.target.closest('[data-marca-sec]');
    if (sec) {
      for (const x of activos().filter(x => x.seccion === sec.dataset.marcaSec)) sec.checked ? lista_.marcados.add(x.id) : lista_.marcados.delete(x.id);
      return marcados();
    }
    if (!b) return;
    const d = b.dataset;
    if (d.pliega !== undefined) {
      const p = new Set(preferencias.plegadas);
      p.has(d.pliega) ? p.delete(d.pliega) : p.add(d.pliega);
      await guardaPreferencias({plegadas: [...p]});
      dibuja();
    } else if (b.id === 'ver-archivo') { lista_.archivo = !lista_.archivo; dibuja(); }
    else if (d.opciones) menuSeccion(d.opciones, b);
    else if (d.etiqueta) { lista_.etiqueta = d.etiqueta; buzones(true); }
  };
  $('m-mover').onclick = async () => {
    const ids = [...lista_.marcados];
    const s = await pedirTexto('Mover a…', 'Mover', {opciones: [...secciones().map(n => [n, n]), ['', 'Sin sección'], ['+', 'Nueva sección…']]});
    if (s === null) return;
    lista_.marcados.clear();
    if (s === '+') await nuevaSeccion(ids); else await mueve(ids, s);
  };
  $('m-etiquetar').onclick = async () => {
    const n = await pedirTexto('Añadir una etiqueta a los marcados', 'Añadir', {lista: todasLasEtiquetas()});
    if (!n) return;
    await api.etiquetar_varios([...lista_.marcados], n);
    lista_.marcados.clear();
    buzones(true);
  };
  $('q').oninput = () => { lista_.texto = $('q').value; dibuja(); };
  for (const x of app.querySelectorAll('[data-ver]')) x.onclick = () => buzones(false, x.dataset.ver);
  $('filas').onchange = e => {
    const id = e.target.dataset.marca;
    if (id) e.target.checked ? lista_.marcados.add(id) : lista_.marcados.delete(id);
    marcados();
  };
  for (const x of app.querySelectorAll('[data-varios]')) x.onclick = () => {
    const ids = [...lista_.marcados], que = x.dataset.varios;
    const uno = ids.length === 1 && datos.buzones.find(b => b.id === ids[0]);
    const quien_ = uno ? uno.correo : plural(ids.length, 'buzón', 'buzones');
    const [titulo_, explica] = {
      quitar: [`¿Quitar ${quien_}?`, 'Se olvida la contraseña y deja de copiarse. Las copias de este ordenador se quedan.'],
      borrar: [`¿Borrar las copias de ${quien_}?`, 'Se borran de este ordenador y no se puede deshacer. El buzón se queda en el programa y no se repite.'],
      todo: [`¿Quitar ${quien_} y borrar sus copias?`, 'Desaparece del programa junto con lo copiado en este ordenador. No se puede deshacer.'],
    }[que];
    const los = datos.buzones.filter(b => ids.includes(b.id));
    const ocultos = ids.length - casillas().filter(c => c.checked).length;
    const liberados = que === 'quitar' ? 0 : los.reduce((n, b) => n + (b.liberados || 0), 0);
    const nota = [
      ids.length > 1 ? los.slice(0, 8).map(b => b.correo).join(', ') + (los.length > 8 ? ` y ${los.length - 8} más` : '') + '.' : '',
      ocultos > 0 ? `${plural(ocultos, 'de ellos no se ve', 'de ellos no se ven')} ahora en la lista.` : '',
      liberados ? `Atención: ${plural(liberados, 'correo ya se quitó del servidor y esta es su única copia', 'correos ya se quitaron del servidor y esta es su única copia')}.` : '',
    ].filter(Boolean).join(' ');
    preguntaBorrar(titulo_, `${explica} No se toca el servidor ni la segunda copia.`, `Mantén pulsado para ${{quitar: 'quitar', borrar: 'borrar', todo: 'quitar y borrar'}[que]}`, {nota}, async () => {
      const r = await api.varios(ids, que);
      lista_.marcados.clear();
      await buzones(true);
      if (r.error) error($('fallo'), r.error);
    });
  };
  $('m-mas').onclick = () => {
    const r = $('m-mas').getBoundingClientRect(), pulsa = sel => () => $('barra').querySelector(sel).click();
    menu(r.left, r.top - 190, [['Repetir cada semana', pulsa('#m-repetir')], null,
      ['Quitar del programa', pulsa('[data-varios=quitar]')], ['Borrar las copias', pulsa('[data-varios=borrar]')], ['Quitar y borrar copias', pulsa('[data-varios=todo]')]]);
  };
  $('m-copiar').onclick = async () => {
    const r = await api.copiar_todos([...lista_.marcados]);
    if (r.error) return error($('fallo'), r.error);
    lista_.marcados.clear();
    if (r.encolado) marcados();
    arranca(r);
  };
  $('m-repetir').onclick = async () => {
    const fallan = [];
    const sueltos = activos().filter(x => lista_.marcados.has(x.id) && x.repetir === 'no');
    if (!sueltos.length) return error($('fallo'), 'Los marcados ya se repiten solos. Para cambiar cuándo, entra en cada uno.');
    for (const b of sueltos) {
      const r = await repetirSemana(b);
      if (r.error) fallan.push(`${b.correo}: ${r.error}`);
    }
    lista_.marcados.clear();
    await buzones();
    if (fallan.length) error($('fallo'), fallan.join(' '));
  };
  dibuja();
  marcados();
  if (quieto) app.scrollTop = arriba; // la lista se llena después de pintar
  refresca(buzones);
}

// menú flotante; se cierra solo con Esc o al pulsar fuera
function menu(x, y, opciones) {
  const m = $('menu-ctx');
  m.replaceChildren(...opciones.map(o => {
    if (!o) return document.createElement('hr');
    const b = document.createElement('button');
    b.type = 'button';
    b.setAttribute('role', 'menuitem');
    b.textContent = o[0];
    b.onclick = () => { m.hidePopover(); o[1](); };
    return b;
  }));
  m.showPopover();
  m.style.left = Math.max(8, Math.min(x, innerWidth - m.offsetWidth - 8)) + 'px';
  m.style.top = Math.max(8, Math.min(y, innerHeight - m.offsetHeight - 8)) + 'px';
  m.querySelector('button').focus();
  m.onkeydown = e => {
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    e.preventDefault();
    const todos = [...m.querySelectorAll('button')];
    todos[(todos.indexOf(document.activeElement) + (e.key === 'ArrowDown' ? 1 : -1) + todos.length) % todos.length].focus();
  };
}

const repetirSemana = async b => {
  if (!b.recordar && !await preguntar('¿Recordar la contraseña?', `Para copiar ${b.correo} sola cada semana hay que guardarla en Windows.`, 'Recordar y repetir')) return {no: true};
  return api.ajustes(b.id, {repetir: 'semana', hora: b.hora, recordar: true});
};

/* ---- Ficha de un buzón ---- */
// lo cambiado y sin guardar sobrevive a los refrescos
app.addEventListener('input', e => { e.target.dataset.tocado = '1'; });
const loTocado = () => ({
  campos: [...app.querySelectorAll('[data-tocado][id]')].map(c => [c.id, c.type === 'checkbox' ? c.checked : c.value]),
  abiertos: [...app.querySelectorAll('details')].map(d => d.open)});
function reponer({campos, abiertos}) {
  for (const [id, v] of campos) {
    const c = $(id);
    if (!c) continue;
    if (c.type === 'checkbox') c.checked = v; else c.value = v;
    c.dataset.tocado = '1';
  }
  app.querySelectorAll('details').forEach((d, i) => { d.open = !!abiertos[i]; });
}

let pestana = {id: null, cual: 'auto'}, entradaFicha = 'buzones';

async function ficha(id, aviso, quieto) {
  await carga();
  const b = datos.buzones.find(x => x.id === id);
  if (!b) return inicio();
  const h = await api.historial(id);
  const tocado = quieto ? loTocado() : null;
  if (['inicio', 'buzones', 'actividad'].includes(vuelta.vista)) entradaFicha = vuelta.vista;
  seccion(entradaFicha === 'buzones' ? 'buzones' : entradaFicha);
  vuelta = {vista: 'ficha', id};
  // al entrar en otro buzón se empieza por lo que pide atención; al repintar, donde estabas
  if (pestana.id !== id) pestana = {id, cual: b.conservar && b.por_vencer ? 'seguridad' : b.archivado ? 'historial' : 'auto'};
  const p = problema(b), u = b.ultima, bien = estaBien(b), clave = !!(u && u.clave_mal);
  const carpetas = h.carpetas || [], faltan = carpetas.filter(c => !c.bien);
  const tecnicos = [['Servidor', b.servidor], ['Puerto', `${b.puerto || 993} · SSL/TLS`], ['Usuario', b.usuario || b.correo], ['Carpeta', b.carpeta], ['Ocupa', pesa(b.bytes)]];
  pinta(`${atrasA(entradaFicha, {inicio: 'Inicio', buzones: 'Buzones', actividad: 'Actividad'}[entradaFicha])}
    <div class="cabeza">${quien(b.correo)}${b.nombre ? `<p class="quieta">${esc(b.nombre)}</p>` : ''}${etiquetas(b)}</div>
    ${b.alerta ? `<div class="banda"><b>${esc(b.alerta.texto)}</b><button type="button" class="btn naranja mini" id="visto">Entendido</button></div>` : ''}
    ${b.archivado ? `<div class="banda"><b>Archivado el ${dia_(b.archivado)}. ${b.conservar_hasta ? 'Conservar hasta el ' + dia_(b.conservar_hasta) + '.' : 'Sin fecha de borrado.'}</b><button type="button" class="btn claro mini" id="reactivar">Volver a activar</button></div>` : ''}
    ${clave ? `<form class="caja" id="arregla" novalidate><p class="estado mal">${PROBLEMA_CLAVE}</p><label class="campo">Contraseña nueva<input type="password" id="nueva" autocomplete="off"></label><p class="error" id="f-arregla" role="alert" hidden></p><button class="btn naranja ancho">Probar y guardar</button></form>` : ''}
    ${b.repetir === 'no' && !b.copiando && !b.archivado && !preferencias.ocultos.includes(id + ':repite') ? `<div class="banda"><b>No se repite sola</b><div class="fila"><button type="button" class="btn naranja mini" data-repite="${id}">Repetir cada semana</button><button type="button" class="quita" data-oculta="${id}:repite" aria-label="No volver a avisar" data-tip="No volver a avisar">×</button></div></div>` : ''}
    <div class="caja principal">
        ${(clave || b.alerta) && !b.copiando ? '' : `<p class="estado ${p ? 'mal' : ''}">${esc(b.copiando ? 'Se está copiando ahora…' : p ? p.que : `✓ Copiado ${fecha(b.ultima_correcta).toLowerCase()} · ${plural((b.guardados || 0) + (b.liberados || 0), 'correo', 'correos')}`)}</p>`}
        ${b.falta ? nada('Conecta el disco donde la guardaste y vuelve a probar.') : ''}
        <div class="acciones">${b.copiando || clave ? '' : b.falta ? `<button type="button" class="btn naranja" data-ficha="${id}">Reintentar</button>` : `<button type="button" class="btn ${bien ? '' : 'naranja'}" data-accion="copiar" data-id="${id}">${bien || b.atrasado ? 'Copiar ahora' : u ? 'Terminar copia' : 'Crear copia'}</button>`}
          <button type="button" class="btn claro" data-accion="restaurar" data-id="${id}">Recuperar</button>${b.guardados != null || u ? `<button type="button" class="btn claro" data-accion="buscar" data-id="${id}">Ver correos</button>` : ''}
          ${u ? `<button type="button" class="btn claro" data-accion="abrir" data-id="${id}">Abrir carpeta</button>` : ''}
          ${p && u && u.estado !== 'bien' ? '<button type="button" class="btn claro" id="detalles">Copiar detalles para soporte</button>' : ''}</div>
        <p class="error" id="e-${id}" role="alert" hidden></p>
        <p class="quieta" id="aviso" role="status" ${aviso ? '' : 'hidden'}>${esc(aviso || '')}</p>
      </div>
    <div class="elige pestanas" role="group" aria-label="Apartados del buzón">${[['auto', 'Copia automática'], ['seguridad', 'Seguridad'], ['historial', 'Historial'], ['mas', 'Organizar y más']].map(([v, n]) => `<button type="button" data-pestana="${v}" aria-pressed="${v === pestana.cual}">${n}</button>`).join('')}</div>
    <div class="maestro" data-panel="auto">
      <form class="caja" id="ajustes" novalidate><h2>Cada cuánto y acceso</h2>
        <details id="a-elegir" hidden><summary>Carpetas que se copiarán</summary>
          <p>Las carpetas nuevas se incluyen. Desmarcar una carpeta conserva su histórico y no cambia sus subcarpetas. Para excluir carpetas, desactiva la limpieza automática.</p>
          <ul class="filas" id="a-incluir"></ul></details>
        <label class="campo">Repetir la copia<select id="repetir">${opcionesRepetir(b.repetir)}</select></label>
        <label class="campo" id="c-hora">A las<input type="time" id="hora" value="${esc(b.hora)}"></label>
        <label class="campo">Contraseña nueva, solo si ha cambiado<input type="password" id="clave" autocomplete="off"></label>
        <label class="check"><input type="checkbox" id="recordar" ${b.recordar ? 'checked' : ''}> Recordar la contraseña en este ordenador</label>
        <button type="button" class="btn claro mini" id="probar">Probar conexión</button>
        <p class="quieta" id="prueba" role="status" hidden></p>
        <details><summary class="enlace">Contactos y calendario en otra dirección</summary>
          ${nada('Solo si no aparecen solos. Copia la dirección que te da tu webmail.')}
          <label class="campo">Contactos (CardDAV)<input type="url" id="contactos" placeholder="https://…" value="${esc((b.agenda || {}).contactos || '')}"></label>
          <label class="campo">Calendario (CalDAV)<input type="url" id="calendarios" placeholder="https://…" value="${esc((b.agenda || {}).calendarios || '')}"></label></details>
        <p class="error" id="fallo" role="alert" hidden></p>
        <button class="btn naranja ancho" id="guardar">Guardar</button></form>
      <div class="caja" id="c-limpieza"><h2>Espacio en el servidor</h2>
        ${lleno(b) == null ? '' : `<small>Buzón ${lleno(b)}% lleno</small>${barra(lleno(b))}`}
        <label class="campo">Borrar correo antiguo del servidor<select id="limpieza" form="ajustes">${[[0, 'No borrar nada'], [24, 'Lo de más de 2 años'], [12, 'Lo de más de 1 año'], [6, 'Lo de más de 6 meses']].map(([v, n]) => `<option value="${v}" ${(b.limpieza || 0) === v ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
        <label class="check"><input type="checkbox" id="proteger" form="ajustes" ${b.proteger !== false ? 'checked' : ''}> Conservar en el servidor los correos con bandera o estrella, también al liberar espacio manualmente</label>
        <button class="btn naranja mini" form="ajustes" id="aplica-limpieza" hidden>Guardar</button>
        ${nada('Lo que elijas se borra del servidor (también del móvil) tras cada copia automática correcta. Se queda en tu copia. Los borradores se conservan. Se requiere CONDSTORE y UIDPLUS.')}
        ${bien && b.tipo !== 'google' && !b.copiando ? `<button type="button" class="btn claro mini" data-accion="liberar" data-id="${id}">Liberar espacio ahora</button>` : ''}</div>
    </div>
    <div class="maestro" data-panel="seguridad">
      ${seguridad(b)}
      <div class="caja"><h2>Datos técnicos</h2><dl class="ficha-tec">${tecnicos.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join('')}</dl>
        <button type="button" class="btn claro mini" id="copia-tecnicos">Copiar datos técnicos</button></div>
    </div>
    <div class="maestro" data-panel="historial">
      <div class="caja entera"><h2>Historial</h2>
        ${carpetas.length ? `<p class="cabecera"><b>${faltan.length ? plural(faltan.length, 'carpeta sin copiar entera', 'carpetas sin copiar enteras') : 'Todas las carpetas copiadas'}</b></p>
          <details><summary class="enlace">Carpetas</summary><ul class="filas estado-carpetas">${arbolArchivo(carpetas, c => `<li class="${c.bien ? '' : 'mal'}"><span>${c.bien ? '✓' : '!'} ${esc(c.nombre)}</span><small>${miles(c.copiados)} de ${miles(c.en_servidor)}</small></li>`).html}</ul></details>` : ''}
        ${(h.sucesos || []).length ? `<ul class="sucesos">${h.sucesos.slice(0, 20).map(suceso).join('')}</ul>` : nada('Todavía no hay nada anotado.')}</div>
    </div>
    <div class="maestro" data-panel="mas">
      ${organizar(b)}
      <div class="caja"><h2>Este buzón</h2><div class="acciones"><button type="button" class="btn claro" id="renombrar">Poner nombre</button>${b.guardados != null || b.ultima ? '<button type="button" class="btn claro" id="grandes">Adjuntos grandes</button>' : ''}${u && !b.falta && !b.copiando ? '<button type="button" class="btn claro" id="mover">Mover la copia</button>' : ''}
        ${b.archivado || b.tipo === 'google' ? '' : '<button type="button" class="btn claro" id="servidor-nuevo">Ha cambiado de servidor</button>'}
        ${b.archivado ? '' : '<button type="button" class="btn claro" id="archivar">Archivar (ya no se usa)</button>'}</div></div>
      <div class="caja entera"><h2>Quitar o borrar</h2><p class="quieta">Quitar: deja de copiarse y lo copiado se queda. Borrar: elimina lo copiado en este ordenador. Ninguno toca tu correo.</p>
        <div class="acciones">${u && !b.falta && !b.copiando ? '<button type="button" class="btn peligro" id="borrar-copia">Borrar la copia</button>' : ''}<button type="button" class="btn peligro" id="quitar">Quitar del programa</button></div></div>
    </div>`, quieto, true);
  const abre = cual => {
    pestana.cual = cual;
    for (const x of app.querySelectorAll('[data-panel]')) x.hidden = x.dataset.panel !== cual;
    for (const x of app.querySelectorAll('[data-pestana]')) x.setAttribute('aria-pressed', x.dataset.pestana === cual);
  };
  for (const x of app.querySelectorAll('[data-pestana]')) x.onclick = () => abre(x.dataset.pestana);
  abre(pestana.cual);
  if (bien && b.tipo === 'google') $('c-limpieza').hidden = true;
  if (b.archivado) {
    for (const x of app.querySelectorAll('#ajustes, [data-accion=copiar], [data-accion=liberar], #probar, #conservar')) (x.closest('label') || x).hidden = true;
  }
  const programada = () => {
    $('c-hora').hidden = $('repetir').value === 'no';
    // sin repetición no hay plazo que elegir, pero «Liberar espacio ahora» sigue ahí
    const sin = $('repetir').value === 'no';
    for (const x of $('c-limpieza').querySelectorAll('label, .quieta')) x.hidden = sin && !x.contains($('proteger'));
    $('c-limpieza').hidden = b.tipo === 'google' || (sin && !$('c-limpieza').querySelector('[data-accion=liberar]') && lleno(b) == null);
  };
  const excluir = new Set(b.excluir || []);
  const incluir = $('a-incluir');
  if (b.tipo !== 'google' && incluir && api.carpetas_copia) api.carpetas_copia(id).then(filas=>{
    if (!filas.length || !incluir.isConnected) return;
    $('a-elegir').hidden=false;
    incluir.innerHTML=arbolArchivo(filas,(c,i)=>`<li><label class="check"><input type="checkbox" data-num="${i}" ${excluir.has(filas[i].nombre)?'':'checked'}>${esc(c.nombre)}</label></li>`).html;
    incluir.onchange=e=>{
      const nombre=filas[e.target.dataset.num].nombre;
      if (e.target.checked) excluir.delete(nombre); else excluir.add(nombre);
    };
  });
  $('repetir').onchange = programada;
  enlazaFicha(b);
  if ($('visto')) $('visto').onclick = async () => { await api.aviso_visto(id); ficha(id); };
  if ($('reactivar')) $('reactivar').onclick = async () => { await api.reactivar(id); ficha(id, 'Vuelve a estar en la lista. Elige cada cuánto se copia.'); };
  if ($('grandes')) $('grandes').onclick = () => grandes(id);
  if ($('archivar')) $('archivar').onclick = () => archivar(id);
  if ($('servidor-nuevo')) $('servidor-nuevo').onclick = async () => {
    const servidor = await pedirTexto(`Servidor nuevo de ${b.correo}`, 'Seguir');
    if (!servidor) return;
    const clave = await preguntar('Contraseña', `La de ${b.correo} en ${servidor}. Solo se envía a ese servidor. Si tienes plazo de borrado o limpieza del servidor, se apagan.`, 'Cambiar', true);
    if (!clave) return;
    const r = await api.cambiar_servidor(id, servidor, clave);
    ficha(id, r.error || `Servidor cambiado. La próxima copia vuelve a bajar todo. ${r.aviso || ''}`);
  };
  if (tocado) reponer(tocado);
  programada();
  // 6: la limpieza está en otra tarjeta y necesita su propio botón
  const aplicar = () => { $('aplica-limpieza').hidden = Number($('limpieza').value) === (b.limpieza || 0) && $('proteger').checked === (b.proteger !== false); };
  $('limpieza').onchange = $('proteger').onchange = aplicar;
  aplicar();
  $('probar').onclick = async () => {
    const boton = $('probar'), dice = $('prueba');
    boton.disabled = true; dice.hidden = false; dice.textContent = 'Probando…';
    const r = await api.probar(id);
    boton.disabled = false;
    dice.textContent = r.error || '✓ El servidor acepta la cuenta.';
  };
  const copiaTexto = async (boton, texto) => {
    try { await navigator.clipboard.writeText(texto); boton.textContent = 'Copiado'; }
    catch { boton.textContent = 'No se ha podido copiar'; }
  };
  $('copia-tecnicos').onclick = () => copiaTexto($('copia-tecnicos'), [`Thebits Mail Backup ${datos.version}`, `Buzón: ${b.correo}`, ...tecnicos.map(([k, v]) => `${k}: ${v}`)].join('\n'));
  if ($('detalles')) $('detalles').onclick = () => copiaTexto($('detalles'), [`Thebits Mail Backup ${datos.version}`, `Buzón: ${b.correo}`, `Servidor: ${b.servidor}:${b.puerto || 993}`, `Último intento: ${u.fecha || '—'} (${u.estado})`, ...(u.problemas || [])].join('\n'));
  if ($('arregla')) $('arregla').onsubmit = async e => {
    e.preventDefault();
    if (!$('nueva').value) return error($('f-arregla'), 'Escribe la contraseña nueva.', 'nueva');
    const r = await api.ajustes(id, {repetir: b.repetir, hora: b.hora, recordar: b.recordar, clave: $('nueva').value});
    if (r.error) return error($('f-arregla'), r.error, 'nueva');
    copiar(id);
  };
  $('ajustes').onsubmit = async e => {
    e.preventDefault();
    const quieto = () => { $('guardar').disabled = false; $('guardar').textContent = 'Guardar'; };
    $('guardar').disabled = true;
    $('guardar').textContent = $('clave').value ? 'Comprobando la contraseña…' : 'Guardando…';
    const envio = {repetir: $('repetir').value, hora: $('hora').value, clave: $('clave').value, recordar: $('recordar').checked,
      contactos: $('contactos').value, calendarios: $('calendarios').value, excluir: [...excluir], proteger: $('proteger').checked, limpieza: $('repetir').value === 'no' ? 0 : Number($('limpieza').value)};
    let r = await api.ajustes(id, envio);
    if (r.confirmar_sitio) {
      if (!await preguntar('Tu contraseña irá a otro sitio', `Para copiar contactos y calendario se enviará a ${r.confirmar_sitio}, que no es el dominio de tu correo. Sigue solo si la dirección te la ha dado tu proveedor.`, 'Es de mi proveedor')) return quieto();
      envio.sitio_confirmado = true;
      r = await api.ajustes(id, envio);
    }
    if (r.confirmar) {
      const si = await preguntar('Se borrará del servidor sin volver a preguntar',
        `Con la próxima copia automática correcta se quitarán ${plural(r.confirmar.correos, 'correo', 'correos')} (${tamano(r.confirmar.bytes)}), y después lo que vaya cumpliendo el plazo. La copia de este ordenador será la única de esos correos: guarda otra copia de la carpeta.`,
        'Activar');
      if (!si) return quieto();
      r = await api.ajustes(id, {...envio, confirmado: true});
    }
    if (r.error) { quieto(); return error($('fallo'), r.error); }
    ficha(id, 'Ajustes guardados.');
  };
  $('quitar').onclick = async () => {
    if (!await preguntar('¿Quitar este buzón?', 'Se olvida su contraseña y deja de repetirse. Las copias guardadas no se borran.', 'Quitar')) return;
    const r = await api.quitar(id);
    if (r.error) return error($('fallo'), r.error);
    buzones();
  };
  if (b.copiando) sondeo = setTimeout(function otra() {
    if (app.querySelector('form :focus, select:focus') || document.querySelector('dialog[open]')) sondeo = setTimeout(otra, 4000);
    else ficha(id, '', true);
  }, 4000);
}

/* ---- Buscar, recuperar y actividad ---- */
// correo guardado en archivos de Outlook, Thunderbird, Apple Mail o Google
function listaImportados() {
  const los = datos.importados || [];
  return los.length ? `<div class="caja"><h2>Archivos importados</h2><ul class="filas-a">${los.map(i => `<li><button type="button" class="quien-es" data-accion="buscar" data-id="${esc(i.id)}" ${i.esta ? '' : 'disabled'}><b>${esc(i.correo)}</b><small>${i.esta ? `${plural(i.correos, 'correo', 'correos')} · ${esc(dia_(i.fecha))}` : 'La carpeta no está'}</small></button><button type="button" class="enlace" data-importado="${esc(i.id)}">Quitar</button></li>`).join('')}</ul></div>` : '';
}

let antesDeImportar = 'buscar';
async function importarCorreo(aviso) {
  await carga();
  if (['inicio', 'buzones', 'buscar', 'recuperar'].includes(vuelta.vista)) antesDeImportar = vuelta.vista;
  seccion('buscar');
  vuelta = {vista: 'importar'};
  pinta(`${atrasA('atras-importar')}${titulo('Importar correo', '', 'Para buscar aquí tu correo antiguo. El original no se toca.')}<div class="opciones-v">
    ${opcion('data-elegir=""', 'archivo', 'Un archivo', 'Outlook (PST u OST), MBOX o EML. Cierra Outlook antes.')}
    ${opcion('data-elegir="carpeta"', 'carpeta', 'Una carpeta', 'Con archivos .eml dentro.')}</div>
    <p class="error" id="fallo" role="alert" hidden></p>${listaImportados()}`);
  if (aviso) error($('fallo'), aviso);
  for (const x of app.querySelectorAll('[data-elegir]')) x.onclick = async () => {
    const r = await api.importar_correo(x.dataset.elegir === 'carpeta');
    if (r.error) error($('fallo'), r.error); else if (!r.nada) trabajo();
  };
}

function quitarImportado(id) {
  const i = datos.importados.find(x => x.id === id);
  const fin = async borrar => {
    const r = await api.quitar_importado(id, borrar);
    importarCorreo(r.error);
  };
  preguntaBorrar(`¿Borrar lo importado de ${i.correo}?`, 'Se borra lo que se convirtió en este ordenador. El archivo original no se toca.', 'Mantén pulsado para borrar', {}, () => fin(true));
}

async function resultadoImportar(t) {
  datos = await api.inicio();
  const r = t.resultado;
  pinta(`<h1>${r.estado === 'bien' ? 'Correo <em>importado</em>' : r.estado === 'cancelada' ? 'Importación <em>parada</em>' : 'No se ha podido <em>importar</em>'}</h1>
    ${quien(t.correo)}
    ${r.correos ? `<p class="sub">${plural(r.correos, 'correo', 'correos')}</p>` : ''}
    ${r.problemas.length ? `<div class="tarjeta">${lista(r.problemas.map(esc))}</div>` : ''}
    <div class="fila centro">${r.importado ? `<button class="btn" data-accion="buscar" data-id="${esc(r.importado)}">Ver correos</button>` : ''}
    <button class="btn claro" data-accion="importar">${r.importado ? 'Importar otro' : 'Volver a intentar'}</button></div>`);
}

async function buscar(id) {
  await carga();
  seccion('buscar');
  const todos = [...datos.buzones, ...(datos.importados || []).filter(i => i.esta)];
  if (id) return explorar(id);
  vuelta = {vista: 'buscar'};  // «Volver» desde un buzón trae aquí
  pinta(`${titulo('Buscar', '', 'Encuentra un correo o un adjunto en tus copias, aunque ya no esté en el buzón.')}<div class="caja">${datos.buzones.length ? `<p>¿En qué buzón?</p><ul class="filas-a">${datos.buzones.map(b => `<li><button type="button" class="quien-es" data-accion="buscar" data-id="${b.id}"><b>${esc(b.correo)}</b><small>${esc(b.etiqueta || b.proveedor || b.servidor)}</small></button></li>`).join('')}</ul>`
    : '<p>Aquí podrás buscar cualquier correo de tus copias.</p><div class="fila centro"><button class="btn naranja" data-accion="nuevo">Añadir buzón</button></div>'}</div>${listaImportados()}
    <p class="pie"><button class="btn claro" id="nas-lector">Abrir archivo del NAS en solo lectura</button></p>
    <p class="pie"><button type="button" class="enlace" data-accion="importar">Importar correo de un archivo</button></p>`);
  $('nas-lector').onclick = abrirNas;
}

async function recuperar() {
  await carga();
  seccion('recuperar');
  vuelta = {vista: 'recuperar'};
  pinta(`${titulo('Recuperar', '', 'Devuelve correos a un buzón desde tus copias. No borra ni duplica nada.')}<div class="opciones-v">
    ${opcion('data-accion="restaurar"', 'suyo', 'A su buzón', 'Para volver a tener lo que borraste o sacaste del servidor.')}
    ${opcion('id="a-otra"', 'otra', 'A otra cuenta', 'Sube la copia de un buzón a una dirección distinta.')}
    ${opcion('data-accion="importar"', 'archivo', 'Desde un archivo', 'Trae tu correo antiguo de Outlook (PST), MBOX o EML para buscarlo aquí.')}
    ${opcion('data-accion="varias-restaurar"', 'varias', 'Varias cuentas a la vez', 'Sube varias copias de una sola vez, también a otro servidor.')}
    ${opcion('data-accion="migracion"', 'mudanza', 'Cambio de proveedor', 'Te guía paso a paso si tu empresa se muda de servidor de correo.')}</div>`);
  $('a-otra').onclick = async () => {
    await restaurar(null, {origen: (datos.buzones[0] || {}).id || '', correo: '', clave: '', que: 'ultima', servidor: '', otra: null});
    $('correo').focus();
  };
}

const TIPOS_SUCESO = [['', 'Todo'], ['fallo', 'Fallos'], ['copia', 'Copias'], ['restauracion', 'Recuperados'], ['liberar', 'Borrados del servidor']];
const visto = {filtro: '', id: ''};
async function actividad() {
  await carga();
  seccion('actividad');
  vuelta = {vista: 'actividad'};
  if (!datos.buzones.some(b => b.id === visto.id)) visto.id = '';
  const ver = (datos.actividad || []).filter(s => (!visto.id || s.id === visto.id)
    && (!visto.filtro || (visto.filtro === 'fallo' ? s.estado !== 'bien' : s.tipo === visto.filtro)));
  pinta(`${titulo('Actividad', '', 'Qué se ha hecho, cuándo y si salió bien.')}<div class="fichas">${TIPOS_SUCESO.map(([v, t]) => `<button type="button" data-tipo="${v}" aria-pressed="${v === visto.filtro}">${t}</button>`).join('')}</div>
    <label class="campo">Buzón<select id="act-b"><option value="">Todos</option>${datos.buzones.map(b => `<option value="${b.id}">${esc(b.correo)}</option>`).join('')}</select></label>
    <div class="caja"><ul class="filas-a">${ver.map(s => `<li><button type="button" class="quien-es" data-ficha="${s.id}"><b class="${s.estado === 'bien' ? '' : 'rojo'}">${esc(textoSuceso(s))}</b><small>${esc(s.correo)}${s.estado !== 'bien' && s.problema ? ' · ' + esc(s.problema) : ''}</small></button><small>${esc(fecha(s.fecha))}</small></li>`).join('') || `<li>Nada todavía.${datos.buzones.length ? '' : ' <button type="button" class="btn naranja mini" data-accion="nuevo">Añadir buzón</button>'}</li>`}</ul></div>`);
  $('act-b').value = visto.id;
  $('act-b').onchange = () => { visto.id = $('act-b').value; actividad(); };
  for (const x of app.querySelectorAll('[data-tipo]')) x.onclick = () => { visto.filtro = x.dataset.tipo; actividad(); };
}

/* ---- Ajustes del programa y ayuda ---- */
async function ajustesPrograma(aviso) {
  await carga();
  seccion('ajustes');
  vuelta = {vista: 'ajustes'};
  pinta(`${titulo('Ajustes', '', 'Dónde se guardan las copias y cómo trabaja el programa.')}<div class="maestro"><div class="caja entera"><ul class="filas-a">
    <li><div><b>Carpeta de las copias</b><small>${esc(datos.destino)}</small><small>Al cambiarla puedes mover también las copias que ya hay.</small></div><button type="button" class="btn claro mini" id="carpeta">Cambiar</button></li></ul></div>
    <div class="caja"><h2>Segunda copia <small class="quieta">recomendada</small></h2>
      <p class="quieta">${preferencias.segunda ? esc(preferencias.segunda) : 'Otra carpeta, mejor en un disco USB o NAS. Se actualiza tras cada copia y nunca borra nada.'}</p>
      <div class="fila"><button type="button" class="btn ${preferencias.segunda ? 'claro' : 'naranja'} mini" data-accion="segunda">${preferencias.segunda ? 'Cambiar' : 'Elegir carpeta'}</button>
      ${preferencias.segunda ? '<button type="button" class="btn claro mini" data-accion="segunda-ahora">Actualizar ahora</button><button type="button" class="enlace" id="sin-segunda">Dejar de hacerla</button>' : ''}</div></div>
    <div class="caja"><h2>Espacio</h2>
      <div id="discos" role="status"><p class="quieta">Calculando…</p></div>
      <label class="campo">Avisar si las copias pasan de<select id="aviso_gb">${[[0, 'No avisar'], [5, '5 GB'], [10, '10 GB'], [25, '25 GB'], [50, '50 GB'], [100, '100 GB'], [500, '500 GB']].map(([n, t]) => `<option value="${n}" ${preferencias.aviso_gb === n ? 'selected' : ''}>${t}</option>`).join('')}</select></label>
      <p class="quieta">Solo avisa: para hacer sitio, mueve o borra copias.</p></div>
    <div class="caja"><h2>Automático</h2>${nada('Las copias programadas se hacen aunque el programa esté cerrado, con la sesión de Windows iniciada.')}
    ${datos.portable ? '' : `<label class="opcion"><span>Abrir al encender el ordenador<small>Se abre minimizado. No hace falta para las copias.</small></span><input type="checkbox" id="arranque" ${preferencias.arranque ? 'checked' : ''}></label>`}
    <label class="opcion"><span>Quedarse junto al reloj<small>Al cerrar la ventana el programa sigue ahí, con el estado y «Copiar todos».</small></span><input type="checkbox" id="bandeja" ${preferencias.bandeja ? 'checked' : ''}></label>
    <label class="opcion"><span>Avisar si hay una versión nueva<small>Lo mira en GitHub al abrir. No envía nada de tus buzones.</small></span><input type="checkbox" id="avisar_version" ${preferencias.avisar_version !== false ? 'checked' : ''}></label></div>
    <div class="caja"><h2>Velocidad</h2>
      <label class="campo">No pasar de<select id="limite">${[[0, 'Sin límite'], [250, '250 KB/s'], [500, '500 KB/s'], [1000, '1 MB/s'], [2000, '2 MB/s'], [5000, '5 MB/s']].map(([v, n]) => `<option value="${v}" ${preferencias.limite === v ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
      <div class="par" id="franja" ${preferencias.limite ? '' : 'hidden'}><label class="campo">Solo desde<input type="time" id="franja_desde" value="${esc(preferencias.franja_desde || '')}"></label><label class="campo">hasta<input type="time" id="franja_hasta" value="${esc(preferencias.franja_hasta || '')}"></label></div>
      <p class="quieta">Para no saturar la línea de la oficina. Sin horas, el límite vale siempre.</p></div>
    <div class="caja entera"><ul class="filas-a">
    <li class="ancha"><b>Apariencia</b><div class="elige" role="group" aria-label="Apariencia">${[['sistema', 'Como Windows'], ['claro', 'Clara'], ['oscuro', 'Oscura'], ['azul', 'Azul']].map(([v, n]) => `<button type="button" data-tema="${v}" aria-pressed="${preferencias.tema === v}">${n}</button>`).join('')}</div></li></ul></div>
    </div><p class="error" id="fallo" role="alert" hidden></p>`);
  if (aviso) error($('fallo'), aviso);
  pintaEspacio();
  $('avisar_version').onchange = async () => { await guardaPreferencias({avisar_version: $('avisar_version').checked}); mirarVersion(); };
  $('aviso_gb').onchange = () => guardaPreferencias({aviso_gb: Number($('aviso_gb').value)});
  $('limite').onchange = async () => { await guardaPreferencias({limite: Number($('limite').value)}); $('franja').hidden = !preferencias.limite; };
  for (const k of ['franja_desde', 'franja_hasta']) $(k).onchange = () => guardaPreferencias({[k]: $(k).value});
  if ($('sin-segunda')) $('sin-segunda').onclick = async () => { await api.quitar_segunda(); ajustesPrograma(); };
  if ($('bandeja')) $('bandeja').onchange = () => guardaPreferencias({bandeja: $('bandeja').checked});
  for (const x of app.querySelectorAll('[data-tema]')) x.onclick = async () => { await guardaPreferencias({tema: x.dataset.tema}); ajustesPrograma(); };
  $('carpeta').onclick = async () => {
    const c = await api.elegir_carpeta(datos.destino);
    if (!c) return;
    const m = await api.que_mover(c);
    if (m.buzones) {
      const que = await pedirTexto(`¿Qué hacemos con las copias que ya hay?`, 'Seguir', {opciones: [
        ['nuevas', 'Dejarlas donde están y usar la carpeta solo para las nuevas'],
        ['todas', `Moverlas también (${plural(m.buzones, 'buzón', 'buzones')}, ${pesa(m.bytes)})`]]});
      if (!que) return;
      if (que === 'todas') {
        delete borrador.destino;
        const r = await api.mover_copias(c);
        return r.error ? ajustesPrograma(r.error) : trabajo();
      }
    }
    delete borrador.destino;
    await guardaPreferencias({destino: c});
    ajustesPrograma();
  };
  if ($('arranque')) $('arranque').onchange = async () => {
    const si = $('arranque').checked, r = await api.preferir({arranque: si});
    if (r.error) return ajustesPrograma(r.error);
    preferencias.arranque = si;
  };
}

// una barra por disco: lo que ocupan las copias, el resto y lo libre
async function pintaEspacio() {
  const {discos} = await api.espacio();
  if (!$('discos')) return;
  $('discos').innerHTML = discos.map(d => {
    const resto = d.total == null ? 0 : Math.max(0, d.total - d.libre - d.copias - d.segunda);
    const partes = [['copias', 'Copias', d.copias], ['dos', 'Segunda copia', d.segunda], ['resto', 'Otras cosas', resto], ['libre', 'Libre', d.libre || 0]].filter(p => p[2] > 0);
    const tope = Math.max(1, ...d.buzones.map(b => b.bytes));
    return `<h3>Disco ${esc(d.nombre)}${d.total == null ? '' : ` <small class="quieta">${pesa(d.total)}</small>`}</h3>
      <div class="disco" role="img" aria-label="${esc(partes.map(p => `${p[1]}: ${pesa(p[2])}`).join(', '))}">${partes.map(p => `<i class="${p[0]}" style="flex-grow:${p[2]}"></i>`).join('')}</div>
      <ul class="clave-disco">${partes.map(p => `<li><i class="${p[0]}" aria-hidden="true"></i>${p[1]} <b>${pesa(p[2])}</b></li>`).join('')}</ul>
      ${d.buzones.length ? `<ul class="barras">${d.buzones.slice(0, 8).map(b => `<li><button type="button" data-ficha="${b.id}"><span>${esc(b.correo)}</span><span><i style="width:${b.bytes / tope * 100}%"></i></span><span>${pesa(b.bytes)}</span></button></li>`).join('')}</ul>` : ''}`;
  }).join('') || '<p class="quieta">Todavía no hay copias.</p>';
}

const PREGUNTAS = [
  ['No acepta mi contraseña', 'Entra en tu correo web con ella. Si funciona ahí, revisa el servidor. Gmail pide una contraseña de aplicación.'],
  ['¿Dónde están mis copias?', 'En Buzones, entra en uno y pulsa «Abrir carpeta». Cada correo es un archivo que abre cualquier programa de correo.'],
  ['¿Tengo que dejar el programa abierto?', 'No. Basta con el ordenador encendido y tu sesión iniciada.'],
  ['¿Qué se copia?', 'Las carpetas, los correos, sus adjuntos y sus marcas, y los contactos y calendarios si tu servidor los ofrece. Los filtros, las reglas y las firmas no. En Google y Microsoft, solo el correo.'],
  ['He movido la carpeta de una copia', 'Quita el buzón desde su ficha y añádelo eligiendo la carpeta nueva.'],
  ['¿A qué servidores va mi contraseña?', 'Para encontrar tu servidor, se prueba en los de tu dominio y en los de Dinahosting donde suele estar, siempre con conexión cifrada.']];

async function ayuda() {
  await carga();
  seccion('ayuda');
  vuelta = {vista: 'ayuda'};
  pinta(`${titulo('Ayuda', '', 'Las dudas más habituales y cómo escribirnos.')}<div class="caja">${PREGUNTAS.map(([p, r]) => `<details class="pregunta"><summary>${p}</summary><p>${r}</p></details>`).join('')}</div>
    <div class="caja"><p>Escríbenos a <span class="correo-ayuda">hola@thebits.net</span></p>
    <div class="fila"><button type="button" class="btn naranja" id="escribir">Escribir un correo</button><button type="button" class="btn claro" id="copiar-correo">Copiar dirección</button><button type="button" class="btn claro" id="opinar">Dar opinión</button></div>
    <div class="otras"><button type="button" class="enlace" id="registro">Abrir el registro de errores</button></div><p class="quieta" id="e-registro" role="status"></p></div>`);
  $('escribir').onclick = () => api.abrir_enlace('mailto:hola@thebits.net');
  $('copiar-correo').onclick = async () => {
    try { await navigator.clipboard.writeText('hola@thebits.net'); $('copiar-correo').textContent = 'Copiada'; }
    catch { getSelection().selectAllChildren(app.querySelector('.correo-ayuda')); $('copiar-correo').textContent = 'Pulsa Ctrl+C'; }
  };
  $('opinar').onclick = () => $('dlg-opinion').showModal();
  $('registro').onclick = async () => { $('e-registro').textContent = (await api.abrir_registro()).error || ''; };
}

/* ---- Clics ---- */
$('pliega').onclick = () => api && guardaPreferencias({menu: preferencias.menu === 'completo' ? 'iconos' : 'completo'});

document.addEventListener('click', async e => {
  if (!api) return;
  const b = e.target.closest('button');
  if (!b) { // toda la fila abre la ficha
    const fila = e.target.closest('li[data-ficha]:not(.buzon)');
    if (fila && !e.target.closest('input, label, a')) ficha(fila.dataset.ficha);
    return;
  }
  if (b.dataset.accion === 'segunda') {
    const r = await api.elegir_segunda();
    if (r.error) return preguntar('Esa carpeta no vale', r.error, 'Entendido', false, '');
    if (!r.carpeta) return;
    if (r.aviso) await preguntar('Segunda copia', r.aviso, 'Entendido', false, '');
    await carga();
    const s = await api.segunda_ahora();
    if (!s.error) trabajo();
  } else if (b.dataset.accion === 'segunda-ahora') {
    const r = await api.segunda_ahora();
    if (r.error) preguntar('Segunda copia', r.error, 'Entendido', false, ''); else trabajo();
  } else if (b.dataset.accion === 'migracion') migracion();
  else if (b.dataset.ir) ir(b.dataset.ir);
  else if (b.dataset.ficha) ficha(b.dataset.ficha);
  else if (b.dataset.oculta) {
    await guardaPreferencias({ocultos: [...preferencias.ocultos, b.dataset.oculta]});
    if (vuelta.vista === 'ficha') ficha(vuelta.id, '', true); else inicio(true);
  } else if (b.dataset.repite) {
    b.disabled = true;
    const x = datos.buzones.find(y => y.id === b.dataset.repite), r = await repetirSemana(x);
    if (r.no) b.disabled = false;
    else if (r.error) ficha(x.id, r.error);
    else if (vuelta.vista === 'ficha') ficha(x.id, 'Se copiará cada lunes.');
    else inicio(true);
  }
});

/* ---- Arranque ---- */
let arrancado = false;
async function arrancar() {
  if (arrancado || !window.pywebview || !window.pywebview.api || !window.pywebview.api.inicio) return;
  arrancado = true;
  api = window.pywebview.api;
  await carga();
  const t = await api.estado_trabajo();
  if (t.activo) trabajo(); else inicio();
  vigilaCola();
  mirarVersion(); // sin esperar: la pantalla no depende de internet
}
async function mirarVersion() {
  const r = preferencias.avisar_version === false ? {} : await api.hay_version();
  $('nueva-v').hidden = !r.version;
  if (r.version) $('nueva-v').textContent = `Hay una versión nueva: ${r.version}`;
}
$('nueva-v').onclick = () => api.abrir_descargas();
$('anio').textContent = new Date().getFullYear();
window.addEventListener('pywebviewready', arrancar);
arrancar();
