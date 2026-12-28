"""La aplicación sin ventana, contra el servidor simulado."""
import imaplib
import socket
import ssl
import os
import shutil
import tempfile
import threading
import time
import unittest
import xml.dom.minidom
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import app
import app_api
import buzones as bz
import tareas
import test_copia_correo as base
from test_copia_correo import FECHA, correo


class Arranque(unittest.TestCase):
    def test_abrir_el_programa_crea_la_ventana(self):
        webview = mock.MagicMock()
        with mock.patch.dict("sys.modules", {"webview": webview}), \
                mock.patch("app.ya_abierta", return_value=False), \
                mock.patch("app.hay_webview2", return_value=True), \
                mock.patch("app.app_api") as api, mock.patch("app.bz.preferencias", return_value={"bandeja": False}):
            api.publicos.return_value = []
            app.main([])
        webview.create_window.assert_called_once()
        webview.start.assert_called_once()


class Aplicacion(unittest.TestCase):
    def test_un_alias_del_mismo_buzon_se_avisa(self):
        self.servidor = self.nuevo_servidor({"INBOX": [(correo(n), "", FECHA) for n in range(1, 5)]})
        self.destino_imap = self.servidor
        uno = self.copiado()
        alias = self.copiado(correo="info@empresa.com")
        self.assertEqual(uno, bz.buscar(alias)["gemelo"])

    def test_otro_buzon_con_parte_igual_no_es_el_mismo(self):
        self.destino_imap = self.nuevo_servidor({"INBOX": [(correo(n), "", FECHA) for n in range(1, 5)]})
        self.copiado()
        self.destino_imap = self.nuevo_servidor({"INBOX": [(correo(n), "", FECHA) for n in (1, 2, 7, 8)]})
        self.assertIsNone(bz.buscar(self.copiado(correo="luis@empresa.com"))["gemelo"])

    def test_copiar_repara_lo_que_quedo_pendiente_de_borrar(self):
        ident = self.alta()
        with mock.patch("liberar.reparar", side_effect=OSError("corte")) as reparar:
            resultado = app_api.hacer_copia(ident, "x", self.conectar)
        reparar.assert_called_once()
        self.assertEqual("bien", resultado["estado"])  # si el repaso falla, se copia igual

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        claves = {}
        for parche in (
                mock.patch.dict(os.environ, {"COPIA_CORREO_DATOS": str(self.tmp / "datos")}),
                mock.patch("almacen.guardar", lambda s, c, k: claves.__setitem__((s, c), k)),
                mock.patch("almacen.leer", lambda s, c: claves.get((s, c))),
                mock.patch("almacen.borrar", lambda s, c: claves.pop((s, c), None) is not None)):
            parche.start()
            self.addCleanup(parche.stop)
        self.claves = claves
        self.servidor = self.nuevo_servidor({"INBOX": [(correo(1), "", FECHA), (correo(2), "", FECHA)]})
        self.destino_imap = self.servidor
        self.programadas = []
        self.probados = []
        self.api = app_api.Api(conexion=self.conectar, mx=lambda d: "", ip=lambda s: "10.0.0.1",
                               programar=lambda *a: self.programadas.append(a))

    def nuevo_servidor(self, carpetas):
        s = base.Servidor(carpetas)
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        return s

    def conectar(self, servidor, puerto):
        self.probados.append(servidor)
        if servidor.startswith("imap.malo"):
            raise OSError("no existe")
        return imaplib.IMAP4("127.0.0.1", self.destino_imap.server_address[1], timeout=10)

    def datos(self, **mas):
        return {"correo": "ana@empresa.com", "clave": "x", "recordar": True,
                "destino": str(self.tmp / "copias"), "repetir": "no", **mas}

    def esperar(self):
        for _ in range(500):
            estado = self.api.estado_trabajo()
            if not estado["activo"]:
                return estado["resultado"]
            time.sleep(0.02)
        self.fail("el trabajo no termina")

    def copiado(self, **mas):
        ident = self.alta(**mas)
        self.assertEqual("bien", app_api.hacer_copia(ident, "x", self.conectar)["estado"])
        return ident

    def alta(self, **mas):
        respuesta = self.api.alta(self.datos(**mas))
        self.assertIn("id", respuesta, respuesta)
        return respuesta["id"]

    def test_alta_prueba_primero_el_servidor_de_thebits(self):
        self.alta()
        self.assertEqual([bz.SERVIDOR_THEBITS], self.probados)
        self.assertEqual([], self.programadas)

    def test_la_ultima_carpeta_usada_queda_por_defecto(self):
        otra = str(self.tmp / "otra carpeta")
        self.alta(destino=otra)
        self.assertEqual(otra, self.api.inicio()["destino"])
        self.api.alta(self.datos(correo="mal", destino=str(self.tmp / "no")))
        self.assertEqual(otra, self.api.inicio()["destino"])  # un alta fallida no la cambia

    def test_las_copias_pedidas_a_la_vez_hacen_cola(self):
        uno, dos = self.alta(), self.alta(correo="luis@empresa.com")
        sigue = threading.Event()
        self.api._lanzar({"tipo": "liberar", "id": "x", "correo": "x@x.es"},
                         lambda progreso, parar: sigue.wait(10) and {"estado": "bien"})
        self.assertEqual({"encolado": True}, self.api.copiar(uno))
        self.assertEqual({"encolado": True}, self.api.copiar(dos))
        self.assertEqual({"encolado": True}, self.api.copiar(dos))  # repetida: no se duplica
        self.assertEqual(2, len(self.api.cola()["esperan"]))
        self.assertIn("error", self.api._lanzar({"tipo": "mover"}, lambda p, s: {}))
        sigue.set()
        for _ in range(500):
            cola = self.api.cola()
            if not cola["actual"] and not cola["esperan"]:
                break
            time.sleep(0.02)
        self.assertEqual(["liberar", "copia", "copia"], [h["tipo"] for h in cola["hechos"]])
        self.assertEqual(["bien"] * 3, [h["estado"] for h in cola["hechos"]])
        primero = cola["hechos"][0]["n"]
        self.assertEqual("liberar", self.api.estado_trabajo(primero)["tipo"])
        self.api.olvidar_hechos()
        self.assertEqual([], self.api.cola()["hechos"])

    def test_lo_que_espera_se_puede_quitar(self):
        uno = self.alta()
        sigue = threading.Event()
        self.api._lanzar({"tipo": "liberar"}, lambda progreso, parar: sigue.wait(10) and {"estado": "bien"})
        self.api.copiar(uno)
        self.api.quitar_cola(self.api.cola()["esperan"][0]["n"])
        self.assertEqual([], self.api.cola()["esperan"])
        sigue.set()
        self.esperar()

    def test_varias_cuentas_con_servidor_y_puerto_puestos_a_mano(self):
        for mal in ({"servidor": "http://x/y"}, {"puerto": "no"}):
            self.assertIn("error", self.api.alta_varias({"lista": "a@b.es x", **mal}))
        with mock.patch.object(self.api, "_alta", return_value={"error": "no"}) as alta:
            self.api.alta_varias({"lista": "a@b.es x", "servidor": "mail.b.es", "puerto": "143"})
            self.esperar()
        self.assertEqual(("mail.b.es", "143"), tuple(alta.call_args[0][0][k] for k in ("servidor", "puerto")))

    def test_alta_rechaza_datos_malos(self):
        for mal, campo in (({"correo": "ana"}, "correo"), ({"clave": ""}, "clave"),
                           ({"puerto": "abc"}, "puerto"), ({"servidor": "http://x/"}, "servidor"),
                           ({"correo": "a@outlook.com"}, "correo"),
                           ({"repetir": "dia", "recordar": False}, "recordar"),
                           ({"destino": "relativa"}, "destino")):
            self.assertEqual(campo, self.api.alta(self.datos(**mal)).get("campo"), mal)
        self.assertEqual([], self.probados)

    def test_no_admite_el_mismo_buzon_dos_veces(self):
        self.alta()
        self.assertIn("error", self.api.alta(self.datos(correo="ANA@empresa.com")))

    def test_contrasena_de_google_sin_espacios(self):
        self.alta(correo="ana@gmail.com", clave="abcd efgh ijkl mnop")
        self.assertEqual("abcdefghijklmnop", self.claves[("imap.gmail.com", "ana@gmail.com")])

    def test_copiar_verifica_y_anota(self):
        ident = self.alta()
        self.assertEqual({}, self.api.copiar(ident))
        resultado = self.esperar()
        self.assertEqual(("bien", 2), (resultado["estado"], resultado["correos"]))
        self.assertEqual("bien", bz.buscar(ident)["ultima"]["estado"])
        self.assertNotIn('"clave":', (self.tmp / "datos" / "buzones.json").read_text())

    def test_consultar_busca_en_todos_los_buzones_a_la_vez(self):
        ids = [self.alta(), self.alta(correo="info@empresa.com")]
        for ident in ids:
            self.api.copiar(ident)
            self.esperar()
        todo = self.api.buscar_todo({})
        self.assertEqual((4, []), (todo["total"], todo["faltan"]))
        self.assertEqual(set(ids), {c["id"] for c in todo["correos"]})
        fechas = [c["fecha"] for c in todo["correos"]]
        self.assertEqual(sorted(fechas, reverse=True), fechas)
        uno = self.api.buscar_todo({"id": ids[0], "limite": 1})
        self.assertEqual((2, [ids[0]]), (uno["total"], [c["id"] for c in uno["correos"]]))
        shutil.rmtree(bz.carpeta_de(bz.buscar(ids[1])))
        self.assertEqual(["info@empresa.com"], self.api.buscar_todo({})["faltan"])

    def test_sin_recordar_la_pide_al_volver_a_abrir(self):
        ident = self.alta(recordar=False)
        otra = app_api.Api(conexion=self.conectar)
        self.assertEqual({"falta_clave": True}, otra.copiar(ident))
        self.assertEqual({}, self.claves)

    def test_dos_copias_a_la_vez_no(self):
        ident = self.alta()
        with bz.bloqueo(ident), self.assertRaises(app_api.Aviso):
            app_api.hacer_copia(ident, "x", self.conectar)

    def test_disco_no_disponible(self):
        ident = self.alta()
        (self.tmp / "tapon").write_text("un archivo donde debería ir una carpeta")
        bz.actualizar(ident, destino=str(self.tmp / "tapon"))
        self.assertEqual("fallo", app_api.hacer_copia(ident, "x", self.conectar)["estado"])

    def test_restaurar_en_otro_buzon(self):
        ident = self.alta()
        self.api.copiar(ident)
        self.esperar()
        carpeta = str(bz.carpeta_de(bz.buscar(ident)))
        self.assertEqual(2, self.api.mirar_copia(carpeta)["ultima"])
        self.destino_imap = self.nuevo_servidor({"INBOX": []})
        self.assertEqual({}, self.api.restaurar(
            {"carpeta": carpeta, "correo": "otro@empresa.com", "clave": "y", "que": "ultima"}))
        self.assertEqual(2, self.esperar()["subidos"])

    def test_ajustes_programa_y_quitar_deja_los_archivos(self):
        ident = self.alta()
        self.api.copiar(ident)
        self.esperar()
        self.assertEqual({}, self.api.ajustes(ident, {"repetir": "dia", "hora": "08:30",
                                                      "recordar": True}))
        self.assertEqual((ident, "dia", "08:30"), self.programadas[-1])
        carpeta = bz.carpeta_de(bz.buscar(ident))
        self.api.quitar(ident)
        self.assertEqual(([], {}), (bz.cargar(), self.claves))
        self.assertTrue(carpeta.is_dir())

    def test_copia_programada_avisa_solo_si_falla(self):
        ident = self.alta()
        avisos = []
        bien = lambda i, c: {"estado": "bien", "problemas": []}
        mal = lambda i, c: {"estado": "fallo", "problemas": ["Sin internet."]}
        self.assertEqual(0, app.copia_programada(ident, avisos.append, bien))
        self.assertEqual(1, app.copia_programada(ident, avisos.append, mal))
        self.assertEqual(1, len(avisos))

    def test_muerte_a_media_copia_no_queda_como_correcta(self):
        ident = self.alta()
        app_api.hacer_copia(ident, "x", self.conectar)
        with mock.patch("copia_correo.copiar_buzon", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                app_api.hacer_copia(ident, "x", self.conectar)
        self.assertEqual("interrumpida", bz.buscar(ident)["ultima"]["estado"])

    def test_dominio_imposible_no_revienta(self):
        self.api._conexion = mock.Mock(side_effect=UnicodeError("etiqueta vacía"))
        self.assertIn("error", self.api.alta(self.datos(correo="ana@empresa..com")))

    def test_corte_no_se_presenta_como_mala_contrasena(self):
        self.api._conexion = mock.Mock(side_effect=imaplib.IMAP4.abort("corte"))
        self.assertNotIn("contraseña", self.api.alta(self.datos())["error"])

    def test_clave_compartida_no_se_borra_al_quitar_otro(self):
        uno = self.alta()
        self.alta(correo="alias@empresa.com", usuario="ana@empresa.com")
        self.api.quitar(uno)
        self.assertEqual(1, len(self.claves))

    def test_si_no_se_puede_programar_el_buzon_queda_sin_repetir(self):
        self.api._programar = mock.Mock(side_effect=RuntimeError("no deja"))
        respuesta = self.api.alta(self.datos(repetir="dia"))
        self.assertIn("aviso", respuesta)
        self.assertEqual("no", bz.buscar(respuesta["id"])["repetir"])

    def test_comprobar_copia(self):
        ident = self.alta()
        self.api.copiar(ident)
        self.esperar()
        next((self.tmp / "copias").rglob("7-1.eml")).write_bytes(b"roto")
        self.assertEqual({}, self.api.comprobar(ident))
        self.assertEqual("problemas", self.esperar()["estado"])

    def test_opinion_solo_abre_el_correo(self):
        with mock.patch("webbrowser.open") as abrir:
            self.assertIn("error", self.api.enviar_opinion("  "))
            self.assertEqual({}, self.api.enviar_opinion("va bien & rápido"))
        url = abrir.call_args[0][0]
        self.assertTrue(url.startswith("mailto:hola@thebits.net?"))
        self.assertIn("%26", url)

    def test_la_clave_guardada_no_viaja_a_otro_servidor(self):
        self.alta()
        self.api._conexion = mock.Mock()
        with mock.patch.object(self.api, "mirar_copia", return_value={}):
            respuesta = self.api.restaurar({"carpeta": "x", "correo": "ana@empresa.com",
                                            "servidor": "otro.ejemplo.com"})
        self.assertEqual("clave", respuesta["campo"])
        self.api._conexion.assert_not_called()

    def test_desinstalar_quita_tareas_y_claves_pero_no_las_copias(self):
        ident = self.alta()
        self.api.copiar(ident)
        self.esperar()
        with mock.patch("tareas.borrar_todas") as tareas_, \
                mock.patch("tareas.poner_arranque") as arranque, \
                mock.patch("almacen.borrar") as claves:
            self.assertEqual(0, app.main(["--desinstalar", "--credenciales"]))
        self.assertEqual([ident], tareas_.call_args[0][0])
        claves.assert_called_once()
        arranque.assert_called_once_with(False)
        self.assertTrue(list((self.tmp / "copias").rglob("*.eml")))

    def test_programar_a_medias_no_deja_la_tarea(self):
        with mock.patch("tareas.crear", side_effect=[None, RuntimeError("no")]), \
                mock.patch("tareas.borrar") as borrar:
            with self.assertRaises(RuntimeError):
                tareas.programar("abc", "dia", "09:00")
        borrar.assert_called_once_with("abc")

    def falla_con(self, errores, **datos):
        def sesion(servidor, puerto, usuario, clave, conexion):
            raise errores.get(servidor, errores["*"])

        with mock.patch("copia_correo.Buzon", side_effect=sesion):
            return self.api.alta(self.datos(**datos))

    def test_cada_fallo_dice_que_ha_sido(self):
        no_existe = socket.gaierror(11001, "no existe")
        mala = imaplib.IMAP4.error("AUTHENTICATIONFAILED")
        casos = [
            ({"*": no_existe}, {}, "Comprueba que tienes internet"),
            ({"*": no_existe, app_api.bz.SERVIDOR_THEBITS: mala}, {}, "El usuario o la contraseña no son correctos"),
            ({"*": no_existe, "mail.empresa.com": mala}, {}, "El usuario o la contraseña no son correctos"),
            ({"*": no_existe}, {"servidor": "x.empresa.com"}, "Servidor no encontrado: x.empresa.com"),
            ({"*": mala}, {"servidor": "x.empresa.com"}, "contraseña no son correctos para x.empresa.com"),
            ({"*": TimeoutError()}, {"servidor": "x.empresa.com"}, "no responde"),
            ({"*": ssl.SSLCertVerificationError()}, {"servidor": "x.empresa.com"}, "certificado"),
            ({"*": ssl.SSLError()}, {"servidor": "x.empresa.com"}, "puerto IMAP"),
            ({"*": imaplib.IMAP4.error("[LIMIT] too many")}, {"servidor": "x.empresa.com"}, "conexiones"),
        ]
        for errores, datos, esperado in casos:
            with self.subTest(esperado=esperado, datos=datos):
                self.assertIn(esperado, self.falla_con(errores, **datos)["error"])

    def test_atrasado(self):
        hace = (datetime.now() - timedelta(days=3)).isoformat()
        self.assertTrue(bz.atrasado({"repetir": "dia", "creado": hace}))
        self.assertFalse(bz.atrasado({"repetir": "semana", "creado": hace}))
        self.assertFalse(bz.atrasado({"repetir": "no", "creado": hace}))

    def test_archivo_de_buzones_danado_se_aparta(self):
        self.alta()
        (self.tmp / "datos" / "buzones.json").write_text("{roto")
        self.assertEqual([], bz.cargar())
        self.assertEqual(1, len(list((self.tmp / "datos").glob("buzones-danado-*"))))

    def test_xml_de_la_tarea(self):
        for repetir in bz.PERIODOS:
            texto = tareas.xml_tarea(r"C:\A & B\x.exe", "--copia 1",
                                     tareas.disparador_calendario(repetir, "09:00"))
            xml.dom.minidom.parseString(texto.replace('encoding="UTF-16"', 'encoding="UTF-8"'))
            self.assertIn("<StartWhenAvailable>true", texto)

    def test_deteccion(self):
        self.assertEqual("google", bz.tipo_de("a@x.com", lambda d: "mx = aspmx.l.google.com"))
        self.assertEqual("microsoft",
                         bz.tipo_de("a@x.com", lambda d: "x.mail.protection.outlook.com"))
        self.assertEqual("otro", bz.tipo_de("a@x.com", lambda d: ""))


if __name__ == "__main__":
    unittest.main()
