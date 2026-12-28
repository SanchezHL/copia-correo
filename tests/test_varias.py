"""Añadir, copiar y restaurar varias cuentas a la vez, contra el servidor de pruebas."""
import unittest

import app_api


class Lista(unittest.TestCase):
    def test_leer_lista(self):
        cuentas, malas = app_api.leer_lista(
            "Ana@Ejemplo.es  Clave;con,signos \n# nota\n\nluis@ejemplo.es;abc\nmal\neva@ejemplo.es")
        self.assertEqual({"ana@ejemplo.es": "Clave;con,signos", "luis@ejemplo.es": "abc",
                          "eva@ejemplo.es": ""}, cuentas)
        self.assertEqual([5], malas)


if __name__ == "__main__":
    unittest.main()
