"""Correo importado de archivos: se ve, se busca y se restaura como una copia."""
import email
import email.policy
import json
import mailbox
import time
import unittest
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

import buscar
import copia_correo as cc
import importar
import test_extras as base


def correo(asunto, cuerpo="hola"):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = "Ana <ana@x.es>", "luis@x.es", asunto
    m["Date"] = "Mon, 02 Mar 2026 10:00:00 +0100"
    m.set_content(cuerpo)
    return m


class Entrada:
    def __init__(self, tipo, valor):
        self.entry_type, self.data_as_string = tipo, valor


class Adjunto:
    def __init__(self, nombre, datos):
        self.record_sets = [mock.Mock(entries=[Entrada(0x3707, nombre)])]
        self.size, self._datos = len(datos), datos

    def read_buffer(self, n):
        return self._datos[:n]


class MensajePst:
    """Lo que la librería de PST entrega de un correo."""
    transport_headers = ("From: Ana <ana@x.es>\r\nTo: luis@x.es\r\nSubject: =?utf-8?q?Factura_n=C2=BA_1?=\r\n"
                         "Content-Type: multipart/mixed; boundary=viejo\r\nDate: Mon, 02 Mar 2026 10:00:00 +0100\r\n")
    subject, sender_name = "Factura", "Ana"
    plain_text_body, html_body = b"texto plano", b"<p>texto</p>"
    delivery_time = datetime(2026, 3, 2, 9, 0, tzinfo=timezone.utc)
    record_sets = []
    adjuntos = [Adjunto("../../factura.pdf", b"%PDF-1")]
    number_of_attachments = 1

    def get_attachment(self, n):
        return self.adjuntos[n]


class Archivos(base.Con):
    def acabar(self):
        while self.api.estado_trabajo()["activo"]:
            time.sleep(0.02)
        return self.api.estado_trabajo()["resultado"]

    def test_mbox_se_importa_se_busca_y_se_quita_sin_tocar_el_original(self):
        ruta = self.tmp / "viejo.mbox"
        caja = mailbox.mbox(ruta)
        for n in (1, 2):
            caja.add(correo(f"Presupuesto {n}"))
        caja.close()
        antes = ruta.read_bytes()
        self.api._importar(ruta)
        r = self.acabar()
        self.assertEqual(("bien", 2), (r["estado"], r["correos"]))
        i = self.api.inicio()["importados"][0]
        self.assertEqual(2, buscar.buscar(Path(i["carpeta"]), "presupuesto")["total"])
        self.assertEqual(([], 2), (cc.verificar(Path(i["carpeta"]), completa=True)[2], self.api.mirar_copia(i["carpeta"])["todo"]))
        self.assertEqual({}, self.api.quitar_importado(i["id"], True))
        self.assertEqual(([], False, antes), (self.api.inicio()["importados"], Path(i["carpeta"]).exists(), ruta.read_bytes()))

    def test_carpeta_de_eml_conserva_subcarpetas_y_nombres_con_acentos(self):
        raiz = self.tmp / "sueltos"
        (raiz / "Año & más").mkdir(parents=True)
        (raiz / "Año & más" / "a.eml").write_bytes(correo("uno").as_bytes())
        r = importar.importar(raiz, self.tmp / "salida")
        self.assertEqual(1, r["correos"])
        meta = json.loads(next((self.tmp / "salida").glob("*/carpeta.json")).read_text(encoding="utf-8"))
        self.assertTrue(meta["nombre_imap"].isascii())
        self.assertEqual("Año & más", cc.utf7_imap(meta["nombre_imap"]))

    def test_un_correo_de_outlook_se_reconstruye_con_cabeceras_y_adjunto(self):
        cuerpo, cuando = importar.mensaje_de_pst(MensajePst())
        m = importar.email.message_from_bytes(cuerpo, policy=importar.email.policy.default)
        self.assertEqual("Factura nº 1", str(m["Subject"]))
        self.assertEqual("texto plano", m.get_body(("plain",)).get_content().strip())
        self.assertIn("<p>texto</p>", m.get_body(("html",)).get_content())
        adjunto = next(m.iter_attachments())
        self.assertEqual(b"%PDF-1", adjunto.get_content())
        self.assertEqual(2026, cuando.year)

    def test_lo_que_no_es_correo_avisa_y_no_deja_restos(self):
        for nombre, datos in (("nada.mbox", b"no soy correo"), ("roto.pst", b"tampoco")):
            (self.tmp / nombre).write_bytes(datos)
            with self.assertRaises(importar.NoValido):
                importar.importar(self.tmp / nombre, self.tmp / "salida")
            self.assertFalse((self.tmp / "salida").exists())

    def test_mbox_no_parte_un_correo_por_una_frase_y_quita_el_escape(self):
        ruta = self.tmp / "f.mbox"
        ruta.write_bytes(b"From - Mon Mar 02 10:00:00 2026\nSubject: uno\n\nhola\n\nFrom ahora en adelante\n>From aqui\n\n"
                         b"From - Mon Mar 02 11:00:00 2026\nSubject: dos\n\nadios\n")
        r = importar.importar(ruta, self.tmp / "s")
        self.assertEqual(2, r["correos"])
        uno = next((self.tmp / "s").rglob("1-1.eml")).read_bytes()
        self.assertIn(b"\r\nFrom ahora en adelante\r\nFrom aqui\r\n", uno)

    def test_pst_conserva_todos_los_destinatarios(self):
        class Enviado(MensajePst):
            transport_headers = ""
            record_sets = [mock.Mock(entries=[Entrada(0x0E04, "Ventas: Norte; 'García, Luis'; Marta")])]
        texto = importar.mensaje_de_pst(Enviado())[0]
        para = email.message_from_bytes(texto, policy=email.policy.default)["To"]
        self.assertEqual(["Ventas: Norte", "García, Luis", "Marta"], [a.display_name for a in para.addresses])

    def test_subcarpetas_de_entrada_y_fallo_de_disco_sin_restos(self):
        raiz = self.tmp / "r"
        (raiz / "Inbox" / "Clientes").mkdir(parents=True)
        (raiz / "Inbox" / "Clientes" / "a.eml").write_bytes(correo("uno").as_bytes())
        importar.importar(raiz, self.tmp / "bien")
        self.assertEqual(["INBOX/Clientes"], [json.loads(p.read_text(encoding="utf-8"))["nombre_imap"]
                                              for p in (self.tmp / "bien").rglob("carpeta.json")])
        with mock.patch.object(cc, "guardar_correo", side_effect=cc.ErrorDisco("lleno")):
            with self.assertRaises(cc.ErrorDisco):
                importar.importar(raiz, self.tmp / "mal")
        self.assertFalse((self.tmp / "mal").exists())

if __name__ == "__main__":
    unittest.main()
