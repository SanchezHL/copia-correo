"""Contactos y calendarios, con un servidor DAV de mentira (sin red)."""
import shutil
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit

import dav

CORREO, SERVIDOR = "ana@ejemplo.es", "ejemplo.correoseguro.dinaserver.com"
TARJETA = b"BEGIN:VCARD\r\nVERSION:3.0\r\nUID:c-%d\r\nFN:Persona %d\r\nEND:VCARD\r\n"
CITA = (b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:e-1\r\nSUMMARY:Reunion\r\n"
        b"ORGANIZER:mailto:ana@ejemplo.es\r\nATTENDEE;CN=Luis:mailto:luis@ejemplo.es\r\n"
        b"END:VEVENT\r\nEND:VCALENDAR\r\n")


class Cabeceras(dict):
    pass


class Servidor:
    def __init__(self, contactos=(), citas=()):
        self.cosas = {"carddav": {f"{n}.vcf": c for n, c in enumerate(contactos)},
                      "caldav": {f"{n}.ics": c for n, c in enumerate(citas)}}
        self.pedidas = []
        self.clave_mala = False

    def __call__(self, metodo, url, cabeceras, cuerpo=None):
        partes = urlsplit(url)
        self.pedidas.append((metodo, partes.hostname))
        if self.clave_mala:
            return 401, Cabeceras(), b""
        trozos = partes.path.strip("/").split("/")
        if len(trozos) < 2 or trozos[0] != "remote":
            return 404, Cabeceras(), b""
        tipo = trozos[1]
        casa = "/".join(trozos[:4])
        cosas = self.cosas[tipo]
        if metodo == "GET":
            return (200, Cabeceras(), cosas[trozos[-1]]) if trozos[-1] in cosas else (404, Cabeceras(), b"")
        if metodo == "PUT":
            if trozos[-1] in cosas:
                return 412, Cabeceras(), b""
            cosas[trozos[-1]] = cuerpo
            return 201, Cabeceras(), b""
        espacio, clase = (("urn:ietf:params:xml:ns:carddav", "addressbook") if tipo == "carddav"
                          else ("urn:ietf:params:xml:ns:caldav", "calendar"))

        def fila(href, tipos=""):
            return (f"<d:response><d:href>{href}</d:href><d:propstat><d:prop><d:resourcetype>{tipos}"
                    f"</d:resourcetype><d:displayname>Principal</d:displayname></d:prop></d:propstat></d:response>")

        base = f"/{casa}/"
        if len(trozos) == 4:  # la casa: dentro está la libreta
            filas = fila(base, "<d:collection/>") + fila(base + "principal/", f'<d:collection/><x:{clase} xmlns:x="{espacio}"/>')
        else:
            dentro = f"/{casa}/principal/"
            filas = fila(dentro, "<d:collection/>") + "".join(fila(dentro + n) for n in cosas)
        return 207, Cabeceras(), f'<d:multistatus xmlns:d="DAV:">{filas}</d:multistatus>'.encode()


class Agenda(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.origen = Servidor([TARJETA % (n, n) for n in range(3)], [CITA])

    def cliente(self, servidor):
        return dav.Cliente(CORREO, "x", dav.permitidos_para(CORREO, SERVIDOR), servidor)

    def test_ida_y_vuelta_sin_duplicar_ni_invitar(self):
        r = dav.copiar(self.cliente(self.origen), self.tmp, CORREO, SERVIDOR)
        self.assertEqual((3, 1, []), (r["contactos"], r["calendarios"], r["problemas"]))
        self.assertEqual(1, len(list((self.tmp / "_agenda" / "contactos").glob("*.vcf"))))
        destino = Servidor([TARJETA % (0, 0)])
        r = dav.restaurar(self.cliente(destino), self.tmp, CORREO, SERVIDOR)
        self.assertEqual((2, 1, []), (r["contactos"], r["calendarios"], r["problemas"]))
        self.assertEqual(3, len(destino.cosas["carddav"]))
        cita = next(iter(destino.cosas["caldav"].values()))
        self.assertIn(b"ATTENDEE;SCHEDULE-AGENT=CLIENT;CN=Luis", cita)
        self.assertIn(b"ORGANIZER;SCHEDULE-AGENT=CLIENT:", cita)
        r = dav.restaurar(self.cliente(destino), self.tmp, CORREO, SERVIDOR)
        self.assertEqual((0, 0), (r["contactos"], r["calendarios"]))

    def test_borrar_en_el_servidor_no_borra_la_copia(self):
        dav.copiar(self.cliente(self.origen), self.tmp, CORREO, SERVIDOR)
        self.origen.cosas["carddav"].clear()
        dav.copiar(self.cliente(self.origen), self.tmp, CORREO, SERVIDOR)
        self.assertEqual(3, len(list((self.tmp / "_agenda" / "contactos").glob("*/*.vcf"))))

    def test_con_boton_de_parar_como_en_la_ventana(self):
        parar = lambda: False
        r = dav.copiar(self.cliente(self.origen), self.tmp, CORREO, SERVIDOR, parar=parar)
        self.assertEqual((3, []), (r["contactos"], r["problemas"]))
        r = dav.restaurar(self.cliente(Servidor()), self.tmp, CORREO, SERVIDOR, parar=parar)
        self.assertEqual((3, 1, []), (r["contactos"], r["calendarios"], r["problemas"]))

    def test_vaciar_la_libreta_no_la_vacia_en_la_copia_y_los_fallos_se_dicen(self):
        dav.copiar(self.cliente(self.origen), self.tmp, CORREO, SERVIDOR)
        self.origen.cosas["carddav"] = {"9.vcf": b"<html>"}
        r = dav.copiar(self.cliente(self.origen), self.tmp, CORREO, SERVIDOR)
        self.assertEqual(["1 contactos no se han podido leer."], r["problemas"])
        destino = Servidor()

        def rechaza(metodo, *a):
            return (409, {}, b"") if metodo == "PUT" else destino(metodo, *a)

        r = dav.restaurar(self.cliente(rechaza), self.tmp, CORREO, SERVIDOR)
        self.assertIn("3 contactos no se han podido subir.", r["problemas"])

    def test_la_clave_solo_viaja_a_sus_servidores_y_con_https(self):
        cliente = self.cliente(self.origen)
        for url in ("https://malo.example/x", "http://dinahosting.email/x"):
            with self.assertRaises(dav.ErrorDav):
                cliente("GET", url)
        self.assertEqual([], self.origen.pedidas)

        def salta(*a):
            return 302, {"Location": "https://malo.example/robar"}, b""
        with self.assertRaises(dav.ErrorDav):
            self.cliente(salta)("GET", "https://dinahosting.email/x")
        self.assertEqual({"mail.otra.com"}, dav.permitidos_para(CORREO, "mail.otra.com"))

    def test_clave_rechazada_y_sin_servicio(self):
        self.origen.clave_mala = True
        r = dav.copiar(self.cliente(self.origen), self.tmp, CORREO, SERVIDOR)
        self.assertEqual(2, len(r["problemas"]))
        r = dav.copiar(self.cliente(lambda *a: (404, {}, b"")), self.tmp, CORREO, SERVIDOR)
        self.assertEqual((None, None, []), (r["contactos"], r["calendarios"], r["problemas"]))


if __name__ == "__main__":
    unittest.main()
