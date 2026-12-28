"""Copiar y restaurar en un buzón vacío no pierde nada: carpetas (también vacías),
correos, adjuntos, marcas y fechas."""
import base64
import unittest

import copia_correo as cc
import test_copia_correo as base

OTRA = "17-Mar-2019 23:59:01 +0200"
ADJUNTO = (b"Message-ID: <adj@prueba>\r\nSubject: =?utf-8?q?Factura_de_a=C3=B1o?=\r\n"
           b"Content-Type: multipart/mixed; boundary=x\r\n\r\n--x\r\nContent-Type: text/plain\r\n"
           b"\r\nhola\r\n--x\r\nContent-Type: application/pdf; name=f.pdf\r\n"
           b"Content-Transfer-Encoding: base64\r\n\r\n" + base64.encodebytes(bytes(range(256)) * 400)
           .replace(b"\n", b"\r\n") + b"--x--\r\n")
CRUDO = b"Subject: latin1\r\n\r\nse\xf1or \xff\x00 fin\r\n"  # bytes tal cual, sin recodificar
REPETIDO = base.correo(7)


class Fidelidad(base.Pruebas):
    def test_ida_y_vuelta(self):
        origen = self.servidor({
            "INBOX": [(ADJUNTO, "\\Seen \\Flagged", OTRA), (CRUDO, "\\Answered", base.FECHA),
                      (REPETIDO, "", base.FECHA), (REPETIDO, "", base.FECHA)],
            "INBOX.Sent": [(base.correo(8), "\\Seen $Forwarded", OTRA)],
            "INBOX.Drafts": [(base.correo(9), "\\Draft", base.FECHA)],
            "INBOX.Trash": [(base.correo(10), "", base.FECHA)],
            "INBOX.Junk": [(base.correo(11), "", base.FECHA)],
            "INBOX.Clientes.2023": [(base.correo(12, ident=False), "", OTRA)],
            "INBOX.Vac&AO0-a": [],
        })
        resumen = cc.copiar_buzon(self.buzon(origen), self.tmp / "c", aviso=lambda t: None)
        self.assertTrue(resumen["completo"])
        nuevo = self.servidor({"INBOX": []})
        subidos, omitidos, fallos = cc.restaurar_buzon(
            self.buzon(nuevo), self.tmp / "c", aviso=lambda t: None, solo_ultima=True)
        self.assertEqual((9, 0, 0), (subidos, omitidos, fallos))
        self.assertEqual(set(origen.carpetas), set(nuevo.carpetas))
        for nombre, correos in origen.carpetas.items():
            self.assertEqual(sorted(correos), sorted(nuevo.carpetas[nombre]), nombre)


for nombre in [n for n in dir(base.Pruebas) if n.startswith("test_")]:
    setattr(Fidelidad, nombre, None)
del nombre

if __name__ == "__main__":
    unittest.main()
