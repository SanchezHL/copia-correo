"""Lo que salió de la mesa redonda: fallos serios, buscar en la copia y copiar todos."""
import json
import mailbox
import shutil
import tempfile
import email
import email.policy
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

import buscar
import buzones as bz
import copia_correo as cc
import test_app
from test_copia_correo import FECHA, correo

HTML = (b"Message-ID: <h@x>\r\nFrom: =?utf-8?q?Jos=C3=A9?= <jose@ejemplo.es>\r\n"
        b"Subject: Presupuesto rotulaci=?utf-8?q?=C3=B3?=n\r\nContent-Type: text/html\r\n\r\n"
        b"<html><head><title>no</title></head><body><script>alert(1)</script><p>Hola &amp; adios</p>"
        b"<img src=http://rastreo/x.png></body></html>\r\n")


class Servidores(unittest.TestCase):
    def test_la_clave_de_un_dominio_ajeno_no_va_a_thebits(self):
        ips = {bz.SERVIDOR_THEBITS: "1.1.1.1", "mail.ajeno.es": "2.2.2.2"}
        lista = bz.candidatos("a@ajeno.es", "otro", ip=lambda s: ips.get(s, ""))
        self.assertNotIn(bz.SERVIDOR_THEBITS, lista)
        self.assertEqual("ajeno-es.correoseguro.dinaserver.com", lista[0])

    def test_un_dominio_alojado_con_nosotros_va_primero_a_thebits(self):
        ips = {bz.SERVIDOR_THEBITS: "1.1.1.1", "mail.nuestro.es": "1.1.1.1"}
        lista = bz.candidatos("a@nuestro.es", "otro", ip=lambda s: ips.get(s, ""))
        self.assertEqual(bz.SERVIDOR_THEBITS, lista[0])

    def test_sin_dns_no_se_prueba_thebits(self):
        self.assertNotIn(bz.SERVIDOR_THEBITS, bz.candidatos("a@b.es", "otro", ip=lambda s: ""))


class Copia(test_app.Aplicacion):
    def carpeta(self, ident):
        return bz.carpeta_de(bz.buscar(ident))

    def entrada(self, ident):
        return next(self.carpeta(ident).glob("INBOX*"))

    def copiado(self, *mensajes):
        if mensajes:
            self.servidor.carpetas["INBOX"] = [(m, "", FECHA) for m in mensajes]
        ident = self.alta()
        self.copiar(ident)
        return ident

    def copiar(self, ident):
        self.assertEqual({}, self.api.copiar(ident))
        return self.esperar()

    def restaurar(self, ident, **mas):
        r = self.api.restaurar({"carpeta": str(self.carpeta(ident)), "correo": "ana@empresa.com",
                                "clave": "x", **mas})
        self.assertEqual({}, r, r)
        return self.esperar()

    def test_un_correo_vacio_o_cortado_no_sale_verificado(self):
        original = self.servidor.RequestHandlerClass

        class Corta(original):
            def setup(self):
                super().setup()
                escribir = self.wfile.write
                self.wfile.write = lambda d: escribir(
                    b"* 1 FETCH (UID 1 BODY[] {0}\r\n)\r\n"
                    if d.startswith(b"* 1 FETCH (UID 1 BODY[] {") and b"cuerpo 1" in d else d)

        self.servidor.RequestHandlerClass = Corta
        ident = self.alta()
        resultado = self.copiar(ident)
        self.assertNotEqual("bien", resultado["estado"])
        self.assertEqual(1, resultado["faltan"])

    def test_mismas_cabeceras_y_distinto_contenido_se_restaura(self):
        base = b"Message-ID: <r@x>\r\nSubject: igual\r\n\r\n"
        ident = self.copiado(base + b"version B, mucho mas larga " * 20)
        self.servidor.carpetas["INBOX"] = [(base + b"version A", "", FECHA)]
        self.assertEqual(1, self.restaurar(ident)["subidos"])

    def test_nada_vuelve_marcado_como_borrado(self):
        self.servidor.carpetas["INBOX"] = [(correo(1), "\\Seen \\Deleted", FECHA)]
        ident = self.alta()
        self.copiar(ident)
        self.servidor.carpetas["INBOX"] = []
        self.restaurar(ident)
        self.assertEqual("\\Seen", self.servidor.carpetas["INBOX"][0][1])

    def test_copia_parada_a_medias_anota_lo_que_bajo(self):
        ident = self.copiado(correo(1))
        self.servidor.carpetas["INBOX"] += [(correo(n), "", FECHA) for n in range(2, 60)]
        llamadas = []
        destino = self.carpeta(ident)
        sesion = cc.Buzon("x", 993, "a", "b", conexion=self.conectar)
        self.addCleanup(sesion.cerrar)
        with self.assertRaises(cc.Cancelado):
            cc.copiar_buzon(sesion, destino, aviso=lambda t: None,
                            parar=lambda: len(llamadas) > 20 or llamadas.append(1))
        entrada = self.entrada(ident)
        presentes = json.loads((entrada / "presentes.json").read_text(encoding="utf-8"))
        self.assertGreater(len(presentes), 1)
        self.assertEqual(len(presentes), len(cc.leer_indice(entrada)))

    def test_buscar_por_palabras_sin_acentos_y_solo_borrados(self):
        ident = self.copiado(HTML, correo(2))
        carpeta = str(self.carpeta(ident))
        r = self.api.buscar({"carpeta": carpeta, "texto": "jose rotulacion"})
        self.assertEqual((1, "Presupuesto rotulación"), (r["total"], r["correos"][0]["asunto"]))
        self.assertEqual(0, self.api.buscar({"carpeta": carpeta, "borrados": True})["total"])
        del self.servidor.carpetas["INBOX"][0]
        self.copiar(ident)
        self.assertEqual(1, self.api.buscar({"carpeta": carpeta, "borrados": True})["total"])

    def test_buscar_dentro_del_texto_y_pedir_mas(self):
        ident = self.copiado(HTML, correo(2), correo(3))
        carpeta = str(self.carpeta(ident))
        self.assertEqual(0, self.api.buscar({"carpeta": carpeta, "texto": "adios"})["total"])
        self.assertEqual(1, self.api.buscar({"carpeta": carpeta, "texto": "adios", "dentro": True})["total"])
        r = self.api.buscar({"carpeta": carpeta, "limite": 2})
        self.assertEqual((3, 2), (r["total"], len(r["correos"])))

    def test_exportar_a_mbox_sin_pisar_ni_partir_correos(self):
        ident = self.copiado(b"Subject: uno\r\n\r\nHola\r\nFrom aqui\r\n>From alli\r\n", correo(2))
        datos = {"carpeta": str(self.carpeta(ident))}
        destino = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, destino)
        for _ in range(2):
            r = self.api.exportar_mbox(datos, str(destino))
            self.assertEqual((2, 0), (r["correos"], r["fallos"]))
        self.assertEqual(["Entrada (2).mbox", "Entrada.mbox"],
                         sorted(p.name for p in destino.iterdir() if p.name.startswith("Entrada")))
        caja = mailbox.mbox(destino / "Entrada.mbox")
        self.addCleanup(caja.close)
        self.assertEqual(["uno", "m2"], sorted((m["Subject"] for m in caja), key=len, reverse=True))
        crudo = (destino / "Entrada.mbox").read_bytes()
        self.assertIn(b"\n>From aqui\n>>From alli\n", crudo)
        self.assertEqual([], self.api.estado_exportar())

    def test_una_ficha_a_medias_y_un_rebote_no_rompen_nada(self):
        self.assertEqual({"de": "", "para": "", "copia": "", "asunto": "", "_texto": ""},
                         {**buscar._con_texto({}), "_texto": buscar._con_texto({})["_texto"].strip()})
        rebote = (b"From: a@b.c\r\nSubject: rebote\r\nMIME-Version: 1.0\r\n"
                  b"Content-Type: multipart/report; boundary=x\r\n\r\n--x\r\nContent-Type: text/html\r\n\r\n"
                  b"<b>No llega</b>\r\n--x\r\nContent-Type: message/delivery-status\r\n\r\n"
                  b"Status: 5.1.1\r\n\r\n--x--\r\n")
        parte = list(email.message_from_bytes(rebote, policy=email.policy.default).iter_attachments())
        self.assertIn(b"5.1.1", buscar._contenido(parte[-1])[1])

    def test_lo_movido_no_cuenta_como_borrado(self):
        self.servidor.carpetas["INBOX.Clientes"] = []
        self.servidor.carpetas["INBOX.Trash"] = []
        ident = self.copiado(correo(1), correo(2), correo(3))
        datos = {"carpeta": str(self.carpeta(ident))}
        entrada = self.servidor.carpetas["INBOX"]
        # desde el webmail: el 1 se archiva en una carpeta y el 2 va a la papelera
        self.servidor.carpetas["INBOX.Clientes"].append(entrada[0])
        self.servidor.carpetas["INBOX.Trash"].append(entrada[1])
        entrada[0] = entrada[1] = None  # los UID de los demás no cambian
        self.copiar(ident)
        borrados = self.api.buscar({**datos, "borrados": True})["correos"]
        self.assertEqual(["m2"], [c["asunto"] for c in borrados])
        self.assertEqual(1, self.api.buscar({**datos, "texto": "m1"})["total"])
        self.servidor.carpetas["INBOX.Trash"].clear()  # y al vaciar la papelera sigue saliendo una vez
        self.copiar(ident)
        self.assertEqual(1, self.api.buscar({**datos, "borrados": True})["total"])

    def test_ver_un_correo_solo_da_texto(self):
        ident = self.copiado(HTML)
        carpeta = str(self.carpeta(ident))
        m = self.api.buscar({"carpeta": carpeta})["correos"][0]
        c = self.api.ver({"carpeta": carpeta, "dir": m["dir"], "clave": m["clave"]})
        self.assertEqual("Hola & adios", c["texto"])

    def test_formato_adjuntos_y_abrir_una_copia(self):
        png = b"\x89PNG\r\n\x1a\n" + bytes(20)
        m = EmailMessage()
        m["Subject"] = "con adjuntos"
        m.set_content("texto")
        m.add_alternative('<p>Con <b>formato</b> <img src="cid:logo"></p>', subtype="html")
        m.get_payload()[1].add_related(png, "image", "png", cid="<logo>")
        m.add_attachment(png, "image", "png", filename="../../foto.png")
        m.add_attachment(b"MZ", "application", "octet-stream", filename="virus.exe")
        m.add_attachment(b"<svg onload=x>", "image", "png", filename="mentira.png")
        ident = self.copiado(m.as_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        carpeta = str(self.carpeta(ident))
        r = self.api.abrir_copia(carpeta)
        self.assertEqual([carpeta], [c["carpeta"] for c in r["copias"]])
        self.assertEqual([carpeta], [c["carpeta"] for c in self.api.abrir_copia(str(Path(carpeta).parent))["copias"]])
        h = self.api.buscar({"carpeta": carpeta})["correos"][0]
        quien = {"carpeta": carpeta, "dir": h["dir"], "clave": h["clave"]}
        c = self.api.ver(quien)
        self.assertIn("<b>formato</b>", c["html"])
        self.assertTrue(c["imagenes"]["logo"].startswith("data:image/png;base64,"))
        self.assertEqual(["../../foto.png", "virus.exe", "mentira.png"], [a["nombre"] for a in c["adjuntos"]])
        self.assertEqual([True, False, False], [bool(a["imagen"]) for a in c["adjuntos"]])
        destino = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, destino)
        primero = Path(self.api.guardar_adjunto({**quien, "n": 0}, str(destino))["archivo"])
        self.assertEqual((destino, png), (primero.parent, primero.read_bytes()))
        with mock.patch("os.startfile") as abrir:
            self.assertIn("error", self.api.abrir_adjunto({**quien, "n": 1}))
            self.assertIn("error", self.api.abrir_adjunto({**quien, "n": 9}))
            abrir.assert_not_called()
            self.assertEqual({}, self.api.abrir_adjunto({**quien, "n": 0}))
            abierto = Path(abrir.call_args[0][0])
        self.addCleanup(shutil.rmtree, abierto.parent)
        self.assertEqual(png, abierto.read_bytes())
        self.assertIn("error", self.api.abrir_copia(str(destino)))

    def test_no_se_lee_nada_que_no_este_en_la_copia(self):
        ident = self.copiado(correo(1))
        origen = self.carpeta(ident)
        entrada = self.entrada(ident).name
        for carpeta, clave in ((entrada, "../resumen"), ("..", "7-1"), (entrada, "7-999")):
            self.assertIsNone(buscar.archivo(origen, carpeta, clave))

    def test_restaurar_solo_los_elegidos(self):
        ident = self.copiado(correo(1), correo(2), correo(3))
        m = self.api.buscar({"carpeta": str(self.carpeta(ident)), "texto": "m2"})["correos"][0]
        self.servidor.carpetas["INBOX"] = []
        r = self.restaurar(ident, solo=[{"dir": m["dir"], "clave": m["clave"]}])
        self.assertEqual(1, r["subidos"])
        self.assertIn(b"cuerpo 2", self.servidor.carpetas["INBOX"][0][0])

    def test_restaurar_una_carpeta_entera(self):
        ident = self.copiado(correo(1), correo(2))
        self.servidor.carpetas["INBOX"] = []
        r = self.restaurar(ident, solo=[{"dir": self.entrada(ident).name}])
        self.assertEqual(2, r["subidos"])

    def test_una_linea_de_indice_incompleta_no_rompe_el_buzon(self):
        ident = self.copiado(correo(1), correo(2))
        ruta = self.entrada(ident) / "indice.jsonl"
        ruta.write_text(ruta.read_text(encoding="utf-8").replace('"bytes"', '"bytez"', 1), encoding="utf-8")
        self.assertEqual("bien", self.copiar(ident)["estado"])

    def test_de_una_carpeta_borrada_todo_cuenta_como_borrado(self):
        self.servidor.carpetas["INBOX.Vieja"] = [(correo(9), "", FECHA)]
        ident = self.copiado(correo(1))
        del self.servidor.carpetas["INBOX.Vieja"]
        self.copiar(ident)
        r = self.api.buscar({"carpeta": str(self.carpeta(ident)), "borrados": True})
        self.assertEqual(1, r["total"])

    def test_cambio_de_uidvalidity_no_duplica_la_busqueda(self):
        ident = self.copiado(correo(1), correo(2))
        self.servidor.validez = 8
        self.copiar(ident)
        self.assertEqual(2, self.api.buscar({"carpeta": str(self.carpeta(ident))})["total"])

    def test_dos_carpetas_con_el_mismo_nombre_de_destino(self):
        self.servidor.separador = "/"
        self.servidor.carpetas.update({"a.b": [(correo(5), "", FECHA)], "a_b": [(correo(6), "", FECHA)]})
        ident = self.copiado(correo(1))
        self.servidor.separador = "."
        self.servidor.carpetas.clear()
        self.servidor.carpetas["INBOX"] = []
        self.restaurar(ident, que="todo")
        self.assertEqual({"INBOX", "a_b"}, set(self.servidor.carpetas))

    def test_copiar_todos(self):
        self.alta()
        self.alta(correo="bea@empresa.com")
        self.assertEqual({}, self.api.copiar_todos())
        r = self.esperar()
        self.assertEqual(("bien", 2), (r["estado"], len(r["buzones"])))


# las pruebas heredadas ya se pasan en test_app.py
for nombre in [n for n in dir(test_app.Aplicacion) if n.startswith("test_")]:
    setattr(Copia, nombre, None)


class Cabeceras(unittest.TestCase):
    """La búsqueda usa las cabeceras anotadas y no abre el .eml."""

    def test_del_indice_y_de_las_copias_antiguas(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as temporal:
            carpeta = Path(temporal) / "INBOX_x"
            carpeta.mkdir()
            cc.escribir_json(carpeta / "carpeta.json", {"nombre_imap": "INBOX"})
            cuerpo = b"From: ana@ejemplo.es\r\nSubject: =?utf-8?q?Presupuesto_a=C3=B1o?=\r\n\r\nhola"
            (carpeta / "1-1.eml").write_bytes(cuerpo)
            (carpeta / "1-2.eml").write_bytes(cuerpo)
            linea = {"bytes": len(cuerpo), "sha256": "a"}
            (carpeta / "indice.jsonl").write_text(
                json.dumps({**linea, "clave": "1-1", "cab": cc.cabeceras(cuerpo)}) + "\n"
                + json.dumps({**linea, "clave": "1-2"}) + "\n", encoding="utf-8")
            buscar._CABECERAS.clear()
            self.assertEqual(buscar.buscar(Path(temporal), "presupuesto ano")["total"], 2)
            guardadas = json.loads((carpeta / "cabeceras.json").read_text(encoding="utf-8"))
            self.assertEqual(list(guardadas), ["1-2"])  # la 1-1 ya estaba en el índice


if __name__ == "__main__":
    unittest.main()
