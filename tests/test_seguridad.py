"""Lo que un correo recibido, un archivo tocado o una página ajena no deben poder hacer."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import app_api
import buscar
import copia_correo as cc
import test_copia_correo as base

RARA = (b"Message-ID: <rara@x>\r\nSubject: hola\r\nContent-Type: text/plain; a*\r\n"
        b"\r\nx\r\n")  # con esta línea, el analizador de Python falla
UI = Path(__file__).resolve().parent.parent / "ui"


def carpeta_con(raiz, crudo):
    d = raiz / "INBOX_x"
    d.mkdir(parents=True)
    (d / "carpeta.json").write_text('{"nombre_imap": "INBOX"}', encoding="utf-8")
    (d / "1-1.eml").write_bytes(crudo)
    (d / "indice.jsonl").write_text(json.dumps({"clave": "1-1", "bytes": len(crudo)}),
                                    encoding="utf-8")


class CorreoHostil(base.Pruebas):
    """Reutiliza el servidor de prueba; las pruebas heredadas no se repiten aquí."""

    def test_una_cabecera_rota_no_detiene_la_copia(self):
        self.assertEqual("hola", cc.cabeceras(RARA)["asunto"])
        self.origen = self.servidor({"INBOX": [(base.correo(1), "", base.FECHA),
                                               (RARA, "", base.FECHA),
                                               (base.correo(3), "", base.FECHA)]})
        resumen = self.copiar()
        self.assertTrue(resumen["completo"])
        self.assertEqual(3, len(list(self.tmp.rglob("*.eml"))))

    def test_se_puede_ver_el_correo_con_la_cabecera_rota(self):
        carpeta_con(self.tmp, RARA)
        self.assertEqual("hola", buscar.leer(self.tmp, "INBOX_x", "1-1")["asunto"])


for nombre in [n for n in vars(base.Pruebas) if n.startswith("test_")]:
    setattr(CorreoHostil, nombre, None)


class VerCorreo(unittest.TestCase):
    def ver(self, cuerpo, tipo=b"text/html"):
        with tempfile.TemporaryDirectory() as t:
            carpeta_con(Path(t), b"Content-Type: " + tipo + b"\r\n\r\n" + cuerpo)
            antes = time.monotonic()
            correo = buscar.leer(Path(t), "INBOX_x", "1-1")
            self.assertLess(time.monotonic() - antes, 4)
            return correo["texto"]

    def test_un_html_preparado_no_cuelga_la_app(self):
        for cuerpo in (b"<" * 200_000, b"<style>" * 20_000, b"<a " * 60_000, b" \n" * 100_000):
            self.ver(cuerpo)

    def test_el_texto_se_lee_sin_estilos_ni_programas(self):
        texto = self.ver(b"<html><head><title>t</title><style>p{}</style></head><body>"
                         b"<p>Hola &amp; adi&oacute;s</p><script>x()</script>Fin<br>ya</body>")
        self.assertEqual("Hola & adiós\nFin\nya", texto)


class Pantalla(unittest.TestCase):
    def test_solo_se_entregan_funciones_publicas(self):
        api = app_api.Api()
        nombres = [f.__name__ for f in app_api.publicos(api)]
        self.assertIn("inicio", nombres)
        self.assertFalse([n for n in nombres if n.startswith("_")])

    def test_un_resumen_tocado_no_mete_codigo_en_la_pantalla(self):
        with tempfile.TemporaryDirectory() as t:
            veneno = '<meta http-equiv="refresh" content="0;url=http://x">'
            (Path(t) / "resumen.json").write_text(json.dumps({"carpetas": [
                {"carpeta": "INBOX", "copiados": veneno, "en_servidor": veneno}]}), encoding="utf-8")
            with mock.patch("buzones.buscar", return_value={"correo": "a@x"}), \
                    mock.patch("buzones.carpeta_de", return_value=t), \
                    mock.patch("historial.leer", return_value=[]):
                self.assertNotIn(veneno, json.dumps(app_api.Api().historial("1")))

    def test_la_politica_de_la_pagina(self):
        pagina = (UI / "index.html").read_text(encoding="utf-8")
        for regla in ("script-src 'self';", "form-action 'none'", "base-uri 'none'"):
            self.assertIn(regla, pagina)


if __name__ == "__main__":
    unittest.main()
