"""Los errores de la versión 1.0.1 que se ven sin abrir la ventana. Uno por prueba,
con el número del informe. Todas fallan con la 1.0.1. Los de la ventana: test_ui.py."""
import contextlib
import imaplib
import io
import os
import socket
import unittest
from pathlib import Path
from unittest import mock

import app_api
import buzones as bz
import copia_correo as cc
import registro
import test_app
import test_copia_correo as base
from test_copia_correo import FECHA, correo


class Aplicacion(test_app.Aplicacion):
    def copiar(self, ident):
        self.assertEqual({}, self.api.copiar(ident))
        return self.esperar()

    def carpeta(self):
        return next((self.tmp / "copias").rglob("INBOX_*"))

    def estropear(self):
        (self.carpeta() / "7-1.eml").write_bytes(b"roto")

    def test_01_una_copia_fallida_no_borra_lo_guardado(self):
        ident = self.alta()
        self.copiar(ident)
        self.api._conexion = mock.Mock(side_effect=OSError("sin red"))
        self.assertEqual("fallo", self.copiar(ident)["estado"])
        self.assertEqual(2, self.api.inicio()["buzones"][0].get("guardados"))

    def test_02_si_revisar_ve_danos_inicio_lo_dice(self):
        ident = self.alta()
        self.copiar(ident)
        self.estropear()
        self.api.comprobar(ident)
        self.esperar()
        self.assertNotEqual("bien", self.api.inicio()["buzones"][0]["ultima"]["estado"])

    def test_03_lo_danado_se_repara_al_volver_a_guardar(self):
        ident = self.alta()
        self.copiar(ident)
        archivo = self.carpeta() / "7-1.eml"
        antes = archivo.stat()
        archivo.write_bytes(b"x" * antes.st_size)  # mismo tamaño y misma fecha
        os.utime(archivo, ns=(antes.st_atime_ns, antes.st_mtime_ns))
        self.api.comprobar(ident)
        self.assertEqual("problemas", self.esperar()["estado"])
        self.copiar(ident)
        self.assertEqual(correo(1), archivo.read_bytes())

    def test_04_carpeta_sin_permiso_no_rompe_el_inicio(self):
        ident = self.alta()
        self.copiar(ident)
        with mock.patch.object(Path, "is_file", side_effect=PermissionError("no")):
            self.assertTrue(self.api.inicio()["buzones"][0]["falta"])

    def test_05_dos_altas_a_la_vez_no_duplican(self):
        def conectar(servidor, puerto):
            if not bz.cargar():  # la otra alta termina mientras esta entra
                bz.guardar([{"id": "otra", "correo": "ana@empresa.com"}])
            return self.conectar(servidor, puerto)
        self.api._conexion = conectar
        self.assertIn("error", self.api.alta(self.datos()))
        self.assertEqual(1, len(bz.cargar()))

    def test_08_no_se_quita_mientras_se_guarda_solo(self):
        ident = self.alta()
        with bz.bloqueo(ident):
            self.assertIn("error", self.api.quitar(ident))
        self.assertEqual(1, len(bz.cargar()))

    def test_09_al_abrir_vuelven_las_copias_automaticas(self):
        ident = self.alta(repetir="dia")
        hechas = []
        api = app_api.Api(programar=lambda *a: hechas.append(a), existe=lambda i: False)
        api._reprogramar()
        self.assertEqual([(ident, "dia", "09:00")], hechas)

    def test_10_el_registro_no_guarda_direcciones(self):
        antes = list(registro.log.handlers)
        registro.activar("prueba")
        nuevo = [h for h in registro.log.handlers if h not in antes]
        try:
            try:
                raise OSError(r"C:\copias\ana@empresa.com\INBOX")
            except OSError:
                registro.log.exception("fallo de ana@empresa.com")
        finally:
            for h in nuevo:
                registro.log.removeHandler(h)
                h.close()
        self.assertNotIn("ana@", registro.ruta().read_text(encoding="utf-8"))

    def test_11_revisar_durante_la_copia_automatica_lo_explica(self):
        ident = self.alta()
        self.copiar(ident)
        with bz.bloqueo(ident):
            self.assertIn("Espera", self.api.comprobar(ident).get("error", ""))

    def test_12_inicio_sabe_que_se_esta_guardando_solo(self):
        ident = self.alta()
        with bz.bloqueo(ident):
            self.assertTrue(self.api.inicio()["buzones"][0].get("copiando"))

    def test_23_vale_elegir_la_carpeta_que_contiene_las_copias(self):
        ident = self.alta()
        self.copiar(ident)
        self.assertEqual(2, self.api.mirar_copia(str(self.tmp / "copias")).get("ultima"))

    def test_24_contrasena_mala_no_es_servidor_no_encontrado(self):
        mala = imaplib.IMAP4.error("AUTHENTICATIONFAILED")
        respuesta = self.falla_con({"*": socket.gaierror(1, "no"), bz.SERVIDOR_THEBITS: mala})
        self.assertEqual("clave", respuesta["campo"])
        self.assertIn("contraseña", respuesta["error"])


# las pruebas heredadas ya se pasan en test_app.py
for nombre in [n for n in dir(test_app.Aplicacion) if n.startswith("test_")]:
    setattr(Aplicacion, nombre, None)


class Motor(base.Pruebas):
    def hacer(self, origen, nombre="copia"):
        return cc.copiar_buzon(self.buzon(origen), self.tmp / nombre, aviso=lambda t: None)

    def subir(self, destino, nombre="copia", **k):
        return cc.restaurar_buzon(self.buzon(destino), self.tmp / nombre, aviso=lambda t: None, **k)

    def test_13_un_correo_de_1970_no_bloquea_la_carpeta(self):
        self.hacer(self.servidor({"INBOX": [
            (correo(1), "", FECHA), (correo(3, ident=False), "", "01-Jan-1970 00:00:00 +0100")]}))
        self.assertEqual((2, 0, 0), self.subir(self.servidor({"INBOX": []})))

    def test_14_un_corte_no_da_por_subido_un_correo_parecido(self):
        a = b"Message-ID: <r@p>\r\nSubject: informe\r\n\r\nversion A\r\n"
        b = a.replace(b"version A", b"version B")
        self.hacer(self.servidor({"INBOX": [(a, "", FECHA), (b, "", FECHA)]}))
        destino = self.servidor({"INBOX": [(a, "", FECHA)]})
        destino.cortar_antes_append = 1
        with mock.patch("time.sleep"):
            self.subir(destino)
        self.assertEqual(sorted([a, b]), sorted(m[0] for m in destino.carpetas["INBOX"]))

    def test_15_un_fallo_de_lectura_no_aparta_un_correo_bueno(self):
        origen = self.servidor({"INBOX": [(correo(1), "", FECHA), (correo(2), "", FECHA)]})
        self.hacer(origen)
        del origen.carpetas["INBOX"][1]
        real, veces = Path.stat, []

        def stat(ruta, *a, **k):
            if ruta.name == "7-2.eml" and not veces:
                veces.append(1)
                raise OSError(22, "error de red pasajero")
            return real(ruta, *a, **k)

        with mock.patch.object(Path, "stat", stat):
            self.assertEqual(0, self.hacer(origen)["perdidos"])
        self.assertEqual(1, len(list(self.tmp.rglob("7-2.eml"))))

    def test_16_una_cabecera_rota_no_duplica_al_repetir(self):
        raro = (b"Received: x\r\nlinea suelta sin dos puntos\r\n"
                b"Message-ID: <z@p>\r\nSubject: s\r\n\r\ncuerpo\r\n")
        self.hacer(self.servidor({"INBOX": [(raro, "", FECHA)]}))
        destino = self.servidor({"INBOX": []})
        for _ in range(3):
            self.subir(destino)
        self.assertEqual(1, len(destino.carpetas["INBOX"]))

    def test_17_lista_danada_no_impide_recuperar(self):
        self.hacer(self.servidor({"INBOX": [(correo(1), "", FECHA)]}))
        next(self.tmp.rglob("presentes.json")).write_bytes(b"\0" * 8)
        self.assertEqual((1, 0, 0), self.subir(self.servidor({"INBOX": []}), solo_ultima=True))

    def test_18_correos_iguales_de_dias_distintos_vuelven_todos(self):
        m = b"Subject: copia OK\r\n\r\nTodo bien\r\n"
        self.hacer(self.servidor({"INBOX": [(m, "", f"0{d}-Jan-2024 03:00:00 +0100") for d in (1, 2, 3)]}))
        self.assertEqual(3, self.subir(self.servidor({"INBOX": []}))[0])

    def test_19_un_byte_estropeado_no_rompe_la_copia(self):
        origen = self.servidor({"INBOX": [(correo(1), "", FECHA)]})
        self.hacer(origen)
        with next(self.tmp.rglob("indice.jsonl")).open("ab") as f:
            f.write(b"\n\xff\xfe basura\n")
        self.assertTrue(self.hacer(origen)["completo"])
        self.assertEqual([], cc.verificar(self.tmp / "copia")[2])

    def test_20_carpeta_borrada_no_avisa_para_siempre(self):
        origen = self.servidor({"INBOX": [(correo(1), "", FECHA)], "Vieja": [(correo(2), "", FECHA)]})
        self.hacer(origen)
        del origen.carpetas["Vieja"]
        next((self.tmp / "copia").glob("Vieja_*/7-1.eml")).unlink()
        self.hacer(origen)
        self.assertEqual([], cc.verificar(self.tmp / "copia")[2])

    def test_21_una_cuenta_que_falla_no_para_las_demas(self):
        buena = self.servidor({"INBOX": [(correo(1), "", FECHA)]})

        class Rota(cc.Buzon):
            def carpetas(self):
                raise RuntimeError("no se puede listar las carpetas")

        conectar = lambda h, p: imaplib.IMAP4(h, p, timeout=10)
        rota = Rota("127.0.0.1", buena.server_address[1], "mala@b.c", "x", conectar)
        cuentas = self.tmp / "cuentas.txt"
        cuentas.write_text("mala@b.c\nbuena@b.c\n")
        entradas = ([("mala@b.c", rota), ("buena@b.c", self.buzon(buena))], [])
        with mock.patch("copia_correo.pedir_acceso", return_value=entradas), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(1, cc.main(["copiar", "--servidor", "x", "--cuentas", str(cuentas),
                                         "--destino", str(self.tmp / "d")]))
        self.assertTrue((self.tmp / "d" / "buena@b.c").exists())


for nombre in [n for n in dir(base.Pruebas) if n.startswith("test_")]:
    setattr(Motor, nombre, None)

if __name__ == "__main__":
    unittest.main()
