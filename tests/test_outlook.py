"""«Preparar para Outlook»: los .msg y las carpetas de .eml que salen de una copia."""
import ctypes as C
import email.message
import json
import struct
import tempfile
import unittest
from email.policy import SMTP
from pathlib import Path
from unittest import mock

import para_outlook as po


def leer_msg(ruta):
    """{ruta de cada flujo: bytes}, abriendo el archivo como lo haría Windows."""
    class Entrada(C.Structure):  # STATSTG
        _fields_ = [("nombre", C.c_void_p), ("tipo", C.c_ulong), ("talla", C.c_ulonglong),
                    ("fechas", C.c_ulonglong * 3), ("modo", C.c_ulong), ("bloqueos", C.c_ulong),
                    ("clsid", C.c_byte * 16), ("bits", C.c_ulong), ("r", C.c_ulong)]
    ole = C.OleDLL("ole32")
    raiz = C.c_void_p()
    ole.StgOpenStorage(str(ruta), None, 0x10, None, 0, C.byref(raiz))
    flujos = {}

    def recorrer(almacen, prefijo):
        lista = C.c_void_p()
        po._metodo(almacen, 11, C.c_ulong, C.c_void_p, C.c_ulong, C.c_void_p)(almacen, 0, None, 0, C.byref(lista))
        dato, n = Entrada(), C.c_ulong()
        while po._metodo(lista, 3, C.c_ulong, C.c_void_p, C.c_void_p)(lista, 1, C.byref(dato), C.byref(n)) == 0:
            nombre = C.wstring_at(dato.nombre)
            C.windll.ole32.CoTaskMemFree(C.c_void_p(dato.nombre))
            hijo = C.c_void_p()
            if dato.tipo == 1:
                po._metodo(almacen, 6, C.c_wchar_p, C.c_void_p, C.c_ulong, C.c_void_p, C.c_ulong, C.c_void_p)(
                    almacen, nombre, None, 0x10, None, 0, C.byref(hijo))
                recorrer(hijo, prefijo + nombre + "/")
            else:
                po._metodo(almacen, 4, C.c_wchar_p, C.c_void_p, C.c_ulong, C.c_ulong, C.c_void_p)(
                    almacen, nombre, None, 0x10, 0, C.byref(hijo))
                buf, leido = C.create_string_buffer(dato.talla or 1), C.c_ulong()
                po._metodo(hijo, 3, C.c_void_p, C.c_ulong, C.c_void_p)(hijo, buf, dato.talla, C.byref(leido))
                flujos[prefijo + nombre] = buf.raw[:leido.value]
            po._metodo(hijo, 2)(hijo)
        po._metodo(lista, 2)(lista)

    recorrer(raiz, "")
    po._metodo(raiz, 2)(raiz)
    return flujos


def fijas(flujo, cabecera):
    return {tag: valor for tag, _, valor in struct.iter_unpack("<IIQ", flujo[cabecera:])}


def texto(flujos, nombre):
    return flujos[f"__substg1.0_{nombre}"].decode("utf-16-le")


def correo(**cambios):
    m = email.message.EmailMessage(policy=SMTP)
    m["From"] = "María Pérez <maria@ejemplo.test>"
    m["To"] = "ana@ejemplo.test, Iñaki <inaki@ejemplo.test>"
    m["Cc"] = "otro@ejemplo.test"
    m["Subject"] = cambios.get("asunto", "Señalización de año nuevo")
    m["Date"] = "Tue, 14 Feb 2012 09:30:00 +0100"
    m["Message-ID"] = "<uno@ejemplo.test>"
    m.set_content("Cañón y pingüino\n")
    return m


class Msg(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.tmp = Path(carpeta.name)

    def msg(self, crudo, marcas="\\Seen"):
        po.escribir_msg(crudo, self.tmp / "uno.msg", marcas, 0)
        return leer_msg(self.tmp / "uno.msg")

    def test_asunto_remitente_destinatarios_texto_y_fecha(self):
        f = self.msg(bytes(correo()))
        self.assertEqual("Señalización de año nuevo", texto(f, "0037001F"))
        self.assertEqual("maria@ejemplo.test", texto(f, "0C1F001F"))
        self.assertEqual("María Pérez", texto(f, "0C1A001F"))
        self.assertIn("Cañón y pingüino", texto(f, "1000001F"))
        props = f["__properties_version1.0"]
        self.assertEqual((3, 0, 3, 0), struct.unpack("<IIII", props[8:24]))
        fecha = fijas(props, 32)[0x00390040]
        self.assertEqual("2012-02-14 08:30:00",
                         str(po.dt.datetime(1601, 1, 1) + po.dt.timedelta(microseconds=fecha // 10)))
        self.assertEqual(1, fijas(props, 32)[0x0E070003] & 1)  # leído
        self.assertIn("__recip_version1.0_#00000002/__substg1.0_3003001F", f)
        self.assertIn("__nameid_version1.0/__substg1.0_00020102", f)

    def test_sin_leer_se_queda_sin_leer(self):
        f = self.msg(bytes(correo()), marcas="")
        self.assertEqual(0, fijas(f["__properties_version1.0"], 32)[0x0E070003] & 1)

    def test_adjuntos_imagen_incrustada_y_correo_dentro_de_otro(self):
        m = correo()
        m.add_alternative('<p><img src="cid:logo@x"></p>', subtype="html")
        m.get_payload()[1].add_related(b"\x89PNG-logo", "image", "png", cid="<logo@x>")
        m.add_attachment(b"%PDF" + bytes(range(256)) * 4000, maintype="application", subtype="pdf",
                         filename="Presupuesto año.pdf")
        m.add_attachment(correo(asunto="De dentro"))
        f = self.msg(bytes(m))
        nombres = sorted(v.decode("utf-16-le") for k, v in f.items() if k.endswith("_3707001F"))
        self.assertEqual(["De dentro.eml", "Presupuesto año.pdf", "imagen.png"], nombres)
        self.assertIn(b"%PDF" + bytes(range(256)) * 4000, [v for k, v in f.items() if k.endswith("_37010102")])
        self.assertEqual("logo@x", next(v for k, v in f.items() if k.endswith("_3712001F")).decode("utf-16-le"))
        self.assertIn(b"cid:logo@x", f["__substg1.0_10130102"])

    def test_un_correo_estropeado_no_se_pierde(self):
        crudo = b"From: \xff\xfe<<<\r\nDate: ayer\r\nContent-Type: text/plain; charset=no-existe\r\n\r\nhola\r\n"
        f = self.msg(crudo)
        self.assertIn("hola", texto(f, "1000001F"))


class Preparar(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.tmp = Path(carpeta.name)
        self.origen, self.destino = self.tmp / "copia", self.tmp / "destino"
        self.destino.mkdir()
        for carpeta_, nombre in (("c1", "INBOX"), ("c2", "INBOX.Obras/2012")):
            d = self.origen / carpeta_
            d.mkdir(parents=True)
            crudo = bytes(correo(asunto='Oferta: "A/B" <' + "muy " * 40 + ">"))
            (d / "1-1.eml").write_bytes(crudo)
            (d / "1-2.eml").write_bytes(crudo)
            po.cc.escribir_json(d / "carpeta.json", {"nombre_imap": nombre})
            fichas = [{"clave": k, "bytes": len(crudo), "fecha": "01-Jan-2020 10:00:00 +0100",
                       "flags": "\\Seen"} for k in ("1-1", "1-2")]
            (d / "indice.jsonl").write_text("".join(json.dumps(f) + "\n" for f in fichas), encoding="utf-8")
            po.cc.escribir_json(d / "presentes.json", ["1-1", "1-2"])

    def test_para_la_nueva_outlook_salen_los_eml_intactos_por_carpetas(self):
        r = po.preparar(self.origen, self.destino, "eml")
        self.assertEqual((4, 2, 0), (r["correos"], r["carpetas"], r["fallos"]))
        final = Path(r["destino"])
        self.assertEqual(["Entrada", "Obras - 2012"], sorted(p.name for p in final.iterdir() if p.is_dir()))
        archivos = sorted((final / "Entrada").iterdir())
        self.assertEqual(2, len(archivos))
        self.assertTrue(all(a.name.startswith("2012-02-14 Oferta") and len(a.name) < 90 for a in archivos))
        self.assertEqual((self.origen / "c1" / "1-1.eml").read_bytes(), archivos[0].read_bytes())
        self.assertIn("Outlook", (final / "Cómo pasarlo a Outlook.txt").read_text(encoding="utf-8-sig"))

    def test_para_la_clasica_salen_msg_de_la_carpeta_elegida_y_no_se_pisa_nada(self):
        una = po.preparar(self.origen, self.destino, "msg", "c2")
        otra = po.preparar(self.origen, self.destino, "msg", "c2")
        self.assertNotEqual(una["destino"], otra["destino"])
        self.assertEqual((2, 1), (una["correos"], una["carpetas"]))
        self.assertEqual(2, len(list(Path(una["destino"]).glob("Obras - 2012/*.msg"))))
        self.assertFalse(list(self.destino.glob("*.a-medias")))

    def test_una_ruta_de_destino_muy_larga_no_lo_impide(self):
        hondo = self.destino / ("x" * (170 - len(str(self.destino))))
        hondo.mkdir()
        for tipo in ("msg", "eml"):
            r = po.preparar(self.origen, hondo, tipo)
            self.assertEqual(4, r["correos"], tipo)
            self.assertTrue(all(len(str(p)) <= po.LARGO_MAXIMO for p in Path(r["destino"]).rglob("*")))

    def test_si_la_ruta_no_cabe_lo_dice_y_no_crea_nada(self):
        hondo = self.destino / ("x" * (225 - len(str(self.destino))))
        hondo.mkdir()
        with self.assertRaises(po.RutaLarga):
            po.preparar(self.origen, hondo, "msg")
        self.assertEqual([], list(hondo.iterdir()))

    def test_si_no_se_puede_escribir_no_quedan_restos(self):
        with mock.patch.object(po, "escribir_msg", side_effect=OSError("disco lleno")):
            with self.assertRaises(OSError):
                po.preparar(self.origen, self.destino, "msg")
        self.assertEqual([], list(self.destino.iterdir()))

    def test_si_el_antivirus_retiene_la_carpeta_se_reintenta_y_no_se_pierde(self):
        normal, veces = Path.rename, []

        def ocupada(ruta, otra):
            veces.append(1)
            if len(veces) < 3:
                raise PermissionError("ocupada")
            return normal(ruta, otra)

        with mock.patch.object(po.time, "sleep"):
            with mock.patch.object(Path, "rename", ocupada):
                self.assertFalse(po.preparar(self.origen, self.destino, "eml")["destino"].endswith(".a-medias"))
            with mock.patch.object(Path, "rename", side_effect=PermissionError("siempre")):
                r = po.preparar(self.origen, self.destino, "eml")
        self.assertEqual(4, len(list(Path(r["destino"]).glob("*/*.eml"))))

    def test_una_fecha_absurda_no_detiene_el_resto(self):
        ruta = self.origen / "c1" / "1-1.eml"
        ruta.write_bytes(ruta.read_bytes().replace(b"14 Feb 2012", b"14 Feb 9999"))
        for tipo in ("msg", "eml"):
            r = po.preparar(self.origen, self.destino, tipo)
            self.assertEqual((4, 0), (r["correos"], r["fallos"]), tipo)

    def test_avisa_de_los_que_la_nueva_outlook_no_admite(self):
        with (self.origen / "c1" / "1-1.eml").open("ab") as f:
            f.write(b"x" * po.TOPE_NUEVA)
        self.assertEqual(1, po.preparar(self.origen, self.destino, "eml")["grandes"])


if __name__ == "__main__":
    unittest.main()
