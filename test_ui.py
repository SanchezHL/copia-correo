"""Los errores que solo se ven en la ventana: la abre de verdad (WebView2) con datos
de mentira y la maneja. Números del informe. COPIA_UI permite probar otra versión."""
import json
import os
import time
import re
import unittest
from pathlib import Path

import app
import app_api

UI = Path(os.environ.get("COPIA_UI") or Path(__file__).with_name("ui"))
CLAVE_MALA = "El usuario o la contraseña no son correctos para mail.mitienda.es."


class Falsa:
    """Hace de app_api.Api: contesta lo que cada escena necesita."""

    def __init__(self):
        self.escena({})

    def escena(self, cambios):
        self.buzones, self.trabajo = [], {"activo": False}
        for k, v in cambios.items():
            setattr(self, k, v)

    def inicio(self):
        return {"buzones": self.buzones, "destino": r"C:\Copias de correo", "version": "x",
                "preferencias": {"menu": "iconos", "tema": "claro", "ocultos": []}, "libre": 5e10,
                "semanas": ["2026-11-02", "2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30",
                            "2026-12-07", "2026-12-14", "2026-12-21"],
                "actividad": [{"tipo": "copia", "estado": "problemas", "correos": 0, "id": "a1",
                               "correo": "carmen@mitienda.es", "fecha": "2026-12-20T09:00:00",
                               "problema": CLAVE_MALA}]}

    def hay_version(self):
        return {"version": "9.0.0"}

    def espacio(self):
        return {"discos": [{"nombre": "C:", "total": 5e11, "libre": 5e10, "copias": 3e9, "segunda": 0,
                            "buzones": [{"id": "a1", "correo": "carmen@mitienda.es", "bytes": 3e9}]}]}

    def historial(self, ident):
        return {"correo": "carmen@mitienda.es", "sucesos": self.inicio()["actividad"],
                "carpetas": [{"nombre": "Entrada", "copiados": 3, "en_servidor": 4, "bien": False}]}

    def preferir(self, cambios):
        return {}

    def ordenar(self, datos):
        self.ordenado = datos
        nuevos = {x["id"]: (n, x["seccion"]) for n, x in enumerate(datos["buzones"])}
        for b in self.buzones:
            b["orden"], b["seccion"] = nuevos[b["id"]]
        return {}

    def etiquetar(self, ident, datos):
        for b in self.buzones:
            if b["id"] == ident:
                b.update(datos)
        return {}

    def grandes(self, ident):
        return {"correos": [{"dir": "INBOX_1", "clave": "7-1", "carpeta": "Entrada", "bytes": 9_000_000,
                             "de": "<img src=x onerror=alert(1)>", "asunto": "Planos",
                             "adjuntos": ["<b>.pdf"]}]}

    def restaurar_plan(self, carpeta):
        return {"carpetas": []}

    def estado_trabajo(self, n=None):
        return self.trabajo

    def en_la_nube(self, ruta):
        return False

    def detectar(self, correo):
        return "otro"

    def copiar(self, ident, clave=""):
        return {"falta_clave": True}

    def mirar_copia(self, carpeta):
        return {"carpeta": carpeta, "correo": "a@b.c", "hay_ultima": True, "ultima": 5, "todo": 6}

    def actualizar_indice(self, carpeta):
        return {"nuevos": 0}

    def consultar_indice(self, carpeta, filtros):
        return self.buscar(filtros)

    def buscar(self, datos):
        return {"total": 1, "carpetas": [{"id": "INBOX_1", "nombre": "Entrada", "partes": ["INBOX"], "n": 3}], "correos": [
            {"dir": "INBOX_1", "carpeta": "Entrada", "clave": "7-1", "borrado": True, "bytes": 512,
             "fecha": "2026-03-12T10:00", "de": "<img src=x onerror=alert(1)>", "asunto": "Factura"}]}

    def restaurar(self, datos):
        self.trabajo = {"activo": False, "tipo": "restauracion", "correo": datos["correo"],
                        "resultado": {"estado": "fallo", "problemas": ["No hay internet."]}}
        return {}


def buzon(estado="bien", **mas):
    ultima = {"estado": estado, "correos": 420 if estado == "bien" else 0, "problemas": [],
              "fecha": "2026-12-20T09:00:00"}
    ultima.update(mas.pop("ultima", {}))
    return {"id": "a1", "correo": "carmen@mitienda.es", "servidor": "mail.mitienda.es",
            "repetir": "no", "hora": "09:00", "recordar": True, "tiene_clave": True,
            "atrasado": False, "falta": False, "copiando": False, "guardados": 420,
            "carpeta": r"C:\Copias de correo\carmen@mitienda.es", "ultima": ultima,
            "proveedor": "mitienda.es", "tipo": "otro", "puerto": 993, "bytes": 3_000_000,
            "cuota": [8, 10], "semanas": [{"estado": "nada"}] * 6 + [{"estado": "no", "problema": "x"},
                                                                  {"estado": "ok", "correos": 3}],
            "ultima_correcta": "2026-12-20T09:00:00", **mas}


MALA = buzon("fallo", ultima={"problemas": [CLAVE_MALA], "clave_mal": True})
JS = """const q=s=>document.querySelector(s), todos=s=>[...document.querySelectorAll(s)];
const visible=e=>!!e && e.getClientRects().length>0;
const pulsa=texto=>todos('button').find(b=>visible(b) && b.textContent.trim().includes(texto)).click();
const escribe=(s,v)=>{const e=q(s); e.value=v; for (const t of ['input','change']) e.dispatchEvent(new Event(t,{bubbles:true}));};
"""


def escenas(falsa, mira, haz):
    def inicio(**cambios):
        falsa.escena(cambios)
        haz("document.querySelectorAll('dialog[open]').forEach(d=>d.close()); inicio()")

    def ir(vista):
        haz(f"ir('{vista}')")

    def alta():
        inicio()
        haz("q('[data-accion=nuevo]').click()")

    r = {}
    inicio(buzones=[MALA])
    r["22"] = mira("q('h1').textContent")
    r["26"] = mira("q('.pendiente').textContent")
    haz("q('.pendiente [data-ficha]').click()")
    r["26b"] = mira("[visible(q('#nueva')), todos('#arregla button').map(b=>b.textContent)]")
    haz("q('[data-pestana=mas]').click()")
    r["30"] = mira("(()=>{const v=q('#atras button').getBoundingClientRect(), x=q('#quitar')"
                   ".getBoundingClientRect(); return [Math.abs(x.top-v.top), q('#quitar').className]})()")
    inicio(buzones=[buzon("interrumpida", tiene_clave=False)])
    haz("q('[data-accion=copiar]').click()")
    haz("q('#si-pregunta').click()")
    r["31"] = mira("q('#dlg-pregunta').open")
    inicio(buzones=[buzon(), buzon(id="a2", correo="ventas@mitienda.es")])
    ir("buzones")
    ir("buscar")
    haz("q('[data-accion=buscar][data-id=a2]').click()")
    haz("q('[data-accion=volver]').click()")
    r["33"] = mira("q('h1').textContent")
    ir("ayuda")
    r["32"] = mira("[q('#enviar-opinion').textContent, q('#escribir').textContent]")
    alta()
    haz("q('#abrir').click(); escribe('#correo','ana@yahoo.es')")
    r["25a"] = mira("visible(q('#sugerido'))")
    haz("escribe('#correo','ana@miempresa.com')")
    r["25b"] = mira("visible(q('#sugerido'))")
    haz("q('[data-ir=inicio]').click()")
    haz("q('[data-accion=nuevo]').click()")
    r["27"] = mira("q('#correo').value")
    def recuperar():
        inicio(buzones=[buzon()])
        ir("recuperar")
        haz("q('[data-accion=restaurar]').click()")
        haz("escribe('#correo','carmen@mitienda.es'); q('#otra-clave').click()")
        haz("escribe('#clave','nueva'); q('#devolver').requestSubmit()")

    recuperar()
    haz("q('#atras').click()")
    r["06"] = mira("[visible(q('#clave')), q('#clave').value]")
    inicio(buzones=[buzon()])
    ir("recuperar")
    haz("q('[data-accion=restaurar]').click()")
    haz("escribe('#correo','otro@mitienda.es'); escribe('#clave','nueva'); q('#devolver').requestSubmit()")
    haz("q('#si').click()")
    haz("q('#app .btn.naranja').click()")
    r["07"] = mira("q('#correo').value")
    inicio()
    haz("resultadoRestauracion({correo: 'a@b.c', resultado: {estado: 'bien', subidos: 0, omitidos: 5, fallos: 0}})")
    r["35"] = mira("q('h1').textContent")
    inicio(buzones=[buzon()])
    ir("buscar")
    haz("q('[data-accion=buscar]').click()")
    haz("q('#a-lista input').click(); q('#a-rec').click()")
    r["busca"] = mira("[visible(q('#ojo')), visible(q('.opciones')), q('#devolver').textContent]")
    inicio(buzones=[buzon()])
    ir("buscar")
    haz("q('[data-accion=buscar]').click()")
    r["html"] = mira("[todos('#a-lista img').length, q('#a-lista strong').textContent]")
    falsa.escena({"buzones": [buzon(copiando=True)] * 12})
    haz("buzones()")
    haz("q('#app').scrollTop = 400; buzones(true)")
    r["scroll"] = mira("q('#app').scrollTop")

    # recorre las pantallas buscando dos ayudas a la vez y errores
    haz("window.fallos=[]; addEventListener('error', e => fallos.push(e.message));"
        "addEventListener('unhandledrejection', e => fallos.push(String(e.reason)))")
    otra = buzon("fallo", id="b2", correo="ana@mitienda.es", ultima={"problemas": ["Sin internet."]})
    escenario = {"nada": [], "uno": [buzon()], "varios": [MALA, otra, buzon(id="c3", copiando=True)]}
    vistas = ["inicio", "buzones", "nuevo", "buscar", "recuperar", "actividad", "ajustes", "ayuda",
              "ficha", "restaurar", "varias", "liberar"]
    llamada = {"ficha": "ficha('a1')", "restaurar": "restaurar()", "varias": "varias(false)",
               "liberar": "ficha('a1')"}
    sucio = []
    for nombre, lista in escenario.items():
        falsa.escena({"buzones": lista})
        for vista in vistas:
            if not lista and vista in ("ficha", "liberar"):
                continue
            haz("document.querySelectorAll('dialog[open]').forEach(d=>d.close()); "
                + llamada.get(vista, f"ir('{vista}')"))
            sucio += mira(f"""(()=>{{
                const mal = [];
                for (const x of todos('[data-tip], [data-nombre], [title]')) {{
                    const propias = ['data-tip','title','data-nombre'].filter(a=>x.hasAttribute(a)).length;
                    const css = getComputedStyle(x, '::after').content;
                    const pintada = x.hasAttribute('data-tip') && css !== 'none' && css.includes(x.dataset.tip);
                    const anidada = x.matches('[data-tip], [title]') && x.parentElement.closest('[data-tip], [title]');
                    if (propias > 1 || pintada || anidada || x.hasAttribute('title'))
                        mal.push('{nombre}/{vista}: ' + x.tagName + ' ' + x.textContent.trim().slice(0, 30));
                }}
                return mal;
            }})()""")
            r.setdefault("vacias", []).extend(
                [f"{nombre}/{vista}"] if not mira("q('#app').textContent.trim().length") else [])
    r["ayudas"] = [sorted(set(sucio)), mira("window.fallos")]
    falsa.escena({"buzones": [buzon()]})
    haz("inicio()")
    haz("q('.barras button').dispatchEvent(new MouseEvent('mouseover', {bubbles: true}))")
    r["tip"] = mira("[visible(q('#tip')), q('#tip').textContent, todos('#tip').length]")
    return r


def arreglos(falsa, mira, haz):
    """Lo que encontró la auditoría de uso."""
    r = {}

    def inicio(**cambios):
        falsa.escena(cambios)
        haz("document.querySelectorAll('dialog[open]').forEach(d=>d.close()); inicio()")

    inicio(buzones=[buzon()])
    haz("ficha('a1')")
    haz("escribe('#contactos', 'Jefe'); ficha('a1', '', true)")
    r["ficha"] = mira("q('#contactos').value")
    inicio(buzones=[buzon()], trabajo={"activo": True, "tipo": "liberar", "correo": "x", "id": "a1",
                                       "hechos": 0, "total": 0})
    haz("trabajo()")
    r["menu"] = mira("q('#lado').inert")
    inicio()
    haz("restaurar()")
    r["elegir"] = mira("visible(q('#buscar'))")
    inicio(buzones=[buzon()])
    haz("varias()")
    haz("escribe('#lista', 'a@b.es  x'); varias(true)")
    r["lista"] = mira("q('#lista').value")
    haz("nuevo()")
    haz("varias(false)")
    haz("volver()")
    r["volver"] = mira("!!q('#alta')")
    inicio(buzones=[buzon("fallo", id=f"a{n}") for n in range(12)])
    r["resto"] = mira("q('#app').textContent.includes('más')")
    return r


def nuevas(falsa, mira, haz):
    """Las pantallas de la 1.3.0 con datos que intentan romperlas."""
    r, malo = {}, '<img src=x onerror="window.fallos.push(1)">"\''
    lista = [buzon(id="a1", etiquetas=[malo, "Jefe"], seccion=malo, alerta=None),
             buzon(id="a2", correo="luis@mitienda.es", etiquetas=[], seccion=""),
             buzon(id="a3", correo="old@mitienda.es", archivado="2026-01-01", conservar_hasta="2026-06-01", seccion="")]
    falsa.escena({"buzones": lista})
    haz("window.fallos = []; inicio()")
    r["inicio"] = mira("q('.contadores').textContent.replace(/\\s+/g, ' ')")
    haz("buzones()")
    r["grupos"] = mira("todos('li.grupo-t').length")
    haz("""const t = new DataTransfer(), de = q('li[data-ficha=a2]'), a = q('li[data-ficha=a1]');
        for (const [el, tipo] of [[de, 'dragstart'], [a, 'dragover'], [a, 'drop'], [de, 'dragend']])
          el.dispatchEvent(new DragEvent(tipo, {bubbles: true, cancelable: true, dataTransfer: t}))""")
    r["arrastre"] = [[x["id"], x["seccion"] != ""] for x in getattr(falsa, "ordenado", {}).get("buzones", [])]
    haz("buzones()")
    haz("""const c = q('li.buzon[data-ficha=a1] small.estado');
        for (const [tipo, detail] of [['click', 1], ['click', 2], ['dblclick', 2]])
          c.dispatchEvent(new MouseEvent(tipo, {bubbles: true, detail}))""")
    r["doble"] = mira("[!!q('.pestanas'), lista_.marcados.size]")
    haz("ficha('a1')")
    haz("escribe('#o-etiqueta', 'Nueva'); q('#o-nueva').requestSubmit()")
    r["etiquetas"] = mira("todos('#organizar [data-quita]').length")
    r["campo"] = mira("q('#o-etiqueta').value")
    haz("grandes('a1')")
    r["grandes"] = mira("todos('#correos li').length")
    for n, orden in enumerate(("ficha('a3')", "ajustesPrograma()", "migracion()", "buscar()", "recuperar()")):
        haz(orden)
        r.setdefault("vacias", []).extend([] if mira("q('#app').textContent.trim().length") else [orden])
    haz("preferencias.migracion = {servidor: 'mail.n.com', paso: 3, ids: ['a1']}")
    falsa.preferir = lambda cambios: {}
    r["fallos"] = mira("[window.fallos, todos('#app img').length]")
    return r


def recoger():
    import webview

    falsa, resultado = Falsa(), {}
    ventana = webview.create_window("prueba", str(UI / "index.html"),
                                    width=940, height=720)
    ventana.expose(*app_api.publicos(falsa))  # igual que la app
    ventana.events.before_show += lambda: app.solo_la_interfaz(ventana)
    falsa._trampa = []

    def haz(js):
        if js:
            ventana.evaluate_js("{" + JS + js + "}")
        time.sleep(0.6)

    def mira(js):
        return json.loads(ventana.evaluate_js("{" + JS + "JSON.stringify(" + js + ")}") or "null")

    def recorrer():
        try:
            time.sleep(3)
            resultado.update(escenas(falsa, mira, haz))
            resultado["arreglos"] = arreglos(falsa, mira, haz)
            resultado["nuevas"] = nuevas(falsa, mira, haz)
            haz("""window.chrome.webview.postMessage(['_trampa.append', '["x"]', 'z'])""")
            antes = mira("location.href")
            haz("location.href = 'http://localhost:9/fuera'")
            time.sleep(1)
            resultado["encierro"] = [falsa._trampa, antes, mira("location.href")]
        except Exception as error:  # que la ventana se cierre siempre
            resultado["fallo"] = repr(error)
        finally:
            ventana.destroy()

    webview.start(recorrer, gui="edgechromium")
    return resultado


class Ventana(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.r = recoger()
        except ImportError:
            raise unittest.SkipTest("sin pywebview") from None

    def visto(self, numero):
        self.assertIn(numero, self.r, self.r.get("fallo"))
        return self.r[numero]

    def test_lo_que_encontro_la_auditoria_de_uso(self):
        self.assertEqual({"ficha": "Jefe", "menu": True, "elegir": True, "lista": "a@b.es  x",
                          "volver": True, "resto": True}, self.visto("arreglos"))

    def test_secciones_arrastre_etiquetas_y_pantallas_nuevas(self):
        r = self.visto("nuevas")
        self.assertIn("2en total", r["inicio"].replace(" 2 ", "2"))
        self.assertEqual(3, r["grupos"])
        self.assertEqual([["a2", True], ["a1", True], ["a3", False]], r["arrastre"])
        self.assertEqual([True, 0], r["doble"])  # abre la ficha y no cambia lo marcado
        self.assertEqual((3, "", 1, []), (r["etiquetas"], r["campo"], r["grandes"], r["vacias"]))
        self.assertEqual([[], 0], r["fallos"])

    def test_la_pantalla_no_llega_a_lo_privado_ni_sale_de_la_app(self):
        trampa, antes, despues = self.visto("encierro")
        self.assertEqual([], trampa)
        self.assertEqual(antes, despues)

    def test_los_elegidos_se_restauran_sin_preguntar_que(self):
        aviso, opciones, texto = self.visto("busca")
        self.assertEqual((False, False), (aviso, opciones))
        self.assertIn("1 correo elegido", texto)

    def test_las_cabeceras_de_un_correo_no_son_html(self):
        self.assertEqual([0, "<img src=x onerror=alert(1)>"], self.visto("html"))

    def test_el_refresco_no_sube_la_lista(self):
        self.assertGreater(self.visto("scroll"), 300)

    def test_35_sin_nada_que_recuperar_no_dice_que_ha_vuelto(self):
        self.assertNotIn("vuelto", self.visto("35"))

    def test_06_volver_no_pierde_la_contrasena_nueva(self):
        self.assertEqual([True, "nueva"], self.visto("06"))

    def test_07_volver_a_intentar_no_empieza_de_cero(self):
        self.assertEqual("otro@mitienda.es", self.visto("07"))

    def test_22_no_dice_a_salvo_si_la_copia_fallo(self):
        self.assertNotRegex(self.visto("22"), "a salvo|está guardado")

    def test_25_no_sugiere_dinahosting_a_un_yahoo(self):
        self.assertEqual((False, True), (self.visto("25a"), self.visto("25b")))

    def test_26_inicio_dice_por_que_fallo_y_como_arreglarlo(self):
        self.assertIn("contraseña", self.visto("26"))
        campo, botones = self.visto("26b")
        self.assertTrue(campo)
        self.assertIn("Probar y guardar", botones)

    def test_ninguna_pantalla_tiene_dos_ayudas_ni_errores(self):
        self.assertEqual([[], []], self.visto("ayudas"))
        self.assertEqual([], self.visto("vacias"))

    def test_la_ayuda_sale_una_vez_y_dice_cuanto_hay(self):
        visible, texto, cuantas = self.visto("tip")
        self.assertEqual((True, 1), (visible, cuantas))
        self.assertIn("420 correos", texto)

    def test_27_lo_escrito_no_se_pierde_al_volver(self):
        self.assertEqual("ana@miempresa.com", self.visto("27"))

    def test_30_quitar_lejos_de_volver(self):
        distancia, clase = self.visto("30")
        self.assertGreater(distancia, 100)
        self.assertIn("peligro", clase)

    def test_31_contrasena_vacia_no_cierra_el_aviso(self):
        self.assertTrue(self.visto("31"))

    def test_33_volver_de_un_buzon_buscado_vuelve_a_buscar(self):
        self.assertEqual("Buscar", self.visto("33"))

    def test_32_los_botones_dicen_que_abren_el_correo(self):
        for texto in self.visto("32"):
            self.assertIn("correo", texto)



class Botones(unittest.TestCase):
    def test_todo_boton_con_accion_tiene_quien_la_atienda(self):
        codigo = "".join(p.read_text(encoding="utf-8") for p in UI.glob("*.js"))
        codigo += (UI / "index.html").read_text(encoding="utf-8")
        puestas = set(re.findall(r'data-accion="([a-z-]+)"', codigo))
        atendidas = set(re.findall(r"(?:accion|dataset\.accion) === '([a-z-]+)'", codigo))
        self.assertEqual(set(), puestas - atendidas)


if __name__ == "__main__":
    unittest.main()
