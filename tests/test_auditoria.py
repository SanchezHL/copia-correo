"""Lo que encontró la auditoría de pérdida de correo y adjuntos (1.10.0)."""
import imaplib
import json
import unittest
from unittest import mock

import buscar
import buzones as bz
import copia_correo as cc
import extras
import test_copia_correo as base
from test_extras import Con


def mensaje(n, texto="cuerpo"):
    return (f"Message-ID: <{n}@p>\r\nDate: Fri, 5 Jan 2024 10:00:00 +0100\r\nSubject: m{n}\r\n\r\n"
            f"{texto}\r\n").encode()


class Auditoria(Con):
    def sesion(self, servidor=None):
        servidor = servidor or self.servidor
        b = cc.Buzon("127.0.0.1", servidor.server_address[1], "a@b.c", "x",
                     conexion=lambda h, p: imaplib.IMAP4(h, p, timeout=10))
        self.addCleanup(b.cerrar)
        return b

    def copia(self):
        return cc.copiar_buzon(self.sesion(), self.tmp / "suelta", aviso=lambda t: None)

    def solo(self, *cuerpos):
        self.servidor.carpetas["INBOX"] = [(c, "", base.FECHA) for c in cuerpos]

    def test_la_segunda_copia_no_pierde_el_unico_ejemplar_bueno(self):
        self.solo(mensaje(1), mensaje(2))
        self.copia()
        espejo = self.tmp / "espejo"
        extras.espejo(self.tmp / "suelta", espejo)
        self.servidor.carpetas["INBOX"][0] = None  # borrado del servidor
        next((self.tmp / "suelta").rglob("7-1.eml")).unlink()  # el antivirus se lo lleva
        self.copia()
        extras.espejo(self.tmp / "suelta", espejo)
        self.assertEqual(2, buscar.buscar(espejo)["total"])

    def test_el_mismo_numero_con_otro_correo_no_se_da_por_copiado(self):
        self.solo(mensaje(1))
        self.copia()
        self.solo(mensaje(500, "otro correo, bastante más largo " * 20))
        self.copia()
        self.assertEqual(2, len(list((self.tmp / "suelta").rglob("*.eml"))))

    def test_un_adjunto_cortado_no_se_da_por_bueno_y_se_repite(self):
        entero = (b'Content-Type: multipart/mixed; boundary="xx"\r\n\r\n--xx\r\n\r\n'
                  + b"A" * 9000 + b"\r\n--xx--\r\n")
        self.solo(entero)
        real = cc.Buzon.lote
        with mock.patch.object(cc.Buzon, "lote", lambda s, u: {k: v[:-800] for k, v in real(s, u).items()}):
            self.assertFalse(self.copia()["completo"])
        self.assertTrue(self.copia()["completo"])
        self.assertEqual(entero, next((self.tmp / "suelta").rglob("*.eml")).read_bytes())

    def test_recuperar_no_omite_otro_correo_con_las_mismas_cabeceras(self):
        self.solo(mensaje(9, "x" * 5000 + "con adjunto"))
        self.copia()
        destino = base.Servidor({"INBOX": [(mensaje(9, "x" * 5000 + "sin"), "", base.FECHA)]})
        self.addCleanup(destino.server_close)
        self.addCleanup(destino.shutdown)
        r = cc.restaurar_buzon(self.sesion(destino), self.tmp / "suelta", aviso=lambda t: None)
        self.assertEqual((1, 0, 0), r)

    def test_vencidos_no_borra_si_la_cuenta_ha_cambiado(self):
        self.copiar()
        self.api.conservar(self.id, 3, True)
        self.servidor.carpetas["INBOX"][0] = None
        self.copiar()
        idos = next(self.carpeta.glob("*/idos.json"))
        idos.write_text(json.dumps({next(iter(json.loads(idos.read_text()))): "2020-01-01"}))
        antes = len(list(self.carpeta.rglob("*.eml")))
        self.assertIn("error", self.api.quitar_vencidos(self.id, False, 0))
        self.assertEqual(antes, len(list(self.carpeta.rglob("*.eml"))))

    def test_otro_usuario_apaga_lo_que_borra_solo(self):
        self.copiar()
        bz.actualizar(self.id, limpieza=12, conservar=6)
        r = self.api.cambiar_servidor(self.id, self.buzon()["servidor"], "x", "", "otro@empresa.com")
        self.assertIn("aviso", r)
        self.assertEqual((0, 0), (self.buzon()["limpieza"], self.buzon()["conservar"]))

    def test_unas_preferencias_que_no_se_leen_no_se_pisan(self):
        bz.preferir(segunda="D:\\x")
        with mock.patch("pathlib.Path.read_bytes", side_effect=PermissionError("en uso")):
            with self.assertRaises(OSError):
                bz.preferir(tema="oscuro")
        self.assertEqual("D:\\x", bz.preferencias()["segunda"])


    def test_si_otra_conexion_ve_otra_numeracion_no_se_guarda_con_los_numeros_viejos(self):
        class Otra:
            validez = 99

            def lote(self, grupo):
                raise AssertionError("no debe pedir nada")

        class Equipo(cc.Equipo):
            def sesion(self, carpeta):
                return Otra()

        buzon = self.sesion()
        buzon.examinar("INBOX")
        equipo = Equipo(buzon)
        with self.assertRaises(RuntimeError):
            list(cc.descargar(equipo, "INBOX", [1], {}))

    def test_restaurar_mismas_cabeceras_y_mismo_tamano_distinto_cuerpo(self):
        self.solo(mensaje(9, "AAAA"), mensaje(9, "BBBB"))
        self.copia()
        destino = base.Servidor({"INBOX": [(mensaje(9, "AAAA"), "", base.FECHA)]})
        self.addCleanup(destino.server_close)
        self.addCleanup(destino.shutdown)
        r = cc.restaurar_buzon(self.sesion(destino), self.tmp / "suelta", aviso=lambda t: None)
        self.assertEqual((1, 1, 0), r)

    def test_truncado_170_a_168_terminado_en_salto_no_pasa_por_completo(self):
        cab = b"Message-ID: <t@p>\r\nSubject: Test\r\n\r\n"
        entero = cab + b"x" * (170 - len(cab) - 4) + b"\r\n\r\n"
        self.assertEqual(170, len(entero))
        self.solo(entero)
        real = cc.Buzon.lote
        with mock.patch.object(cc.Buzon, "lote", lambda s, u: {k: v[:168] for k, v in real(s, u).items()}), \
                mock.patch.object(cc.Buzon, "mensaje", lambda s, u: entero[:168]):
            resumen = self.copia()
            self.assertFalse(resumen["completo"])
            self.assertGreater(resumen["carpetas"][0]["fallos"], 0)
        resumen_ok = self.copia()
        self.assertTrue(resumen_ok["completo"])
        self.assertEqual(entero, next((self.tmp / "suelta").rglob("*.eml")).read_bytes())


if __name__ == "__main__":
    unittest.main()


class Filtros(Con):
    def test_por_anio_y_con_adjuntos(self):
        con = (b'Date: Fri, 5 Jan 2024 10:00:00 +0100\r\nSubject: con\r\nContent-Type: multipart/mixed; boundary="x"\r\n\r\n'
               b"--x\r\n\r\nhola\r\n--x\r\nContent-Disposition: attachment; filename=a.pdf\r\n\r\nPDF\r\n--x--\r\n")
        self.servidor.carpetas["INBOX"] = [(con, "", "05-Jan-2024 10:00:00 +0100"),
                                           (mensaje(2), "", "05-Jan-2020 10:00:00 +0100")]
        self.copiar()
        self.assertEqual([2024, 2020], buscar.buscar(self.carpeta)["anios"])
        self.assertEqual(1, buscar.buscar(self.carpeta, anio=2020)["total"])
        self.assertEqual(["con"], [c["asunto"] for c in buscar.buscar(self.carpeta, adjuntos=True)["correos"]])


class Segunda_revision(Auditoria):
    def test_si_el_servidor_solo_tiene_eso_no_se_repite_para_siempre(self):
        entero = b'Content-Type: multipart/mixed; boundary="xx"\r\n\r\n--xx\r\n\r\n' + b"A" * 9000 + b"\r\n--xx--\r\n"
        self.solo(entero)
        real = cc.Buzon.lote
        with mock.patch.object(cc.Buzon, "lote", lambda s, u: {k: v[:-800] for k, v in real(s, u).items()}):
            self.assertFalse(self.copia()["completo"])
            self.assertTrue(self.copia()["completo"])

    def test_un_destino_que_recodifica_no_duplica(self):
        cabeza = b"Message-ID: <7@p>\r\nContent-Transfer-Encoding: quoted-printable\r\n\r\n"
        self.assertEqual(cc.contenido(cabeza + b"a=3Db\r\n"), cc.contenido(cabeza + b"a=\r\n=3Db\r\n"))
        faltan = cc.los_que_faltan([("x", "h", 100)], {("h", 101): 1, ("h", 102): 1}, lambda d, h, t: t == 102)
        self.assertEqual([], faltan)
