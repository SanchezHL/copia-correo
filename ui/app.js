'use strict';
const app = document.getElementById('app');
const $ = id => document.getElementById(id);
const esc = t => String(t ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const miles = n => (Number(n) || 0).toLocaleString('es-ES', {useGrouping: 'always'});
const plural = (n, uno, varios) => `${miles(n)} ${n === 1 ? uno : varios}`;
const tamano = b => b >= 1e9 ? (b / 1e9).toLocaleString('es-ES', {maximumFractionDigits: 1}) + ' GB' : Math.max(1, Math.round(b / 1e6)) + ' MB';
let api, datos = {buzones: [], destino: ''}, sondeo;

// quieto: un refresco solo, que no debe mover a quien está mirando
// para devolver el foco al mismo sitio al repintar
function senas(e) {
  if (!e || !app.contains(e)) return '';
  if (e.id) return '#' + CSS.escape(e.id);
  const d = [...e.attributes].filter(a => a.name.startsWith('data-') && a.name !== 'data-tip');
  return d.length ? e.localName + d.map(a => `[${a.name}="${CSS.escape(a.value)}"]`).join('') : '';
}

function pinta(html, quieto, ancha) {
  const foco = senas(document.activeElement);
  const mismo = quieto || /\[data-(ver|tipo|tema)=|^#(agrupa|act-b)$/.test(foco);
  clearTimeout(sondeo);
  $('lado').inert = false; // solo se bloquea mientras hay un trabajo en pantalla
  $('tip').hidden = true;
  const arriba = quieto ? app.scrollTop : 0;
  app.innerHTML = `<div class="pantalla${ancha ? ' ancha' : ''}">${html}</div>`;
  app.scrollTop = arriba;
  // «Volver» va en la cabecera, a la altura del logo
  const atras = app.querySelector('.pantalla > p:first-child > .volver');
  const sobra = atras && atras.parentElement.matches('p') ? atras.parentElement : null;
  $('atras').replaceChildren(...atras ? [atras] : []);
  if (sobra) sobra.remove();
  // con «Volver» es un paso de una sección: el título, donde en las secciones
  app.firstElementChild.classList.toggle('flujo', !!atras);
  ojos(app);
  const h = app.querySelector('h1');
  const antes = mismo && foco && app.querySelector(foco);
  if (antes) antes.focus({preventScroll: true});
  else if (h && !quieto) { h.tabIndex = -1; h.focus({preventScroll: true}); }
}

const OJO = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/><path class="raya" d="M4 4l16 16"/></svg>';

// el único control para ver una contraseña, en todos los campos
function ojos(donde) {
  for (const campo of donde.querySelectorAll('input[type=password]')) {
    const caja = document.createElement('span'), boton = document.createElement('button');
    caja.className = 'clave';
    boton.type = 'button';
    boton.className = 'ojo';
    boton.innerHTML = OJO;
    const pon = ver => {
      campo.type = ver ? 'text' : 'password';
      boton.setAttribute('aria-pressed', ver);
      boton.setAttribute('aria-label', ver ? 'Ocultar la contraseña' : 'Mostrar la contraseña');
      boton.dataset.tip = boton.getAttribute('aria-label');
    };
    boton.onclick = () => pon(campo.type === 'password');
    pon(false);
    campo.replaceWith(caja);
    caja.append(campo, boton);
  }
}

// correos de grandes proveedores: nunca están en Dinahosting
const PUBLICOS = /^(gmail|googlemail|outlook|hotmail|live|msn|yahoo|ymail|icloud|me|mac|aol|gmx|proton|protonmail|telefonica|movistar|orange|ono|vodafone|terra)\./;

// en Dinahosting el servidor lleva el dominio con guiones en vez de puntos
function sugerir(boton, correo) {
  const dominio = (correo.trim().toLowerCase().split('@')[1] || '');
  const vale = /^[a-z0-9-]+(\.[a-z0-9-]+)+$/.test(dominio) && !PUBLICOS.test(dominio);
  boton.hidden = !vale;
  boton.dataset.servidor = vale ? dominio.replace(/\./g, '-') + '.correoseguro.dinaserver.com' : '';
  boton.textContent = vale ? 'Usar ' + boton.dataset.servidor : '';
  boton.parentElement.hidden = !vale;
}

function fecha(iso) {
  if (!iso) return 'Nunca';
  const d = new Date(iso), hoy = new Date(), ayer = new Date(Date.now() - 864e5);
  const hora = d.toLocaleTimeString('es-ES', {hour: '2-digit', minute: '2-digit'});
  if (d.toDateString() === hoy.toDateString()) return 'Hoy ' + hora;
  if (d.toDateString() === ayer.toDateString()) return 'Ayer ' + hora;
  return d.toLocaleDateString('es-ES', {day: 'numeric', month: 'short', year: d.getFullYear() === hoy.getFullYear() ? undefined : 'numeric'});
}

const cuando = b => ({dia: `Cada día, ${b.hora}`, semana: `Lunes, ${b.hora}`, mes: `Día 1, ${b.hora}`}[b.repetir] || 'A mano');

// boton: el que confirma; no: el otro, o '' si solo se informa
function preguntar(titulo, texto, boton, conClave, no = 'Volver') {
  const d = $('dlg-pregunta');
  $('t-pregunta').textContent = titulo;
  $('p-pregunta').textContent = texto;
  $('si-pregunta').textContent = boton;
  $('c-pregunta').hidden = !conClave;
  $('no-pregunta').textContent = no;
  $('no-pregunta').hidden = !no;
  $('i-pregunta').value = '';
  $('i-pregunta').required = !!conClave;
  if ($('i-pregunta').type === 'text') $('i-pregunta').nextElementSibling.click();
  d.returnValue = 'no';
  d.showModal();
  if (!conClave && no) $('no-pregunta').focus(); // Intro no debe borrar ni parar nada
  return new Promise(res => d.addEventListener('close', () =>
    res(d.returnValue === 'si' ? (conClave ? $('i-pregunta').value : true) : null), {once: true}));
}

function error(donde, texto, campo) {
  donde.textContent = texto;
  donde.hidden = false;
  app.querySelectorAll('[aria-invalid]').forEach(e => e.removeAttribute('aria-invalid'));
  const c = campo && $(campo);
  if (c) { c.setAttribute('aria-invalid', 'true'); c.focus(); }
  donde.scrollIntoView({block: 'nearest'});
}

const quien = (correo, id) => `<p class="quien"${id ? ` id="${id}"` : ''}>${esc(correo)}</p>`;
function agendaTexto(r) {
  const partes = [];
  if (r.contactos != null) partes.push(plural(r.contactos, 'contacto', 'contactos'));
  if (r.calendarios != null) partes.push(plural(r.calendarios, 'cita', 'citas'));
  return partes.join(' y ');
}
const VOLVER = '<p><button class="icono volver" data-tip="Volver" aria-label="Volver" data-accion="volver"><svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19 12H5M11 6l-6 6 6 6"/></svg></button></p>';

// «Volver» a una sección concreta
const atrasA = (vista, nombre = 'Volver') => VOLVER.replace('data-accion="volver"', `data-accion="${vista}"`).replace(/Volver/g, nombre);

/* ---- Alta ---- */
const opcionesRepetir = v => [['no', 'No repetir'], ['dia', 'Cada día'], ['semana', 'Cada semana (lunes)'], ['mes', 'Cada mes (día 1)']]
  .map(([k, t]) => `<option value="${k}" ${k === v ? 'selected' : ''}>${t}</option>`).join('');

// lo escrito no se pierde por salir de la pantalla; la contraseña no se guarda
let borrador = {};
const DEL_BORRADOR = ['correo', 'destino', 'repetir', 'hora', 'servidor', 'puerto', 'usuario'];

let antesDeNuevo = '';
function nuevo() {
  seccion('nuevo');
  if (vuelta.vista !== 'nuevo') antesDeNuevo = ['buzones', 'inicio'].includes(vuelta.vista) ? vuelta.vista : '';
  vuelta = {vista: 'nuevo'};
  pinta(`${antesDeNuevo && datos.buzones.length ? atrasA(antesDeNuevo) : ''}${titulo('¿Qué buzón <em>copiamos</em>?', '', 'Escribe tu dirección y contraseña para hacer la primera copia.')}
    <form class="tarjeta" id="alta" novalidate>
      <label class="campo">Correo<input type="email" id="correo" placeholder="nombre@tuempresa.com" autocomplete="off" spellcheck="false"></label>
      <label class="campo">Contraseña<input type="password" id="clave" autocomplete="off"><small class="quieta">La misma con la que entras a tu correo.</small></label>
      <div class="nota" id="google" hidden><b>Es una cuenta de Google.</b> No uses tu contraseña de siempre:
        <ol><li>Activa la verificación en dos pasos.</li><li>Crea una «contraseña de aplicación».</li><li>Pégala aquí debajo.</li></ol>
        <button type="button" class="enlace" data-enlace="https://support.google.com/accounts/answer/185833?hl=es">Ver cómo se hace</button></div>
      <p class="nota" id="microsoft" hidden><b>Es una cuenta de Microsoft</b> (Outlook, Hotmail, Microsoft 365). Todavía no podemos copiarla. Escríbenos a hola@thebits.net y te ayudamos.</p>
      <label class="campo">Guardar la copia en<span class="pegado"><input type="text" id="destino" value="${esc(datos.destino)}" readonly><button type="button" class="btn claro" id="cambiar">Cambiar</button></span></label>
      <p class="nota" id="nube" hidden><b>Esa carpeta se sube a OneDrive.</b> Tu correo se subiría a internet, sin protección. Si no quieres, pulsa «Cambiar».</p>
      <label class="check"><input type="checkbox" id="recordar" checked> Recordar la contraseña en este ordenador</label>
      <label class="campo">Repetir la copia sola<select id="repetir">${opcionesRepetir('no')}</select></label>
      <label class="campo" id="c-hora">A las<input type="time" id="hora" value="09:00"></label>
      <p class="quieta">Se copian tus carpetas, correos y adjuntos, y los contactos y calendarios si tu servidor los ofrece.</p>
      <p class="error" id="fallo" role="alert" hidden></p>
      <button class="btn naranja ancho" id="crear">Crear copia</button>
      <p class="quieta" id="espera" role="status" hidden>Puede tardar unos minutos. No cierres la ventana.</p>
      <p class="pie"><button type="button" class="enlace" id="abrir" aria-expanded="false" aria-controls="avanzado">¿No entra? Datos del servidor</button> <button type="button" class="enlace" data-accion="varias">Varias cuentas a la vez</button></p>
      <div id="avanzado" hidden>
        <label class="campo">Servidor de correo<input type="text" id="servidor" placeholder="Automático" spellcheck="false"></label>
        <p class="pie sugerencia" hidden><button type="button" class="enlace" id="sugerido" hidden></button></p>
        <label class="campo">Puerto (normalmente 993)<input type="text" inputmode="numeric" id="puerto" value="993"></label>
        <label class="campo">Usuario, si no es el correo<input type="text" id="usuario" placeholder="Igual que el correo" spellcheck="false"></label>
      </div>
    </form>`);
  for (const k of DEL_BORRADOR) if (borrador[k] !== undefined) $(k).value = borrador[k];
  if (borrador.recordar === false) $('recordar').checked = false;
  $('alta').addEventListener('input', () => {
    for (const k of DEL_BORRADOR) borrador[k] = $(k).value;
    borrador.recordar = $('recordar').checked;
  });
  const avanzado = ver => { $('avanzado').hidden = !ver; $('abrir').setAttribute('aria-expanded', ver); };
  $('abrir').onclick = () => { avanzado($('avanzado').hidden); if (!$('avanzado').hidden) $('avanzado').scrollIntoView({block: 'nearest'}); };
  $('correo').oninput = () => sugerir($('sugerido'), $('correo').value);
  sugerir($('sugerido'), $('correo').value);
  $('sugerido').onclick = () => { $('servidor').value = borrador.servidor = $('sugerido').dataset.servidor; microsoft(); };
  const hora = () => $('c-hora').hidden = $('repetir').value === 'no';
  $('repetir').onchange = hora; hora();
  const nube = async () => { const si = await api.en_la_nube($('destino').value); if ($('nube')) $('nube').hidden = !si; };
  $('cambiar').onclick = async () => { const c = await api.elegir_carpeta($('destino').value); if (c) { $('destino').value = borrador.destino = c; nube(); } };
  let enviando = false;
  const microsoft = () => $('crear').disabled = enviando || (!$('microsoft').hidden && !$('servidor').value.trim());
  $('servidor').oninput = microsoft;
  let pedido = 0;
  $('correo').onchange = async () => {
    const n = ++pedido, tipo = await api.detectar($('correo').value.trim());
    if (n !== pedido || !$('google')) return;
    $('google').hidden = tipo !== 'google';
    $('microsoft').hidden = tipo !== 'microsoft';
    microsoft();
  };
  $('alta').onsubmit = async e => {
    e.preventDefault();
    const boton = $('crear');
    if (boton.disabled) return;
    enviando = boton.disabled = true; boton.textContent = 'Entrando en tu correo…'; $('fallo').hidden = true;
    $('lado').inert = true; $('espera').hidden = false;
    const otras = app.querySelector('[data-accion="varias"]');
    otras.disabled = true;
    const envio = {correo: $('correo').value, clave: $('clave').value, destino: $('destino').value,
      recordar: $('recordar').checked, repetir: $('repetir').value, hora: $('hora').value,
      servidor: $('servidor').value, puerto: $('puerto').value, usuario: $('usuario').value};
    const r = await api.alta(envio);
    if (!boton.isConnected) return;
    if (r.id) {
      borrador = {destino: borrador.destino}; // el siguiente buzón, a la misma carpeta
      if (r.aviso) await preguntar('No se ha podido programar', r.aviso + ' La copia se hace ahora igualmente.', 'Entendido', false, '');
      await copiar(r.id); return;
    }
    enviando = boton.disabled = false; boton.textContent = 'Crear copia';
    $('lado').inert = false; $('espera').hidden = true; otras.disabled = false;
    if (r.avanzado) avanzado(true);
    error($('fallo'), r.error, r.campo);
  };
  $('correo').focus();
  if ($('correo').value) $('correo').onchange();
  nube();
}

/* ---- Varias cuentas a la vez ---- */
let cuentas = '';
function varias(restaurando) {
  let carpeta = '';
  seccion(restaurando ? 'recuperar' : 'nuevo');
  pinta(`${VOLVER}<h1>Varias <em>cuentas</em></h1>
    <div class="fila centro pastillas"><button class="btn ${restaurando ? 'claro' : ''}" data-accion="varias">Hacer copia</button><button class="btn ${restaurando ? '' : 'claro'}" data-accion="varias-restaurar">Recuperar o cambiar de proveedor</button></div>
    <form class="tarjeta" id="varias" novalidate autocomplete="off">
      ${restaurando ? `<div class="campo">Carpeta con las copias<div class="fila"><button type="button" class="btn claro" id="elegir">Elegir carpeta</button></div><small class="quieta" id="elegida">La que tiene dentro una carpeta por dirección.</small></div>` : ''}
      <label class="campo">${restaurando ? 'Cuentas y contraseñas (vacío: todas, con las guardadas)' : 'Una cuenta por línea: correo y contraseña'}
        <textarea id="lista" class="secreta" rows="5" spellcheck="false" placeholder="ana@tuempresa.com  su-contraseña"></textarea></label>
      <label class="check"><input type="checkbox" id="ver"> Ver las contraseñas</label>
      ${restaurando ? `<label class="campo">Servidor nuevo, solo si cambias de hosting<input type="text" id="servidor" placeholder="mail.tuempresa.com" spellcheck="false"></label>
        <label class="campo">Qué<select id="que"><option value="todo">Todo lo guardado</option><option value="ultima">Lo que había en la última copia</option></select></label>`
    : `<label class="campo">Repetir la copia<select id="repetir">${opcionesRepetir('no')}</select></label>
        <label class="campo">A las<input type="time" id="hora" value="13:00"></label>
        <p class="quieta">Las contraseñas se guardan en el Administrador de credenciales de Windows, no en un archivo.</p>`}
      <p class="error" id="fallo" role="alert" hidden></p>
      <button class="btn naranja ancho" id="empezar">${restaurando ? 'Recuperar' : 'Añadir y copiar'}</button>
    </form>`);
  $('lista').value = cuentas;
  $('lista').oninput = () => { cuentas = $('lista').value; };
  $('ver').onchange = () => $('lista').classList.toggle('secreta', !$('ver').checked);
  if (restaurando) $('elegir').onclick = async () => {
    const elegida = await api.elegir_carpeta(datos.destino);
    if (elegida) { carpeta = elegida; $('elegida').textContent = elegida; }
  };
  $('varias').onsubmit = async e => {
    e.preventDefault();
    $('empezar').disabled = true;
    const r = restaurando
      ? await api.restaurar_varias({carpeta, lista: $('lista').value, servidor: $('servidor').value, que: $('que').value})
      : await api.alta_varias({lista: $('lista').value, repetir: $('repetir').value, hora: $('hora').value});
    if (r.error) { $('empezar').disabled = false; return error($('fallo'), r.error); }
    $('lista').value = cuentas = '';
    trabajo();
  };
}

/* ---- La cola, abajo a la derecha ---- */
// mientras se copia o se revisa se puede seguir usando el programa
const SIN_BLOQUEO = ['copia', 'todos', 'comprobacion'];
const HACIENDO = {copia: 'Copiando', todos: 'Copiando', comprobacion: 'Revisando', restauracion: 'Recuperando', restaurar_varias: 'Recuperando',
  liberar: 'Liberando espacio', importar: 'Importando', archivo: 'Archivando', segunda: 'Segunda copia', comparar: 'Comparando', mover: 'Moviendo'};
let sondeoCola, enPantalla = 0, colaPintada = '';

// lo que se pide mientras hay otra cosa en marcha se pone a la cola
const arranca = r => {
  if (!r.encolado) return trabajo();
  $('cola').classList.remove('plegada');
  $('cola-cabeza').setAttribute('aria-expanded', 'true');
  return vigilaCola();
};

async function vigilaCola() {
  clearTimeout(sondeoCola);
  if (!api.cola) return;
  const c = await api.cola();
  if (!c || !c.esperan) return;
  pintaCola(c);
  if (c.actual || c.esperan.length) sondeoCola = setTimeout(vigilaCola, 500);
}

function pintaCola({actual, esperan, hechos}) {
  // lo que bloquea la ventana ya se está viendo entero
  const aLaVista = actual && (!SIN_BLOQUEO.includes(actual.tipo) || actual.n === enPantalla && $('relleno'));
  const hay = esperan.length || hechos.length || (actual && !aLaVista);
  $('cola').hidden = !hay;
  document.body.classList.toggle('con-cola', !!hay);
  if (!hay) { colaPintada = ''; return; }
  const quien_ = t => t.correo || plural(t.cuantos || (t.ids || []).length, 'buzón', 'buzones');
  const firma = JSON.stringify([actual && actual.n, esperan.map(e => e.n), hechos.map(h => h.n)]);
  if (firma !== colaPintada) {
    colaPintada = firma;
    const titulo = actual ? `${HACIENDO[actual.tipo] || 'Trabajando'}${esperan.length ? ` · ${esperan.length} en espera` : ''}` : 'Terminado';
    $('cola-titulo').textContent = titulo;
    $('cola-lista').innerHTML = hechos.map(h => `<li class="${h.estado === 'bien' ? 'bien' : 'mal'}"><i aria-hidden="true">${h.estado === 'bien' ? '✓' : '!'}</i>
        <div><b>${esc(h.correo || 'Varios buzones')}</b><small>${h.estado === 'bien' ? 'Terminado' : h.estado === 'cancelada' ? 'Parado' : 'Hay algo que revisar'}</small></div>
        ${h.id ? `<button type="button" class="enlace" data-ficha="${h.id}">Ver</button>` : ''}</li>`).join('')
      + (actual ? `<li class="ahora"><i aria-hidden="true">›</i><div><button type="button" class="enlace" data-cola="ver" id="cola-quien"></button><small id="cola-paso"></small><span class="avance"><span id="cola-avance"></span></span></div>
        <button type="button" class="quita" data-cola="parar" aria-label="Parar" data-tip="Parar">×</button></li>` : '')
      + esperan.map(e => `<li><i aria-hidden="true">…</i><div><b>${esc(quien_(e))}</b><small>${e.tipo === 'comprobacion' ? 'Revisión en espera' : 'Copia en espera'}</small></div>
        <button type="button" class="quita" data-cola-quita="${e.n}" aria-label="Quitar de la cola" data-tip="Quitar de la cola">×</button></li>`).join('')
      + (hechos.length ? '<li class="pie-cola"><button type="button" class="enlace" data-cola="limpiar">Quitar lo terminado</button></li>' : '');
  }
  if (actual) {
    $('cola-quien').textContent = quien_(actual);
    $('cola-paso').textContent = actual.total ? actual.hechos >= actual.total ? 'Comprobando que está todo…' : `${miles(actual.hechos)} de ${miles(actual.total)}` : 'Preparando…';
    $('cola-avance').style.width = actual.total ? Math.min(100, actual.hechos / actual.total * 100) + '%' : '4%';
  }
}

$('cola').addEventListener('click', async e => {
  const b = e.target.closest('button');
  if (!b) return;
  if (b.id === 'cola-cabeza') return b.setAttribute('aria-expanded', !$('cola').classList.toggle('plegada'));
  if (b.dataset.cola === 'ver') { await trabajo(); }
  else if (b.dataset.cola === 'parar') { if (await preguntar('¿Paramos?', 'Lo ya hecho se conserva. Lo que espera en la cola sigue.', 'Parar', false, 'Seguir')) await api.cancelar(); }
  else if (b.dataset.cola === 'limpiar') await api.olvidar_hechos();
  else if (b.dataset.colaQuita) await api.quitar_cola(Number(b.dataset.colaQuita));
  else return;
  colaPintada = '';
  vigilaCola();
});

/* ---- Trabajo en marcha ---- */
async function copiar(id) {
  let r = await api.copiar(id);
  if (r.falta_clave) {
    const b = (await api.inicio()).buzones.find(x => x.id === id);
    const clave = await preguntar('Contraseña', `Escribe la de ${b.correo}.`, 'Copiar', true);
    if (!clave) return ficha(id);
    r = await api.copiar(id, clave);
  }
  if (r.error) { await ficha(id); const e = $('e-' + id); if (e) error(e, r.error); return; }
  if (r.encolado) await ficha(id, 'Puesto en la cola: empezará cuando acabe lo que está en marcha.');
  arranca(r);
}

async function trabajo() {
  const t0 = await api.estado_trabajo();
  if (t0.tipo === 'liberar') return trabajoLiberar(t0);
  if (t0.tipo === 'importar') return trabajoImportar(t0);
  const varias = t0.tipo === 'restaurar_varias', todos = t0.tipo === 'todos', copia = todos || t0.tipo === 'copia' || t0.tipo === 'archivo', repaso = t0.tipo === 'comprobacion';
  const otro = {segunda: 'Haciendo la <em>segunda copia</em>', comparar: '<em>Comparando</em> los dos servidores', archivo: 'La copia <em>final</em>', mover: '<em>Moviendo</em> la copia'}[t0.tipo];
  pinta(`<h1>${otro || (repaso ? 'Comprobando tu <em>copia</em>' : copia ? 'Copiando tu <em>correo</em>' : 'Recuperando tu <em>correo</em>')}</h1>
    ${quien(t0.correo, 'quien')}
    <div class="firma" aria-hidden="true"><div class="liquido libera" id="relleno"></div></div>
    <p class="cifra"><span id="hechos">0</span> <small id="total"></small></p>
    <p class="haciendo" id="haciendo" aria-live="polite">Preparando…</p>
    <div class="fila centro"><button class="btn claro" id="parar">${repaso ? 'Parar' : 'Cancelar'}</button></div>
    <p class="quieta">${t0.tipo === 'mover' ? 'La original no se quita hasta comprobar que la nueva está entera.' : t0.tipo === 'segunda' || t0.tipo === 'comparar' ? 'Solo se lee: el correo no se toca.' : repaso ? 'Se lee cada archivo guardado. No hace falta internet.' : copia ? 'Si cancelas, la próxima vez sigue donde se quedó.' : 'Si cancelas, lo ya subido se queda y no se repetirá.'}</p>`);
  const libre = SIN_BLOQUEO.includes(t0.tipo);
  $('lado').inert = !libre;
  enPantalla = t0.n || 0;
  if (libre) $('parar').insertAdjacentHTML('afterend', '<button class="btn claro" data-accion="inicio">Seguir usando el programa</button>');
  vigilaCola();
  $('parar').onclick = async () => {
    if (await preguntar('¿Paramos?', t0.tipo === 'mover' ? 'La copia que se está moviendo se queda donde estaba.' : repaso ? 'No se sabrá si la copia está bien.' : copia ? 'La copia quedará incompleta.' : 'La restauración quedará a medias.', 'Parar', false, 'Seguir')) {
      await api.cancelar();
      if ($('parar')) { $('parar').disabled = true; $('parar').textContent = 'Parando…'; }
    }
  };
  const mira = async () => {
    const t = await api.estado_trabajo(t0.n);
    if (!$('relleno') || enPantalla !== (t0.n || 0)) return;
    if (!t.activo) { $('lado').inert = false; if ($('dlg-pregunta').open) $('dlg-pregunta').close('no'); if (t.n && api.olvidar_hechos) api.olvidar_hechos(t.n); return t.tipo === 'segunda' || t.tipo === 'mover' ? resultadoTodos(t) : t.tipo === 'archivo' ? resultadoArchivo(t) : t.tipo === 'comparar' ? (resultadoComparar = t.resultado.comparados || [], migracion()) : todos || varias ? resultadoTodos(t) : repaso ? resultadoRepaso(t) : copia ? resultadoCopia(t) : resultadoRestauracion(t); }
    $('relleno').style.height = altura(t.total ? t.hechos / t.total : 0.001);
    if (todos || varias || otro) $('quien').textContent = t.correo;
    $('hechos').textContent = miles(t.hechos);
    $('total').textContent = t.total ? 'de ' + miles(t.total) : '';
    const nombre = (t.carpeta || '').replace(/^INBOX$/i, 'Entrada').replace(/^INBOX[./]/i, '');
    const texto = t.tipo === 'mover' ? 'Copiando y comparando archivos…' : t.segunda ? 'Actualizando la segunda copia…' : t.tipo === 'comparar' ? 'Contando correos…' : t.comprobando || (t.total && t.hechos >= t.total) ? 'Comprobando que está todo…' : nombre ? `${copia ? 'Guardando' : 'Restaurando'} ${nombre}` : 'Preparando…';
    if ($('haciendo').textContent !== texto) $('haciendo').textContent = texto;
    sondeo = setTimeout(mira, 300);
  };
  mira();
}

function trabajoImportar(t0) {
  pinta(`<h1>Importando tu <em>correo</em></h1>${quien(t0.correo)}
    <p class="cifra" id="hechos">0</p><p class="haciendo" id="haciendo" aria-live="polite">Leyendo el archivo…</p>
    <div class="fila centro"><button class="btn claro" id="parar">Cancelar</button></div>
    <p class="quieta">Solo se lee: el original no se toca.</p>`);
  $('lado').inert = true;
  $('parar').onclick = async () => { await api.cancelar(); if ($('parar')) { $('parar').disabled = true; $('parar').textContent = 'Parando…'; } };
  const mira = async () => {
    const t = await api.estado_trabajo();
    if (!$('parar')) return;
    if (!t.activo) { $('lado').inert = false; return resultadoImportar(t); }
    $('hechos').textContent = miles(t.hechos);
    if (t.carpeta) $('haciendo').textContent = t.carpeta.replace(/^INBOX$/i, 'Entrada');
    sondeo = setTimeout(mira, 300);
  };
  mira();
}

const lista = v => v.slice(0, 6).map(p => `<p>${p}</p>`).join('') + (v.length > 6 ? `<p>Y ${v.length - 6} más.</p>` : '');

async function resultadoCopia(t) {
  const r = t.resultado;
  datos = await api.inicio();
  const b = datos.buzones.find(x => x.id === t.id);
  if (r.estado === 'bien') {
    pinta(`<h1>Copia completa y <em>comprobada</em></h1>
      ${quien(t.correo)}
      <div class="firma hecha" aria-hidden="true"></div>
      <div class="tres"><div><b>${miles(r.correos)}</b>correos comprobados</div><div><b>${tamano(r.bytes)}</b>en tu ordenador</div><div><b>${esc(b ? cuando(b) : 'A mano')}</b>cuándo se copia</div></div>
      <p class="sub">${agendaTexto(r) ? `También ${agendaTexto(r)}.` : 'Este servidor no ofrece contactos ni calendarios: solo se ha copiado el correo.'}</p>
      <div class="fila centro"><button class="btn" data-ficha="${t.id}">Ver el buzón</button><button class="btn claro" data-accion="buscar" data-id="${t.id}">Ver los correos</button><button class="btn claro" data-accion="nuevo">Añadir otro buzón</button></div>
      <div class="otras"><button type="button" class="enlace" data-accion="abrir" data-id="${t.id}">Abrir carpeta</button> <button type="button" class="enlace" data-accion="inicio">Ir a Inicio</button></div>
      <p class="error" hidden id="e-${t.id}" role="alert"></p>
      ${r.perdidos ? `<p class="nota" style="margin-top:12px">${plural(r.perdidos, 'correo antiguo estaba dañado', 'correos antiguos estaban dañados')} y ya no está en el servidor: no se puede recuperar.</p>` : ''}
      <p class="quieta" style="overflow-wrap:anywhere">La copia no va cifrada: cuida quién usa este ordenador.</p>`);
    return;
  }
  const titulo = r.estado === 'cancelada' ? 'Copia <em>a medias</em>'
    : r.faltan === 1 ? 'Falta <em>1</em> correo' : r.faltan > 0 ? `Faltan <em>${miles(r.faltan)}</em> correos` : 'No se ha podido <em>copiar</em>';
  pinta(`<h1>${titulo}</h1>${quien(t.correo)}
    <div class="tarjeta buzon"><div class="marco mal" aria-hidden="true"></div><div>
      ${lista(r.problemas.map(p => `<b>${esc(p)}</b>`))}
      <p style="margin:6px 0 14px">${r.correos ? `${plural(r.correos, 'correo guardado', 'correos guardados')}. ` : ''}Al volver a intentarlo solo se descarga lo que falta.</p>
      <div class="fila"><button class="btn naranja" data-accion="copiar" data-id="${t.id}">Volver a intentar</button>
      <button class="btn claro" data-ficha="${t.id}">${r.clave_mal ? 'Cambiar contraseña' : 'Ver el buzón'}</button>
      <button class="btn claro" data-accion="inicio">Más tarde</button></div>
    </div></div>`);
}

async function resultadoTodos(t) {
  datos = await api.inicio();
  const r = t.resultado, vuelta = t.tipo === 'restaurar_varias', segunda_ = t.tipo === 'segunda', mover_ = t.tipo === 'mover';
  const arreglar = correo => {
    const b = datos.buzones.find(x => x.correo === correo);
    return b ? `<br><button type="button" class="btn claro mini" data-ficha="${b.id}">Arreglar</button>` : '';
  };
  pinta(`<h1>${r.estado === 'bien' ? mover_ ? 'Copias <em>movidas</em>' : segunda_ ? 'Segunda copia <em>al día</em>' : `Todos <em>${vuelta ? 'recuperados' : 'copiados'}</em>` : r.estado === 'cancelada' ? `${vuelta ? 'Recuperación' : 'Copia'} <em>parada</em>` : 'Hay algo que <em>revisar</em>'}</h1>
    <div class="tarjeta">${(r.buzones || []).map(b => `<p><b>${esc(b.correo)}</b><br>${b.estado === 'bien' ? (mover_ ? 'Movida.' : segunda_ ? 'Al día.' : vuelta ? plural(b.correos, 'correo recuperado', 'correos recuperados') : plural(b.correos, 'correo comprobado', 'correos comprobados')) : esc(b.problema || 'Se quedó a medias.') + arreglar(b.correo)}</p>`).join('')}
    ${(r.sin_clave || []).map(c => `<p><b>${esc(c)}</b><br>Sin copiar: falta su contraseña.${arreglar(c)}</p>`).join('')}
    ${(r.problemas || []).map(p => `<p>${esc(p)}</p>`).join('')}</div>
    <div class="fila centro">${!segunda_ && preferencias.migracion && preferencias.migracion.paso ? '<button class="btn naranja" data-accion="migracion">Seguir con el cambio</button>' : ''}<button class="btn" data-accion="buzones">Ver los buzones</button><button class="btn claro" data-accion="inicio">Ir a Inicio</button></div>`);
}

function resultadoRepaso(t) {
  const r = t.resultado, bien = r.estado === 'bien';
  pinta(`<h1>${bien ? 'Tu copia está <em>bien</em>' : r.estado === 'cancelada' ? 'Comprobación <em>parada</em>' : 'La copia tiene <em>problemas</em>'}</h1>
    ${quien(t.correo)}
    ${bien ? '<div class="firma hecha" aria-hidden="true"></div>' : ''}
    ${r.correos ? `<p class="sub">${plural(r.correos, 'correo leído', 'correos leídos')}</p>` : ''}
    ${r.problemas.length ? `<div class="tarjeta">${lista(r.problemas.map(esc))}<p>Pulsa «Volver a copiar»: recupera lo que siga en el servidor.</p></div>` : ''}
    <div class="fila centro">${r.problemas.length ? `<button class="btn naranja" data-accion="copiar" data-id="${t.id}">Volver a copiar</button>` : ''}
    <button class="btn ${r.problemas.length ? 'claro' : ''}" data-ficha="${t.id}">Volver al buzón</button></div>`);
}

function resultadoRestauracion(t) {
  const suyo = datos.buzones.find(b => b.correo === t.correo);
  const r = t.resultado, bien = r.estado === 'bien', nada = bien && !r.subidos;
  pinta(`<h1>${nada ? 'No faltaba <em>nada</em>' : bien ? 'Tu correo ha <em>vuelto</em>' : r.estado === 'cancelada' ? 'Recuperación <em>parada</em>' : 'No se ha podido <em>recuperar todo</em>'}</h1>
    ${quien(t.correo)}
    ${bien ? '<div class="firma hecha" aria-hidden="true"></div>' : ''}
    ${nada ? `<p class="sub">Todo lo de la copia ya está en el buzón. Para algo que borraste hace tiempo, pulsa «Recuperar» y elige «Todo lo guardado».</p>` : ''}
    ${r.subidos === undefined ? '' : `<div class="tres"><div><b>${miles(r.subidos)}</b>recuperados</div><div><b>${miles(r.omitidos)}</b>ya estaban</div><div><b>${miles(r.fallos)}</b>fallos</div></div>`}
    ${agendaTexto(r) ? `<p class="sub">También ${agendaTexto(r)}.</p>` : ''}
    ${(r.problemas || []).length ? `<div class="tarjeta">${lista(r.problemas.map(esc))}<p>Puedes repetirlo: no se duplica nada.</p></div>` : ''}
    <div class="fila centro">${bien ? '' : '<button class="btn naranja" data-accion="reintentar">Volver a intentar</button>'}
    ${suyo ? `<button class="btn ${bien ? '' : 'claro'}" data-ficha="${suyo.id}">Ver el buzón</button>` : ''}
    ${bien ? '<button class="btn claro" data-accion="restaurar">Recuperar otra cosa</button>' : ''}<button class="btn claro" data-accion="inicio">Ir a Inicio</button></div>`);
}

/* ---- Recuperar ---- */
let intento = null; // lo último que se pidió, para repetirlo sin rellenar nada
async function restaurar(id, previo) {
  datos = await api.inicio();
  seccion('recuperar');
  const e = previo || {origen: id || (datos.buzones[0] || {}).id || '', correo: '', clave: '', que: 'ultima', servidor: '', otra: null};
  if (!previo) e.correo = (datos.buzones.find(b => b.id === e.origen) || {}).correo || '';
  let otraClave = !!e.otraClave;
  // la contraseña guardada solo sirve para su propio servidor
  const conocido = () => datos.buzones.find(b => b.correo === $('correo').value.trim().toLowerCase() && b.tiene_clave
    && ['', b.servidor].includes($('servidor').value.trim()));
  const guardado = () => !otraClave && conocido();
  pinta(`${VOLVER}<h1>Recupera tu <em>correo</em></h1>
    <form class="tarjeta" id="devolver" novalidate>
      ${!datos.buzones.length && !e.otra ? '<div class="campo">Tu copia<div class="fila"><button type="button" class="btn claro" id="buscar">Elegir la carpeta de tu copia</button></div></div>' : ''}
      <label class="campo" id="c-origen">Qué copia<select id="origen">
        ${datos.buzones.map(b => `<option value="${b.id}">${esc(b.correo)}</option>`).join('')}
        ${e.otra ? `<option value="otra">${esc(e.otra.carpeta)}</option>` : ''}
      </select></label>
      <label class="campo">¿A qué buzón?<input type="email" id="correo" value="${esc(e.correo)}" spellcheck="false" autocomplete="off"></label>
      <p class="nota" id="distinto" hidden><b>Es un buzón distinto</b> al de la copia. Comprueba que es el que quieres.</p>
      <p class="pie" id="p-otra" style="margin:-6px 0 12px" hidden><button type="button" class="enlace" id="otra-clave">Usar otra contraseña</button></p>
      <label class="campo" id="c-clave">Contraseña de ese buzón<input type="password" id="clave" value="${esc(e.clave)}" autocomplete="off"></label>
      ${e.solo ? `<p class="nota"><b>${plural(e.cuantos, 'correo elegido', 'correos elegidos')}</b> en la búsqueda. Vuelven a su carpeta.</p>` : ''}
      <fieldset class="opciones" ${e.solo ? 'hidden' : ''}><legend>Qué recuperar</legend>
        <label><input type="radio" name="que" value="ultima"><b>Como estaba</b>en la última copia</label>
        <label><input type="radio" name="que" value="todo"><b>Todo lo guardado</b>también lo que borraste</label>
      </fieldset>
      <p class="nota" id="ojo" hidden>Volverán correos borrados, spam incluido, y alguno puede salir en dos carpetas.</p>
      <details style="margin-bottom:10px" id="d-elegir" ${e.solo ? 'hidden' : ''}><summary class="enlace">Carpetas y fechas</summary>
        <div class="par"><label class="campo">Desde<input type="date" id="desde" value="${esc(e.desde || '')}"></label>
        <label class="campo">Hasta<input type="date" id="hasta" value="${esc(e.hasta || '')}"></label></div>
        <div class="cabecera"><b>Carpetas</b><button type="button" class="enlace" id="r-todas">Marcar todas</button></div>
        <ul class="filas" id="r-filas"></ul></details>
      <details style="margin-bottom:14px"><summary class="enlace">${e.solo ? 'Otro servidor' : 'Otra copia o servidor'}</summary>
      ${datos.buzones.length || e.otra ? `<p class="pie" style="margin:4px 0 12px" ${e.solo ? 'hidden' : ''}><button type="button" class="enlace" id="buscar">Elegir otra carpeta</button></p>` : ''}
        <label class="campo">Servidor de correo del destino<input type="text" id="servidor" value="${esc(e.servidor)}" placeholder="Automático" spellcheck="false"></label>
        <p class="pie sugerencia" hidden><button type="button" class="enlace" id="sugerido" hidden></button></p></details>
      <p class="error" id="fallo" role="alert" hidden></p>
      <button class="btn naranja ancho">Continuar</button>
    </form>`);
  const f = $('devolver');
  const sinCopia = !datos.buzones.length && !e.otra;
  if (!sinCopia) $('origen').value = e.origen;
  $('d-elegir').hidden = !!e.solo || sinCopia;
  f.que.value = e.que;
  $('c-origen').hidden = !!e.solo || sinCopia || (datos.buzones.length === 1 && !e.otra); // una sola copia: nada que elegir
  const correoDeLaCopia = () => e.origen === 'otra' ? e.otra.correo : (datos.buzones.find(b => b.id === e.origen) || {}).correo;
  const revisa = () => {
    $('ojo').hidden = !!e.solo || f.que.value !== 'todo';
    const c = $('correo').value.trim().toLowerCase(), o = correoDeLaCopia();
    $('distinto').hidden = !c || !o || !o.includes('@') || c === o;  // lo importado no es un buzón
    $('c-clave').hidden = !!guardado();
    $('p-otra').hidden = !guardado();
  };
  // qué carpetas y fechas: por defecto, todo
  let plan = null, fuera = new Set(e.fuera || []);
  const entre = () => [$('desde').value ? segundos(new Date($('desde').value + 'T00:00:00')) : null,
    $('hasta').value ? segundos(new Date($('hasta').value + 'T00:00:00')) + 86400 : null];
  const dentro = m => { const [a, z] = entre(); return (a === null && z === null) || (m[0] !== null && (a === null || m[0] >= a) && (z === null || m[0] < z)); };
  const cuantosDe = c => c.correos.filter(m => (f.que.value === 'todo' || m[1]) && dentro(m)).length;
  const pintaCarpetas = () => {
    if (!plan || !$('r-filas')) return;
    $('r-filas').innerHTML = arbolArchivo(plan,(c, i) => `<li><label class="check"><input type="checkbox" data-r="${i}" ${fuera.has(c.dir) ? '' : 'checked'}><span>${esc(c.nombre)}</span><small>${miles(cuantosDe(c))}</small></label></li>`).html;
  };
  const cargaPlan = async () => {
    const b = datos.buzones.find(x => x.id === $('origen').value);
    const carpeta = $('origen').value === 'otra' ? e.otra.carpeta : b && b.carpeta;
    plan = null;
    if (!carpeta || e.solo) return;
    const r = await api.restaurar_plan(carpeta);
    if (!r.error) { plan = r.carpetas; pintaCarpetas(); }
  };
  $('d-elegir').ontoggle = () => { if ($('d-elegir').open && !plan) cargaPlan(); };
  $('r-filas').onchange = ev => { const c = plan[ev.target.dataset.r]; ev.target.checked ? fuera.delete(c.dir) : fuera.add(c.dir); };
  $('r-todas').onclick = () => { fuera = new Set(); pintaCarpetas(); };
  if (e.desde || e.hasta || fuera.size) { $('d-elegir').open = true; cargaPlan(); }
  f.addEventListener('input', ev => { if (ev.target.matches('#desde, #hasta, [name=que]')) pintaCarpetas(); });
  f.oninput = () => { sugerir($('sugerido'), $('correo').value); revisa(); };
  $('sugerido').onclick = () => { $('servidor').value = $('sugerido').dataset.servidor; revisa(); };
  sugerir($('sugerido'), $('correo').value);
  $('otra-clave').onclick = () => { otraClave = true; revisa(); $('clave').focus(); };
  $('origen').onchange = () => { plan = null; fuera = new Set(); $('d-elegir').open = false; e.origen = $('origen').value; $('correo').value = correoDeLaCopia() || ''; $('clave').value = ''; revisa(); };
  // la contraseña escrita es de un buzón: si cambia el destino, se borra
  $('correo').onchange = () => { $('clave').value = ''; otraClave = false; revisa(); };
  $('buscar').onclick = async () => {
    const carpeta = await api.elegir_carpeta(datos.destino);
    if (!carpeta) return;
    const r = await api.mirar_copia(carpeta);
    if (r.error) return error($('fallo'), r.error);
    restaurar(null, {origen: 'otra', otra: r, correo: r.correo.includes('@') ? r.correo : '', clave: '', que: f.que.value, servidor: $('servidor').value});
  };
  revisa();
  f.onsubmit = async ev => {
    ev.preventDefault();
    Object.assign(e, {origen: $('origen').value, correo: $('correo').value.trim(), clave: guardado() ? '' : $('clave').value,
      que: f.que.value, servidor: $('servidor').value.trim(), otraClave,
      desde: $('desde').value, hasta: $('hasta').value, fuera: [...fuera]});
    const b = datos.buzones.find(x => x.id === e.origen);
    const carpeta = e.origen === 'otra' ? e.otra.carpeta : b && b.carpeta;
    if (!carpeta) return error($('fallo'), 'Elige qué copia quieres recuperar.');
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(e.correo)) return error($('fallo'), 'Escribe el correo de destino completo.', 'correo');
    if (!guardado() && !e.clave) return error($('fallo'), 'Escribe la contraseña del buzón de destino.', 'clave');
    const m = await api.mirar_copia(carpeta);
    if (m.error) return error($('fallo'), m.error);
    const todo = e.que === 'todo' || !m.hay_ultima;
    let solo = e.solo, cuantos = e.solo ? e.cuantos : todo ? m.todo : m.ultima, desde = null, hasta = null;
    if (!e.solo && (e.desde || e.hasta || fuera.size)) {
      if (!plan) await cargaPlan();
      if (!plan) return error($('fallo'), 'No se han podido leer las carpetas de la copia.');
      [desde, hasta] = entre();
      const elegidas = plan.filter(c => !fuera.has(c.dir));
      cuantos = elegidas.reduce((s, c) => s + cuantosDe(c), 0);
      if (!cuantos) return error($('fallo'), 'Con esas carpetas y fechas no hay nada que recuperar.');
      if (fuera.size) solo = elegidas.map(c => ({dir: c.dir}));
    }
    const otroBuzon = (correoDeLaCopia() || '').includes('@') && e.correo.toLowerCase() !== correoDeLaCopia();
    pinta(`<h1>¿Lo <em>recuperamos</em>?</h1>
      <div class="tarjeta" style="text-align:center"><p class="cifra">${miles(cuantos)}</p><p>${cuantos === 1 ? 'correo' : 'correos'} a</p>
      <p style="font-size:var(--t-sub);font-weight:600;overflow-wrap:anywhere">${esc(e.correo)}</p>
      ${otroBuzon ? `<p class="nota" style="margin-top:12px"><b>Ojo:</b> no es el buzón de la copia (${esc(correoDeLaCopia())}).</p>` : ''}
      ${!e.solo && e.que === 'ultima' && !m.hay_ultima ? '<p class="nota" style="margin-top:12px">Esta copia es antigua: solo se puede recuperar todo lo guardado.</p>' : ''}
      <p style="color:var(--tb-gray-600);margin-top:10px">No se borra nada de ese buzón ni se repite lo que ya tiene.</p></div>
      <p class="error" id="fallo" role="alert" hidden></p>
      <div class="fila centro"><button class="btn naranja" id="si">Recuperar</button><button class="btn claro" id="atras">Atrás</button></div>`);
    $('atras').onclick = () => restaurar(null, e);
    $('si').onclick = async () => {
      $('si').disabled = true;
      intento = {...e};
      const r = await api.restaurar({carpeta, correo: e.correo, clave: e.clave, que: todo ? 'todo' : 'ultima', servidor: e.servidor, solo, desde, hasta});
      if (r.error) { $('si').disabled = false; return error($('fallo'), r.error); }
      trabajo();
    };
  };
}

/* ---- Buscar en la copia ---- */
let externo;
async function explorar(id, remoto) {
  datos = await api.inicio();
  if (remoto) externo = {...remoto, id};
  const b = id === 'nas' ? externo : [...datos.buzones, ...(datos.importados || [])].find(x => x.id === id);
  if (!b) return inicio();
  seccion('buscar');
  vuelta = {vista:'buscar'};
  return visor(b);
}

// de un archivo importado no se sabe el buzón: se restaura como «otra copia»
async function restaurarDe(b, solo, cuantos) {
  vuelta = {vista: 'explorar', id: b.id};
  const suya = datos.buzones.includes(b);
  const otra = suya ? null : await api.mirar_copia(b.carpeta);
  restaurar(null, {origen: suya ? b.id : 'otra', correo: suya ? b.correo : '', clave: '', que: 'todo', servidor: '', otra, solo, cuantos});
}

async function abrirCorreo(b, m) {
  const quien = {carpeta: b.carpeta, dir: m.dir, clave: m.clave};
  const c = await api.ver(quien);
  if (c.error) return error($('fallo'), c.error);
  $('v-asunto').textContent = c.asunto || '(sin asunto)';
  $('v-datos').textContent = `De: ${c.de}\nPara: ${c.para}\n${c.fecha}` + (c.adjuntos.length ? `\nAdjuntos: ${c.adjuntos.join(', ')}` : '');
  $('v-texto').textContent = c.texto || '(sin texto)';
  $('v-fallo').hidden = true;
  $('v-abrir').onclick = async () => { const r = await api.abrir_correo(quien); if (r.error) error($('v-fallo'), r.error); };
  $('v-restaurar').onclick = () => { $('dlg-correo').close(); restaurarDe(b, [{dir: m.dir, clave: m.clave}], 1); };
  $('dlg-correo').showModal();
}

/* ---- Historial ---- */
function textoSuceso(s) {
  const mal = s.estado !== 'bien';
  if (s.tipo === 'borrado_copia') return s.todo ? 'Copia borrada de este ordenador' : `${plural(s.borrados, 'correo vencido borrado', 'correos vencidos borrados')} de la copia`;
  return s.tipo === 'copia' ? (mal ? (s.estado === 'cancelada' ? 'Copia parada' : 'Copia incompleta') : `Copia correcta · ${plural(s.correos, 'correo', 'correos')}${s.contactos != null || s.citas != null ? ', ' + agendaTexto({contactos: s.contactos, calendarios: s.citas}) : ''}`)
    : s.tipo === 'comprobacion' ? (mal ? 'Comprobación con problemas' : `Copia comprobada · ${plural(s.correos, 'correo', 'correos')}`)
    : s.tipo === 'restauracion' ? `${plural(s.subidos, 'correo recuperado', 'correos recuperados')} en ${s.destino}${s.fallos ? ` · ${plural(s.fallos, 'fallo', 'fallos')}` : ''}`
    : `${s.automatica ? 'Limpieza automática: ' : ''}${plural(s.borrados, 'correo borrado', 'correos borrados')} del servidor · ${s.borrados ? tamano(s.bytes) : '0 MB'}`;
}
function suceso(s) {
  const mal = s.estado !== 'bien';
  return `<li class="${mal ? 'mal' : ''}"><div><b>${esc(textoSuceso(s))}</b>${mal && s.problema ? `<span>${esc(s.problema)}</span>` : ''}<small>${esc(fecha(s.fecha))}</small></div></li>`;
}

document.addEventListener('click', async e => {
  const b = e.target.closest('button');
  if (!b || !api) return;
  const {accion, id, enlace} = b.dataset;
  if ('cerrar' in b.dataset) b.closest('dialog').close();
  if (enlace) api.abrir_enlace(enlace);
  if (accion === 'inicio') inicio();
  else if (accion === 'volver') volver();
  else if (accion === 'atras-importar') ir(antesDeImportar);
  else if (accion === 'buzones') buzones(false, b.dataset.filtro || '');
  else if (accion === 'actividad') actividad();
  else if (accion === 'nuevo') nuevo();
  else if (accion === 'varias') varias(false);
  else if (accion === 'varias-restaurar') varias(true);
  else if (accion === 'copiar') { b.disabled = true; copiar(id); }
  else if (accion === 'restaurar') restaurar(id);
  else if (accion === 'reintentar' && intento && intento.devolver) {
    const r = await api.devolver(intento.devolver);
    if (r.error) ficha(intento.devolver, r.error); else trabajo();
  } else if (accion === 'reintentar') restaurar(null, intento || undefined);
  else if (accion === 'liberar') { b.disabled = true; liberarEspacio(id); }
  else if (accion === 'buscar') explorar(id);
  else if (accion === 'importar') importarCorreo();
  else if (b.dataset.importado) quitarImportado(b.dataset.importado);
  else if (accion === 'todos') { b.disabled = true; const r = await api.copiar_todos(); if (r.error) { b.disabled = false; b.textContent = r.error; } else arranca(r); }
  else if (accion === 'comprobar') {
    const r = await api.comprobar(id);
    if (!r.error) arranca(r); else if ($('e-' + id)) error($('e-' + id), r.error);
  }
  else if (accion === 'abrir') { const r = await api.abrir_carpeta(id); if (r.error && $('e-' + id)) error($('e-' + id), r.error); }
});

ojos($('dlg-pregunta'));
// soltar un enlace o un archivo sobre la ventana no debe cambiar de página
for (const tipo of ['dragover', 'drop']) document.addEventListener(tipo, e => e.preventDefault());
$('enviar-opinion').onclick = async () => {
  if (!api) return;
  const r = await api.enviar_opinion($('i-opinion').value);
  $('e-opinion').textContent = r.error || 'Revisa tu correo y pulsa enviar. Si no se ha abierto, usa «Copiar texto».';
};
$('copiar-opinion').onclick = async () => {
  try { await navigator.clipboard.writeText($('i-opinion').value); $('e-opinion').textContent = 'Copiado. Pégalo en un correo a hola@thebits.net.'; }
  catch { $('i-opinion').select(); $('e-opinion').textContent = 'Pulsa Ctrl+C y pégalo en un correo a hola@thebits.net.'; }
};

// un fallo inesperado no puede dejar la pantalla esperando para siempre
window.addEventListener('unhandledrejection', () => {
  if (!api) return;
  pinta(`<h1>Algo ha <em>fallado</em></h1><p class="sub">Tus copias siguen en su sitio.</p>
    <div class="fila centro"><button class="btn" data-accion="inicio">Volver al inicio</button></div>`);
});
