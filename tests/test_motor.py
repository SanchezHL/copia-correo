"""Progreso, cancelación, restaurar la última copia y Gmail."""
import unittest

import copia_correo as cc
import test_copia_correo as base
from test_copia_correo import FECHA, correo

CALLADO = lambda texto: None


class Base(base.Pruebas):
    def copiar_con(self, **mas):
        return cc.copiar_buzon(self.buzon(self.origen), self.tmp / "a@b.c", aviso=CALLADO, **mas)


for _nombre in [n for n in dir(base.Pruebas) if n.startswith("test_")]:
    setattr(Base, _nombre, None)


class Motor(Base):
    def test_progreso_llega_al_total(self):
        pasos = []
        self.copiar_con(progreso=pasos.append)
        self.assertEqual((3, 3), (pasos[-1]["hechos"], pasos[-1]["total"]))

    def test_cancelar_deja_la_copia_incompleta_y_luego_termina(self):
        pasos = []
        with self.assertRaises(cc.Cancelado):
            self.copiar_con(progreso=pasos.append, parar=lambda: len(pasos) > 1)
        self.assertTrue(cc.verificar(self.tmp)[2])
        self.assertTrue(self.copiar_con()["completo"])

    def test_restaurar_como_la_ultima_copia(self):
        self.copiar_con()
        del self.origen.carpetas["INBOX"][1]
        self.copiar_con()
        for ultima, subidos in ((True, 2), (False, 3)):
            nuevo = self.servidor({"INBOX": []})
            resultado = cc.restaurar_buzon(self.buzon(nuevo), self.tmp / "a@b.c",
                                           aviso=CALLADO, solo_ultima=ultima)
            self.assertEqual((subidos, 0, 0), resultado)

    def test_gmail_no_descarga_dos_veces(self):
        self.origen.carpetas = {
            "INBOX": [(correo(1), "", FECHA)],
            "[Gmail]/Todos": [(correo(1), "", FECHA), (correo(2), "", FECHA)],
            "[Gmail]/Destacados": [(correo(1), "", FECHA)],
        }
        self.origen.marcas = {"[Gmail]/Todos": "\\All", "[Gmail]/Destacados": "\\Flagged"}
        self.origen.gmail = True
        self.origen.separador = "/"
        resumen = self.copiar_con()
        self.assertTrue(resumen["completo"])
        self.assertEqual(2, len(list(self.tmp.rglob("*.eml"))))
        self.assertEqual(2, len(resumen["carpetas"]))


del Base
if __name__ == "__main__":
    unittest.main()
