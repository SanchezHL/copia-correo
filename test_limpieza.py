"""Limpieza automática tras la copia programada, contra el servidor de pruebas."""
import os
import unittest

import app_api
import buzones as bz
import historial
import test_copia_correo as base

VIEJA, NUEVA = "05-Jan-2020 10:00:00 +0100", "05-Dec-2026 10:00:00 +0100"


class Limpieza(base.Pruebas):
    def setUp(self):
        super().setUp()
        self.origen = self.servidor({
            "INBOX": [(base.correo(1), "\\Seen", VIEJA), (base.correo(2), "\\Flagged", VIEJA),
                      (base.correo(3), "", NUEVA)],
            "INBOX.Drafts": [(base.correo(4), "", VIEJA)],
        })
        self.copiar()
        self.origen.condstore = True
        datos = base.mock.patch.dict(os.environ, {"COPIA_CORREO_DATOS": str(self.tmp / "datos")})
        datos.start()
        self.addCleanup(datos.stop)
        self.buzon_guardado = {"id": "a1", "correo": "a@b.c", "tipo": "otro", "servidor": "s",
                               "usuario": "a@b.c", "limpieza": 12, "limpieza_confirmada": True, "limpieza_previsto": 1}
        for nombre, valor in (("buscar", lambda i: self.buzon_guardado),
                              ("carpeta_de", lambda b: self.tmp / "a@b.c"),
                              ("actualizar", lambda i, **c: self.buzon_guardado.update(c))):
            parche = base.mock.patch.object(bz, nombre, valor)
            parche.start()
            self.addCleanup(parche.stop)
        parche = base.mock.patch.object(app_api, "abrir_sesion", lambda *a: self.buzon(self.origen))
        parche.start()
        self.addCleanup(parche.stop)

    def quedan(self, carpeta="INBOX"):
        return [n for n, m in enumerate(self.origen.carpetas[carpeta], 1) if m]

    def test_quita_lo_antiguo_y_respeta_destacados_y_borradores(self):
        self.assertEqual("", app_api.limpiar("a1", "x"))
        self.assertEqual([2, 3], self.quedan())
        self.assertEqual([1], self.quedan("INBOX.Drafts"))
        suceso = historial.leer("a1")[0]
        self.assertEqual((True, 1, "bien"), (suceso["automatica"], suceso["borrados"], suceso["estado"]))
        self.assertIsNone(self.buzon_guardado["limpieza_previsto"])

    def test_proteccion_desactivada_por_buzon(self):
        self.buzon_guardado["proteger"] = False
        self.assertEqual("", app_api.limpiar("a1", "x"))
        self.assertEqual([3], self.quedan())

    def test_se_para_si_va_a_borrar_mucho_mas_de_lo_normal(self):
        self.buzon_guardado["limpieza_previsto"] = -600
        self.assertIn("no ha borrado nada", app_api.limpiar("a1", "x"))
        self.assertEqual([1, 2, 3], self.quedan())

    def test_configuracion_heredada(self):
        del self.buzon_guardado["limpieza_confirmada"]
        self.assertIn("confirma", app_api.limpiar("a1", "x"))
        self.assertEqual([1, 2, 3], self.quedan())

    def test_apagada_no_hace_nada(self):
        self.buzon_guardado["limpieza"] = 0
        self.assertEqual("", app_api.limpiar("a1", "x"))
        self.assertEqual([1, 2, 3], self.quedan())


for nombre in [n for n in dir(base.Pruebas) if n.startswith("test_")]:
    setattr(Limpieza, nombre, None)  # las de la base ya se pasan en su archivo
del nombre

if __name__ == "__main__":
    unittest.main()
