'use strict';

// Los separadores pertenecen al servidor. Un punto literal no crea una rama.
function arbolArchivo(filas, pintar) {
  const raiz = new Map(), rutas = [];
  filas.forEach((c, i) => {
    let rama = raiz;
    const partes = [];
    for (const nombre of c.partes || [c.nombre]) {
      partes.push(nombre);
      if (!rama.has(nombre)) rama.set(nombre, {hijos:new Map(), partes:[...partes], n:0});
      const nodo = rama.get(nombre);
      nodo.n += c.n || 0;
      rama = nodo.hijos;
      if (partes.length === (c.partes || [c.nombre]).length) nodo.i = i;
    }
  });
  const pintarNivel = rama => [...rama].sort(([a],[b]) => a.localeCompare(b,'es')).map(([nombre,nodo]) => {
    const k = rutas.push(nodo.partes)-1;
    const titulo = nombre.toUpperCase()==='INBOX' ? 'Entrada' : nombre;
    const item = pintar ? nodo.i == null ? esc(titulo) : pintar({...filas[nodo.i],nombre:titulo},nodo.i)
      : `<button data-ruta="${k}">${esc(titulo)} <small>${miles(nodo.n)}</small></button>`;
    return nodo.hijos.size ? `<details open><summary>${item}</summary><div class="rama">${pintarNivel(nodo.hijos)}</div></details>` : item;
  }).join('');
  return {html:pintarNivel(raiz), rutas};
}

async function abrirNas() {
  const carpeta = await api.elegir_carpeta();
  if (!carpeta) return;
  const r = await api.mirar_copia(carpeta);
  if (r.error) return alert(r.error);
  await explorar('nas', r);
}

async function visor(b) {
  const campos = {de:'Remitente',para:'Destinatario',asunto:'Asunto',cuerpo:'Contenido',archivo:'Nombre del adjunto',
    desde:'Desde',hasta:'Hasta',minimo:'Mín. MB',maximo:'Máx. MB'};
  pinta(`${VOLVER}<section id="archivo">
    <div class="a-cab"><h1>Archivo</h1><span>${esc(b.correo)}</span>
    <button class="enlace" id="a-nas">Abrir NAS</button><button class="btn mini claro" id="a-act">Actualizar índice</button></div>
    <form id="a-form"><div class="a-cab"><input type="search" name="texto" aria-label="Buscar" placeholder="Buscar en mensajes, personas y nombres de adjuntos…">
    <button type="button" class="btn claro" id="a-fil">Filtros</button><button type="reset" class="enlace">Limpiar</button></div>
    <div id="a-mas" hidden>${Object.entries(campos).map(([k,v])=>`<label>${v}<input name="${k}" type="${['desde','hasta'].includes(k)?'date':['minimo','maximo'].includes(k)?'number':'text'}"></label>`).join('')}
    <label><input name="destacado" type="checkbox"> Con bandera</label>
    <label><input name="adjuntos" type="checkbox"> Con adjuntos</label>
    <label><input name="borrados" type="checkbox"> Solo en la copia</label></div></form>
    <div class="a-cab a-info"><strong id="a-total"></strong><span role="status" id="a-estado"></span>
    <button id="a-rec" class="enlace" hidden></button>
    <button id="a-prev" aria-label="Página anterior" disabled>‹</button><span id="a-pag"></span><button id="a-next" aria-label="Página siguiente" disabled>›</button></div>
    <div class="a-panel"><aside id="a-arbol"></aside><section id="a-lista"></section>
    <article id="a-lector">Selecciona un mensaje para leerlo.</article></div></section>`,false,true);
  const panel = $('archivo'), form = $('a-form'), estado = $('a-estado'), lista = $('a-lista'), lector = $('a-lector');
  const marcados = new Map();
  let partes=[], pagina=0, turno=0, lectura=0, espera, arbol='', favoritos=[];
  try { favoritos = JSON.parse(localStorage.getItem('fav:'+b.carpeta)||'[]'); } catch {}
  function seleccion() {
    $('a-rec').hidden = !marcados.size;
    $('a-rec').textContent = 'Recuperar ('+marcados.size+')';
  }
  $('a-rec').onclick = () => restaurarDe(b,[...marcados.values()],marcados.size);
  $('a-nas').onclick = abrirNas;
  async function ver(m, boton) {
    const id = ++lectura, clave = {carpeta:b.carpeta,dir:m.dir,clave:m.clave};
    lista.querySelectorAll('button').forEach(x=>x.classList.toggle('elegido',x===boton));
    lector.textContent = 'Abriendo mensaje…';
    const c = await api.ver_indexado(clave);
    if (lectura!==id || !panel.isConnected) return;
    if (c.error) { lector.textContent = c.error; return; }
    lector.innerHTML = `<h2>${esc(c.asunto || '(sin asunto)')}</h2><b>${esc(c.de)}</b>
      <p>Para ${esc(c.para)}<br>${esc(c.fecha)}</p>
      <div class="a-acciones"><button data-op="abrir" title="Reenvía desde tu cliente de correo">Abrir / reenviar</button>
      <button data-op="responder">Responder</button><button data-op="eml">Exportar EML</button>
      <button data-op="restaurar">Restaurar</button></div>
      ${c.adjuntos.length?`<button data-op="adjuntos">Guardar adjuntos · ${esc(c.adjuntos.join(', '))}</button>`:''}
      <p role="status"></p><div class="a-mensaje"></div>`;
    lector.scrollTop=0;
    const cuerpo=lector.querySelector('.a-mensaje');
    // El servidor local ha reconstruido una lista cerrada de etiquetas sin atributos.
    if (c.html) cuerpo.innerHTML=c.html;
    else { cuerpo.style.whiteSpace='pre-wrap'; cuerpo.textContent=c.texto || '(sin texto)'; }
    for (const btn of lector.querySelectorAll('[data-op]')) btn.onclick=async()=>{
      if (btn.dataset.op==='restaurar') return restaurarDe(b,[clave],1);
      const r=await api.accion_archivo(clave,btn.dataset.op);
      if (id===lectura) lector.querySelector('[role=status]').textContent=r.error || (r.n?'Guardados: '+r.n:'');
    };
  }
  async function buscarPagina() {
    const id=++turno, f=Object.fromEntries(new FormData(form));
    for (const k of ['desde','hasta']) if (f[k]) {
      const fecha=new Date(f[k]+'T00:00:00');
      if (k==='hasta') fecha.setDate(fecha.getDate()+1);
      f[k]=fecha.getTime()/1000;
    }
    for (const k of ['minimo','maximo']) if (f[k]) f[k]=Number(f[k])*1e6;
    const r=await api.consultar_indice(b.carpeta,{...f,partes,pagina});
    if (id!==turno || !panel.isConnected) return;
    if (r.error) { estado.textContent=r.error; return; }
    const firma=JSON.stringify([r.carpetas,favoritos]);
    if (firma!==arbol) {
      arbol=firma;
      const t=arbolArchivo(r.carpetas);
      $('a-arbol').innerHTML=`<button data-ruta="-1">Todas las carpetas</button>
        ${favoritos.map(p=>`<button data-ruta="${t.rutas.push(p)-1}">★ ${esc(p.join(' / '))}</button>`).join('')}
        <hr>${t.html}<hr><button id="a-fav">★ Añadir / quitar favorita</button>`;
      for (const x of $('a-arbol').querySelectorAll('[data-ruta]')) {
        x.onclick=e=>{ e.preventDefault(); partes=t.rutas[x.dataset.ruta]||[]; pagina=0; buscarPagina(); };
        x.dataset.partes=JSON.stringify(t.rutas[x.dataset.ruta]||[]);
      }
      $('a-fav').onclick=()=>{
        if (!partes.length) return;
        const resto=favoritos.filter(p=>JSON.stringify(p)!==JSON.stringify(partes));
        favoritos=resto.length===favoritos.length?[...resto,partes]:resto;
        try { localStorage.setItem('fav:'+b.carpeta,JSON.stringify(favoritos)); } catch {}
        buscarPagina();
      };
    }
    for (const x of $('a-arbol').querySelectorAll('[data-ruta]')) x.classList.toggle('elegido',x.dataset.partes===JSON.stringify(partes));
    $('a-total').textContent=plural(r.total,'mensaje','mensajes');
    $('a-prev').disabled=!pagina;
    $('a-next').disabled=(pagina+1)*60>=r.total;
    $('a-pag').textContent=(r.total?pagina+1:0)+' / '+Math.ceil(r.total/60);
    const nombres=new Map(r.carpetas.map(c=>[c.id,c.partes.join(' / ')]));
    lista.innerHTML=r.correos.map((m,i)=>`<div><input type="checkbox" aria-label="Seleccionar ${esc(m.asunto)}">
      <button data-i="${i}"><strong>${m.destacado?'★ ':''}${esc(m.de||'Sin remitente')}</strong>
      <span>${m.adjuntos?'📎 ':''}${esc(m.asunto||'(sin asunto)')}</span>
      <small>${m.fecha?new Date(m.fecha).toLocaleDateString('es-ES'):''} · ${miles(Math.ceil(m.bytes/1024))} KB · ${esc(nombres.get(m.dir))}${m.borrado?' · Solo copia':''}</small></button></div>`).join('') || '<p>Sin resultados</p>';
    lista.scrollTop=0;
    for (const btn of lista.querySelectorAll('button')) {
      const m=r.correos[btn.dataset.i], key=JSON.stringify([m.dir,m.clave]), check=btn.previousElementSibling;
      check.checked=marcados.has(key);
      check.onchange=()=>{ if(check.checked) marcados.set(key,{dir:m.dir,clave:m.clave}); else marcados.delete(key); seleccion(); };
      btn.onclick=()=>ver(m,btn);
    }
    ++lectura;
    lector.textContent='Selecciona un mensaje para leerlo.';
  }
  async function actualizar() {
    const btn=$('a-act');
    btn.disabled=true;
    estado.textContent='Comprobando el archivo…';
    const reloj=setInterval(async()=>{estado.textContent='Indexando · '+miles(await api.progreso_indice())+' nuevos';},1500);
    try {
      const r=await api.actualizar_indice(b.carpeta);
      if (!panel.isConnected) return;
      if (r.nuevos || !lista.children.length || !lector.querySelector('h2')) await buscarPagina();
      estado.textContent=r.error || 'Índice al día · '+plural(r.nuevos,'nuevo','nuevos');
    } finally {clearInterval(reloj);btn.disabled=false;}
  }
  $('a-act').onclick=actualizar;
  $('a-fil').onclick=()=>$('a-mas').hidden=!$('a-mas').hidden;
  $('a-prev').onclick=()=>{pagina--;buscarPagina();};
  $('a-next').onclick=()=>{pagina++;buscarPagina();};
  form.onsubmit=e=>e.preventDefault();
  form.onreset=()=>{partes=[];form.oninput();};
  form.oninput=()=>{clearTimeout(espera);pagina=0;espera=setTimeout(buscarPagina,220);};
  await buscarPagina();
  if (panel.isConnected && !b.demo) actualizar();
}
