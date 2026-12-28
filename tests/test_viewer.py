"""El índice publicado y el programa de consulta."""
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import app_api
import buscar
import buzones as bz
import catalogo
import copia_correo as cc
import extras_api
import test_copia_correo as base
import viewer

CONSULTAS = [{}, {"texto": "asunto"}, {"texto": "sunt"}, {"texto": "cuerpo", "dentro": True},
             {"texto": "no-existe", "dentro": True}, {"borrados": True}, {"adjuntos": True},
             {"texto": "factura"}, {"texto": "0012"}, {"texto": "recibo.pdf", "dentro": True}]


class Catalogo(base.Pruebas):
    def setUp(self):
        super().setUp()
        catalogo._ABIERTOS.clear()
        self.addCleanup(setattr, buscar, "CATALOGO", buscar.CATALOGO)
        self.destino = self.tmp / "copias" / "ana@ejemplo.test"
        entrada = next(iter(self.origen.carpetas.values()))
        entrada.append((b"Subject: Autofactura 2024FAC0012\r\nFrom: contabilidad@ejemplo.test\r\n"
                        b"Content-Type: multipart/mixed; boundary=x\r\n\r\n--x\r\nContent-Type: text/plain\r\n\r\n"
                        b"Va el recibo\r\n--x\r\nContent-Disposition: attachment; filename=recibo.pdf\r\n\r\nPDF\r\n--x--\r\n",
                        "\\Seen", base.FECHA))
        cc.copiar_buzon(self.buzon(self.origen), self.destino, aviso=lambda t: None)
        entrada[0] = None  # borrado del servidor entre una copia y otra
        cc.copiar_buzon(self.buzon(self.origen), self.destino, aviso=lambda t: None)
        datos = self.tmp / "datos"
        parche = mock.patch.dict("os.environ", {"COPIA_CORREO_DATOS": str(datos)})
        parche.start()
        self.addCleanup(parche.stop)

    def _buscar(self, con_indice, **que):
        buscar.CATALOGO = catalogo.abrir if con_indice else (lambda origen: None)
        return buscar.buscar(self.destino, **que)

    def test_con_el_indice_sale_lo_mismo_que_leyendo_la_copia(self):
        catalogo.publicar(self.destino, {"correo": "ana@ejemplo.test"})
        for que in ({"borrados": True}, {"adjuntos": True}, {"texto": "factura"}):
            self.assertEqual(1, self._buscar(True, **que)["total"], que)
        for que in CONSULTAS:
            with self.subTest(que=que):
                self.assertEqual(self._buscar(False, **que), self._buscar(True, **que))

    def test_con_el_indice_no_se_abre_ningun_correo_para_buscar(self):
        catalogo.publicar(self.destino, {})
        for eml in self.destino.glob("*/*.eml"):
            eml.write_bytes(b"")  # si los leyera, no encontraria el texto
        buscar._CABECERAS.clear()
        buscar._TEXTOS.clear()
        self.assertGreater(self._buscar(True, texto="cuerpo", dentro=True)["total"], 0)

    def test_sin_cambios_no_se_vuelve_a_subir_y_con_cambios_si(self):
        primera = catalogo.publicar(self.destino, {})
        antes = catalogo.publicados(self.destino)[0].stat().st_mtime_ns
        self.assertEqual(primera["sha256"], catalogo.publicar(self.destino, {"estado": "bien"})["sha256"])
        self.assertEqual(antes, catalogo.publicados(self.destino)[0].stat().st_mtime_ns)
        carpeta = next(self.destino.glob("*/presentes.json"))
        carpeta.write_text("[]", encoding="utf-8")  # todo borrado del servidor
        self.assertNotEqual(primera["sha256"], catalogo.publicar(self.destino, {})["sha256"])

    def test_un_indice_a_medias_no_se_usa(self):
        catalogo.publicar(self.destino, {})
        catalogo.publicados(self.destino)[0].write_bytes(b"roto")
        self.assertIsNone(catalogo.abrir(self.destino))
        self.assertGreater(self._buscar(True)["total"], 0)  # se lee la copia, como siempre

    def test_leer_un_correo_desde_el_indice_no_deja_salir_de_la_copia(self):
        catalogo.publicar(self.destino, {})
        buscar.CATALOGO = catalogo.abrir
        uno = buscar.buscar(self.destino)["correos"][0]
        self.assertIsNotNone(buscar.leer(self.destino, uno["dir"], uno["clave"]))
        self.assertIsNone(buscar.archivo(self.destino, "..", uno["clave"]))

    def test_el_viewer_encuentra_las_copias_y_no_puede_cambiarlas(self):
        catalogo.publicar(self.destino, {"correo": "ana@ejemplo.test", "correos": 5,
                                         "contacto": {"nombre": "Admin", "correo": "admin@ejemplo.test"}})
        api = viewer.Viewer(self.tmp)
        self.assertTrue(api.anadir(str(self.destino.parent))["ok"])
        buzon = api.inicio()["buzones"][0]
        self.assertEqual(("ana@ejemplo.test", 5), (buzon["correo"], buzon["correos"]))
        self.assertEqual("admin@ejemplo.test", api.contacto(buzon["carpeta"])["correo"])
        for nombre in ("copiar", "liberar", "restaurar", "borrar_copia", "alta", "devolver"):
            self.assertFalse(hasattr(api, nombre), nombre)

    def test_el_viewer_no_lleva_el_codigo_que_borra_o_restaura(self):
        orden = ("import sys, viewer; print([m for m in ('app_api', 'liberar', 'extras_api', 'importar',"
                 " 'tareas') if m in sys.modules])")
        salida = subprocess.run([sys.executable, "-c", orden], capture_output=True, text=True,
                                cwd=Path(__file__).resolve().parent.parent)
        self.assertEqual("[]", salida.stdout.strip(), salida.stderr)

    def test_solo_se_publica_para_quien_va_a_consultar_y_se_borra_con_la_copia(self):
        buzon = {"correo": "ana@ejemplo.test", "ultima": {"estado": "bien"}}
        with mock.patch.object(bz, "buscar", lambda ident: buzon):
            app_api.publicar_catalogo("a", self.destino)
            self.assertFalse((self.destino / catalogo.FICHA).exists())  # copia local, sin pedirlo
            bz.preferir(catalogo=True, contacto={"nombre": "Admin", "correo": "admin@ejemplo.test"})
            app_api.publicar_catalogo("a", self.destino)
        self.assertEqual("Admin", catalogo.leer_ficha(self.destino)["contacto"]["nombre"])
        extras_api.borrar_lo_copiado(self.destino)
        self.assertFalse(self.destino.exists())

    def test_se_publica_aunque_alguien_este_descargando_el_anterior(self):
        primera = catalogo.publicar(self.destino, {})
        with open(self.destino / primera["archivo"], "rb"):
            next(self.destino.glob("*/presentes.json")).write_text("[]", encoding="utf-8")
            segunda = catalogo.publicar(self.destino, {})
        self.assertNotEqual(primera["archivo"], segunda["archivo"])
        self.assertTrue((self.destino / segunda["archivo"]).is_file())
        catalogo.publicar(self.destino, {})
        self.assertEqual([segunda["archivo"]], [r.name for r in catalogo.publicados(self.destino)])

    def test_al_borrar_la_copia_no_queda_su_texto_en_el_equipo(self):
        catalogo.publicar(self.destino, {})
        self.assertIsNotNone(catalogo.abrir(self.destino))
        guardado = bz.carpeta_datos() / "catalogos"
        self.assertTrue(list(guardado.iterdir()))
        extras_api.borrar_lo_copiado(self.destino)
        self.assertEqual([], list(guardado.iterdir()))

    def test_el_viewer_olvida_lo_que_ya_no_ve_pero_no_con_la_red_caida(self):
        catalogo.publicar(self.destino, {})
        api = viewer.Viewer(self.tmp)
        api.anadir(str(self.destino.parent))
        catalogo.abrir(self.destino)
        guardado = bz.carpeta_datos() / "catalogos"
        fuera = self.tmp / "desconectada"
        self.destino.parent.rename(fuera)
        api.inicio()
        self.assertTrue(list(guardado.glob("*.db")))
        fuera.rename(self.destino.parent)
        api.quitar(str(self.destino.parent))
        api.inicio()
        self.assertEqual([], list(guardado.glob("*.db")))

    def test_carpeta_de_red(self):
        self.assertTrue(catalogo.de_red("\\\\nas\\copias"))
        self.assertTrue(catalogo.de_red("\\\\?\\UNC\\nas\\copias"))
        self.assertFalse(catalogo.de_red(self.tmp))

    def test_fts5_busca_subcadenas_y_nombres_de_adjuntos(self):
        catalogo.publicar(self.destino, {})
        cat = catalogo.abrir(self.destino)
        self.assertIsNotNone(cat)
        # subcadena en cabecera (trigram) y término corto (<3 letras)
        self.assertEqual(1, len(cat.buscar_ids(["0012"], dentro=False)))
        self.assertEqual(1, len(cat.buscar_ids(["2024fac", "ac"], dentro=False)))
        # búsqueda por nombre de adjunto en columna dedicada
        self.assertEqual(1, len(cat.buscar_adjuntos("recibo.pdf")))
        self.assertEqual(1, len(cat.buscar_adjuntos("RECIBO")))
        self.assertEqual(0, len(cat.buscar_adjuntos("inexistente.pdf")))
        ident = next(iter(cat.buscar_adjuntos("recibo.pdf")))
        self.assertEqual("recibo.pdf", cat.adjuntos_de(ident))

    def test_actualizacion_incremental_del_lector_no_redescarga_el_gz(self):
        catalogo.publicar(self.destino, {"correo": "ana@ejemplo.test"})
        cat = catalogo.abrir(self.destino)
        self.assertIsNotNone(cat)
        # añadimos un correo nuevo en el servidor y re-publicamos
        entrada = next(iter(self.origen.carpetas.values()))
        entrada.append((b"Subject: Nuevo incremental\r\nFrom: luis@ejemplo.test\r\n\r\nHola beta\r\n",
                        "\\Seen", base.FECHA))
        cc.copiar_buzon(self.buzon(self.origen), self.destino, aviso=lambda t: None)
        catalogo.publicar(self.destino, {"correo": "ana@ejemplo.test"})
        catalogo._ABIERTOS.clear()
        with mock.patch.object(catalogo, "_descargar", side_effect=AssertionError("no debe redescargar")):
            cat2 = catalogo.abrir(self.destino)
        self.assertIsNotNone(cat2)
        self.assertEqual(1, len(cat2.buscar_ids(["beta"], dentro=True)))
        self.assertEqual(1, len(cat2.buscar_ids(["incremental"], dentro=False)))


for nombre in [n for n in dir(base.Pruebas) if n.startswith("test_")]:
    setattr(Catalogo, nombre, None)  # las de la base ya se pasan en su archivo
del nombre

if __name__ == "__main__":
    unittest.main()
