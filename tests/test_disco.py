"""Una carpeta de red que no está no puede dejar el programa en blanco."""
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import almacen
import app_api
import buzones as bz
import copia_correo as cc
import disco
import viewer


class Disco(unittest.TestCase):
    def setUp(self):
        disco._SONDAS.clear()
        self.suelta = threading.Event()
        self.addCleanup(self.suelta.set)

    def colgado(self, raiz):
        self.suelta.wait(10)
        raise OSError("no está")

    def test_no_espera_mas_de_lo_justo_ni_vuelve_a_esperar(self):
        with mock.patch.object(disco, "_preguntar", self.colgado):
            antes = time.monotonic()
            self.assertFalse(disco.responde(r"\\nas\copias\ana", 0.3))
            self.assertLess(time.monotonic() - antes, 1)
            antes = time.monotonic()
            self.assertFalse(disco.responde(r"\\nas\copias\luis", 0.3))  # la misma carpeta compartida
            self.assertLess(time.monotonic() - antes, 0.1)

    def test_cuando_vuelve_se_nota(self):
        with mock.patch.object(disco, "_preguntar", self.colgado):
            disco.responde(r"\\nas\copias", 0.1)
        self.suelta.set()
        time.sleep(0.2)
        with mock.patch.object(disco, "_preguntar", lambda raiz: None), mock.patch.object(disco, "VIGENCIA", 0):
            disco.responde(r"\\nas\copias", 0.5)
            time.sleep(0.1)
        self.assertTrue(disco.responde(r"\\nas\copias", 0.5))

    def test_un_disco_que_esta_responde_y_una_letra_que_no_existe_no(self):
        self.assertTrue(disco.responde(os.path.join(os.getcwd(), "todavia-no-existe")))
        with mock.patch.object(disco, "_preguntar", side_effect=FileNotFoundError):
            self.assertFalse(disco.responde(r"Q:\copias"))


class AlAbrir(unittest.TestCase):
    """Las pantallas principales, con las copias en un NAS apagado."""

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.tmp = Path(carpeta.name)
        datos = mock.patch.dict("os.environ", {"COPIA_CORREO_DATOS": str(self.tmp)})
        datos.start()
        self.addCleanup(datos.stop)
        disco._SONDAS.clear()
        suelta = threading.Event()
        self.addCleanup(suelta.set)

        def colgado(raiz):
            suelta.wait(10)
            raise OSError("no está")

        for parche in (mock.patch.object(disco, "_preguntar", colgado), mock.patch.object(disco, "ESPERA", 0.2)):
            parche.start()
            self.addCleanup(parche.stop)

    def test_el_programa_principal_responde_y_lo_dice(self):
        buzones = [{"id": i, "correo": f"{i}@ejemplo.test", "usuario": f"{i}@ejemplo.test", "servidor": "imap.ejemplo.test",
                    "puerto": 993, "destino": r"\\nas-que-no-esta\copias", "repetir": "no",
                    "ultima_correcta": "2026-01-01T10:00:00"} for i in ("uno", "dos", "tres")]
        cc.escribir_json(self.tmp / "buzones.json", buzones)
        bz.preferir(destino=r"\\nas-que-no-esta\copias")
        with mock.patch.object(almacen, "leer", return_value=""):
            antes = time.monotonic()
            datos = app_api.Api().inicio()
        self.assertLess(time.monotonic() - antes, 3)
        self.assertEqual([True] * 3, [b["sin_carpeta"] for b in datos["buzones"]])
        self.assertIsNone(datos["libre"])

    def test_el_viewer_responde_y_no_borra_su_indice(self):
        api = viewer.Viewer(self.tmp)
        api._guardar([r"\\nas-que-no-esta\copias"])
        with mock.patch.object(viewer.catalogo, "solo_las_de") as olvidar:
            antes = time.monotonic()
            datos = api.inicio()
        self.assertLess(time.monotonic() - antes, 3)
        self.assertEqual([r"\\nas-que-no-esta\copias"], datos["sin_red"])
        olvidar.assert_not_called()


if __name__ == "__main__":
    unittest.main()
