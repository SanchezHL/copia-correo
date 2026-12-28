"""Fallos encontrados en la revisión del 2026-12-22: cada prueba reproduce uno."""
import imaplib
import json
import shutil
import unittest
from pathlib import Path
from unittest import mock

import copia_correo as cc
import test_copia_correo as base
from test_copia_correo import FECHA, correo

CALLADO = lambda texto: None


class Base(base.Pruebas):
    """Reutiliza el montaje sin repetir las pruebas heredadas."""

    def copia(self):
        return self.tmp / "a@b.c"

    def restaurar(self, destino):
        return cc.restaurar_buzon(self.buzon(destino), self.copia(), aviso=CALLADO)


for _nombre in [n for n in dir(base.Pruebas) if n.startswith("test_")]:
    setattr(Base, _nombre, None)


class Copia(Base):
    def test_sin_carpetas_no_es_completa(self):
        self.origen.carpetas.clear()
        self.assertFalse(self.copiar()["completo"])

    def test_busqueda_rechazada_no_es_completa(self):
        self.origen.rechaza_search = True
        self.assertFalse(self.copiar()["completo"])

    def test_copia_interrumpida_se_detecta(self):
        with mock.patch.object(cc.Buzon, "lote", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.copiar()
        self.assertTrue(cc.verificar(self.tmp)[2])

    def test_resumen_danado_no_revienta(self):
        self.copiar()
        (self.copia() / "resumen.json").write_text("{a medias", encoding="utf-8")
        self.assertTrue(cc.verificar(self.tmp)[2])

    def test_carpeta_borrada_se_detecta(self):
        self.copiar()
        shutil.rmtree(next(self.copia().glob("INBOX_*")))
        self.assertTrue(cc.verificar(self.tmp)[2])

    def test_cambio_de_contenido_con_igual_tamano(self):
        self.copiar()
        ruta = next(self.copia().rglob("7-1.eml"))
        ruta.write_bytes(b"x" * ruta.stat().st_size)
        self.assertEqual(1, len(cc.verificar(self.tmp)[2]))
        self.copiar()
        self.assertEqual([], cc.verificar(self.tmp)[2])

    def test_disco_lleno_para_la_copia_sin_restos(self):
        real = Path.replace

        def lleno(ruta, destino):
            if str(destino).endswith(".eml"):
                raise OSError(28, "disco lleno")
            return real(ruta, destino)

        with mock.patch.object(Path, "replace", lleno):
            with self.assertRaises(cc.ErrorDisco):
                self.copiar()
        self.assertEqual([], list(self.tmp.rglob("*.tmp")))
        self.assertTrue(cc.verificar(self.tmp)[2])

    def test_nombre_de_carpeta_raro_no_revienta(self):
        self.assertEqual("a&!!!-b", cc.utf7_imap("a&!!!-b"))
        self.origen.carpetas["Caf\u00e9"] = []
        resumen = self.copiar()
        self.assertEqual(2, resumen["carpetas"][0]["copiados"])

    def test_carpeta_inexistente_se_ignora(self):
        self.origen.marcas["Fantasma"] = "\\NonExistent"
        self.origen.carpetas["Fantasma"] = []
        self.assertNotIn("Fantasma", [f["carpeta"] for f in self.copiar()["carpetas"]])


class Conexion(Base):
    def test_reintenta_aunque_falle_la_primera_reconexion(self):
        b = self.buzon(self.origen)
        abrir, intentos = b.abrir, []

        def abrir_mal_una_vez():
            intentos.append(1)
            if len(intentos) == 1:
                raise OSError("sin red")
            abrir()

        b.abrir = abrir_mal_una_vez
        b.m.shutdown()
        with mock.patch("time.sleep"):
            self.assertEqual(3, len(b.carpetas()))

    def test_carpeta_que_cambia_al_reconectar(self):
        b = self.buzon(self.origen)
        b.examinar("INBOX")
        self.origen.validez = 8
        b.m.shutdown()
        with mock.patch("time.sleep"), self.assertRaises(RuntimeError):
            b.mensaje(1)


class Restauracion(Base):
    def test_un_corte_no_pierde_ni_duplica(self):
        self.copiar()
        nuevo = self.servidor({"INBOX": []})
        nuevo.cortar_tras_append = 1
        with mock.patch("time.sleep"):
            self.assertEqual(0, self.restaurar(nuevo)[2])
        self.assertEqual(3, sum(map(len, nuevo.carpetas.values())))

    def test_un_mensaje_rechazado_no_para_el_resto(self):
        self.copiar()
        nuevo = self.servidor({"INBOX": []})
        nuevo.rechaza_cuerpo = b"cuerpo 1"
        self.assertEqual((2, 0, 1), self.restaurar(nuevo))

    def test_marcas_no_admitidas(self):
        self.copiar()
        nuevo = self.servidor({"INBOX": []})
        nuevo.rechaza_marcas = True
        self.assertEqual((3, 0, 0), self.restaurar(nuevo))

    def test_saltos_de_linea_sueltos_no_duplican(self):
        self.origen.carpetas = {"INBOX": [(b"Subject: x\n\nuna\notra\n", "", FECHA)]}
        self.copiar()
        nuevo = self.servidor({"INBOX": []})
        self.restaurar(nuevo)
        self.assertEqual((0, 1, 0), self.restaurar(nuevo))

    def test_mismo_identificador_distinto_correo(self):
        igual = b"Message-ID: <r@p>\r\nSubject: %s\r\n\r\nx\r\n"
        self.origen.carpetas = {"INBOX": [(igual % b"uno", "", FECHA), (igual % b"dos", "", FECHA)]}
        self.copiar()
        self.assertEqual((2, 0, 0), self.restaurar(self.servidor({"INBOX": []})))

    def test_carpeta_equivocada_da_error(self):
        with self.assertRaises(ValueError):
            cc.restaurar_buzon(self.buzon(self.origen), self.tmp, aviso=CALLADO)

    def test_enviados_van_a_enviados_del_destino(self):
        self.origen.carpetas = {"INBOX": [], "INBOX.Sent": [(correo(9), "", FECHA)],
                                "INBOX.Clientes": [(correo(8), "", FECHA)]}
        self.origen.marcas["INBOX.Sent"] = "\\Sent"
        self.copiar()
        nuevo = self.servidor({"INBOX": [], "[Gmail]/Enviados": []})
        nuevo.marcas["[Gmail]/Enviados"] = "\\Sent"
        nuevo.separador = "/"
        self.restaurar(nuevo)
        self.assertEqual(1, len(nuevo.carpetas["[Gmail]/Enviados"]))
        self.assertIn("Clientes", nuevo.carpetas)


del Base
if __name__ == "__main__":
    unittest.main()
