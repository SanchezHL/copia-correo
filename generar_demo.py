"""Empaquetar una demostración navegable con datos ficticios."""
import base64
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from prueba_local import preparar, Demo

ui = Path(__file__).parent / "ui"
with TemporaryDirectory() as t:
    base = Path(t)/"datosMuestraArchivo"
    preparar(base)
    a = Demo(base)
    a.actualizar_indice("")
    resultados = a.consultar_indice("",{})
    for m in resultados["correos"]:
        m["detalle"] = a.ver_indexado(m)
html = (ui/"prueba.html").read_text(encoding="utf8")
html = html.replace("script-src 'self'", "script-src 'unsafe-inline'").replace('src="logo.svg"', 'src="data:image/svg+xml;base64,'+base64.b64encode((ui/"logo.svg").read_bytes()).decode()+'"')
html = re.sub(r'<link rel="stylesheet" href="(.*?)">',lambda m:'<style>'+(ui/m[1]).read_text(encoding="utf8")+'</style>',html)
html = re.sub(r'<script src="(.*?)"></script>',lambda m:'<script>'+(ui/m[1]).read_text(encoding="utf8")+'</script>',html)
script = """
const datosMuestraArchivo = DATOS;
const normalizarDemo=t=>String(t).normalize('NFD').replace(/[\\u0300-\\u036f]/g,'').toLowerCase();
mostrarPrueba({
 consultar_indice:async(_,f)=>{
  const correos=datosMuestraArchivo.correos.filter(m=>{
    const c=m.detalle, p=datosMuestraArchivo.carpetas.find(x=>x.id===m.dir).partes;
    if(f.partes.some((v,i)=>p[i]!==v)) return false;
    if(f.destacado&&!m.destacado || f.adjuntos&&!m.adjuntos || f.borrados&&!m.borrado) return false;
    const fecha=new Date(m.fecha).getTime()/1000;
    if(f.desde&&fecha<f.desde || f.hasta&&fecha>=f.hasta || f.minimo&&m.bytes<f.minimo || f.maximo&&m.bytes>f.maximo) return false;
    const campos={de:c.de,para:c.para,asunto:c.asunto,cuerpo:c.texto,archivo:c.adjuntos.join(' ')};
    campos.texto=Object.values(campos).join(' ');
    return Object.entries(campos).every(([k,s])=>normalizarDemo(f[k]||'').split(/\\s+/).every(t=>normalizarDemo(s).includes(t)));
  });
  return {carpetas:datosMuestraArchivo.carpetas,total:correos.length,correos};
 },
 ver_indexado:async m=>datosMuestraArchivo.correos.find(x=>x.clave===m.clave).detalle
});
"""
html = html.replace('</body>','<script>'+script.replace('DATOS',json.dumps(resultados).replace('<',r'\u003c'))+'</script></body>')
Path('Probar.html').write_text(html,encoding="utf8")
