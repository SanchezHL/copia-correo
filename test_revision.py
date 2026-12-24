"""Errores de la segunda revisión (2026-12-22)."""
import json
import unittest
from unittest import mock

import copia_correo as cc
import test_copia_correo as base
from test_copia_correo import FECHA, correo

CALLADO = lambda texto: None


class Base(base.Pruebas):
    def copiar_con(self, **mas):
        return cc.copiar_buzon(self.buzon(self.origen), self.tmp / "a@b.c", aviso=CALLADO, **mas)

    def restaurar_en(self, destino, **mas):
        return cc.restaurar_buzon(self.buzon(destino), self.tmp / "a@b.c", aviso=CALLADO, **mas)


for _nombre in [n for n in dir(base.Pruebas) if n.startswith("test_")]:
    setattr(Base, _nombre, None)


class Revision(Base):
    def test_truncado_leve(self):
        real = cc.Buzon.lote
        def truncar(buzon, uids):
            return {k: v[:-1] for k, v in real(buzon, uids).items()}
        with mock.patch.object(cc.Buzon, "lote", truncar):
            self.assertFalse(self.copiar_con()["completo"])
        self.assertFalse(list(self.tmp.rglob("*.eml")))

    def test_excluir_no_retira_historico(self):
        self.copiar_con()
        b = self.buzon(self.origen)
        b.excluir = ["INBOX"]
        r = cc.copiar_buzon(b, self.tmp / "a@b.c", aviso=lambda t: None)
        self.assertNotIn("INBOX", [f["carpeta"] for f in r["carpetas"]])
        self.assertEqual(cc.verificar(self.tmp, True)[0], 3)

    def test_descarga_por_lotes_y_en_paralelo(self):
        self.origen.carpetas = {"INBOX": [(correo(n), "", FECHA) for n in range(500)]}
        self.assertTrue(self.copiar_con()["completo"])
        self.assertEqual(500, cc.verificar(self.tmp)[0])
        nuevo = self.servidor({"INBOX": []})
        self.assertEqual((500, 0, 0), self.restaurar_en(nuevo))
        self.assertEqual(500, len(nuevo.carpetas["INBOX"]))

    def test_carpeta_que_falla_no_desaparece_de_la_ultima_copia(self):
        self.copiar_con()
        real = cc.Buzon.examinar

        def falla_entrada(buzon, carpeta):
            if carpeta == "INBOX":
                raise RuntimeError("ocupado")
            return real(buzon, carpeta)

        with mock.patch.object(cc.Buzon, "examinar", falla_entrada):
            self.copiar_con()
        self.assertEqual((3, 0, 0), self.restaurar_en(self.servidor({"INBOX": []}), solo_ultima=True))

    def test_marcas_cambiadas_despues_de_copiar(self):
        self.copiar_con()
        cuerpo, _, fecha = self.origen.carpetas["INBOX"][1]
        self.origen.carpetas["INBOX"][1] = (cuerpo, "\\Seen \\Answered", fecha)
        self.copiar_con()
        nuevo = self.servidor({"INBOX": []})
        self.restaurar_en(nuevo)
        self.assertIn("\\Seen \\Answered", [m[1] for m in nuevo.carpetas["INBOX"]])

    def test_indice_borrado_se_detecta(self):
        self.copiar_con()
        next(self.tmp.rglob("indice.jsonl")).unlink()
        self.assertTrue(cc.verificar(self.tmp)[2])

    def test_archivo_perdido_que_ya_no_esta_en_el_servidor(self):
        self.copiar_con()
        next(self.tmp.rglob("7-2.eml")).write_bytes(b"roto")
        del self.origen.carpetas["INBOX"][1]
        primero = self.copiar_con()
        self.assertEqual(1, primero["perdidos"])
        self.assertEqual([], cc.verificar(self.tmp)[2])

    def test_la_comprobacion_completa_ve_cambios_con_la_misma_fecha(self):
        import os
        self.copiar_con()
        ruta = next(self.tmp.rglob("7-1.eml"))
        antes = ruta.stat()
        ruta.write_bytes(b"x" * antes.st_size)
        os.utime(ruta, ns=(antes.st_atime_ns, antes.st_mtime_ns))
        self.assertEqual(1, len(cc.verificar(self.tmp, completa=True)[2]))

    def test_huella_sin_identificador_no_depende_de_la_zona_horaria(self):
        a = cc.huella_mensaje(b"Subject: x\r\n\r\n", 10, "05-Jan-2024 10:00:00 +0100")
        b = cc.huella_mensaje(b"Subject: x\r\n\r\n", 10, "05-Jan-2024 09:00:00 +0000")
        self.assertEqual(a, b)

    def test_gmail_sin_todos_no_es_completa(self):
        self.origen.carpetas = {"INBOX": [], "[Gmail]/Enviados": []}
        self.origen.gmail = True
        self.origen.separador = "/"
        self.assertFalse(self.copiar_con()["completo"])

    def test_archivo_de_gmail_va_a_archivo(self):
        destino = cc.carpeta_destino(
            {"nombre_imap": "[Gmail]/Todos", "delimitador": "/", "uso": "\\all"},
            {"INBOX": ".", "INBOX.Archive": "."}, {"INBOX.Archive": "\\archive"}, ".")
        self.assertEqual("INBOX.Archive", destino)

    def test_contrasena_con_letras_no_inglesas_y_usuario_con_espacios(self):
        class Falso:
            def authenticate(self, mecanismo, respuesta):
                self.visto = mecanismo, respuesta(b"")

            def login(self, usuario, clave):
                self.visto = usuario, clave

        falso = Falso()
        cc.entrar(falso, "a@b.c", "contraseña")
        self.assertEqual(("PLAIN", "\0a@b.c\0contraseña".encode()), falso.visto)
        cc.entrar(falso, "nombre apellido", "x")
        self.assertEqual(('"nombre apellido"', "x"), falso.visto)


del Base
if __name__ == "__main__":
    unittest.main()
