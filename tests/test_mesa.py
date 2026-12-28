"""Casos de la mesa redonda: nada de correo perdido sin avisar."""
import unittest
from unittest import mock

import copia_correo as cc
import test_copia_correo as base

FECHA = base.FECHA


class Base(base.Pruebas):
    pass


for nombre in [n for n in vars(base.Pruebas) if n.startswith("test_")]:
    setattr(Base, nombre, None)


def gemelo(cuerpo):
    return f"Message-ID: <igual@prueba>\r\nSubject: igual\r\n\r\n{cuerpo}\r\n".encode()


class Mesa(Base):
    def setUp(self):
        super().setUp()
        self.origen = self.servidor({"INBOX": []})
        self.destino = self.tmp / "copia"

    def llena(self, *cuerpos):
        self.origen.carpetas["INBOX"] = [(c, "", FECHA) for c in cuerpos]

    def copia(self):
        sesion = self.buzon(self.origen)
        try:
            return cc.copiar_buzon(sesion, self.destino, aviso=lambda t: None)
        finally:
            sesion.cerrar()

    def restaura(self, servidor):
        sesion = self.buzon(servidor)
        try:
            return cc.restaurar_buzon(sesion, self.destino, aviso=lambda t: None)
        finally:
            sesion.cerrar()

    def test_un_correo_que_no_se_puede_leer_no_tapa_los_siguientes(self):
        self.llena(*[base.correo(n) for n in range(1, 8)])
        self.origen.veneno = 3
        fila = self.copia()["carpetas"][0]
        self.assertEqual((7, 6, 1), (fila["en_servidor"], fila["copiados"], fila["fallos"]))

    def test_archivo_bloqueado_no_para_la_copia(self):
        self.llena(base.correo(1), base.correo(2), base.correo(3))
        real = cc.escribir

        def antivirus(ruta, datos):
            if ruta.name == "7-2.eml":
                raise cc.ErrorDisco("bloqueado")
            real(ruta, datos)

        with mock.patch.object(cc, "escribir", antivirus):
            resumen = self.copia()
        self.assertEqual(2, resumen["carpetas"][0]["copiados"])
        self.assertFalse(resumen["completo"])

    def test_mismas_cabeceras_y_distinto_contenido_se_restauran(self):
        self.llena(gemelo("uno"), gemelo("otro texto"))
        self.copia()
        nuevo = self.servidor({"INBOX": []})
        self.assertEqual((2, 0, 0), self.restaura(nuevo))
        self.assertEqual((0, 2, 0), self.restaura(nuevo))

    def test_si_el_destino_ya_tiene_uno_solo_sube_el_otro(self):
        self.llena(gemelo("uno"), gemelo("otro texto"))
        self.copia()
        nuevo = self.servidor({"INBOX": [(gemelo("otro texto"), "", FECHA)]})
        self.assertEqual((1, 1, 0), self.restaura(nuevo))
        self.assertIn(gemelo("uno"), [m[0] for m in nuevo.carpetas["INBOX"]])

    def test_gmail_no_descarta_correos_por_tener_las_mismas_cabeceras(self):
        self.origen.carpetas = {"INBOX": [(gemelo("uno"), "", FECHA)],
                                "[Gmail]/Todos": [(gemelo("uno"), "", FECHA),
                                                  (gemelo("dos"), "", FECHA)]}
        self.origen.marcas = {"[Gmail]/Todos": "\\All"}
        self.origen.gmail = True
        filas = self.copia()["carpetas"]
        self.assertEqual(2, sum(f["copiados"] for f in filas))

    def test_nombres_y_marcas_no_pueden_colar_ordenes(self):
        with self.assertRaises(RuntimeError):
            cc.comillas("a\r\nX DELETE INBOX")
        self.assertIsNone(cc.MARCA.fullmatch("a)\r\nX"))

    def test_indice_manipulado_no_sale_de_la_carpeta(self):
        carpeta = self.tmp / "c"
        carpeta.mkdir()
        (carpeta / "indice.jsonl").write_text('{"clave": "../../x"}\n[1]\n', encoding="utf-8")
        self.assertEqual({}, cc.leer_indice(carpeta))

    def test_sin_mas_conexiones_se_restaura_por_la_principal(self):
        self.llena(base.correo(1), base.correo(2))
        self.copia()
        nuevo = self.servidor({"INBOX": []})
        with mock.patch.object(cc.Buzon, "clon", side_effect=cc.imaplib.IMAP4.error("too many")) as clon:
            self.assertEqual((2, 0, 0), self.restaura(nuevo))
        self.assertLessEqual(clon.call_count, cc.CONEXIONES)


if __name__ == "__main__":
    unittest.main()
