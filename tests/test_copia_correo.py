"""Pruebas contra un servidor IMAP mínimo en local, con el imaplib real."""
import hashlib
import imaplib
import re
import shutil
import socketserver
import ssl
import tempfile
import threading
import unittest
from datetime import datetime
from unittest import mock
from pathlib import Path

import almacen
import copia_correo as cc

FECHA = "05-Jan-2024 10:00:00 +0100"


def correo(n, ident=True):
    cabecera = f"Message-ID: <{n}@prueba>\r\n" if ident else ""
    return f"{cabecera}Subject: m{n}\r\n\r\ncuerpo {n}\r\n".encode()


class Manejador(socketserver.StreamRequestHandler):
    def responder(self, texto):
        self.wfile.write(texto.encode() + b"\r\n")

    def estado(self, nombre):
        todos = self.server.carpetas[nombre]
        marcas = hashlib.sha1(repr([m and (hash(m[0]), m[1]) for m in todos]).encode()).hexdigest()
        return (f'* STATUS "{nombre}" (MESSAGES {sum(m is not None for m in todos)} UIDNEXT '
                f'{len(todos) + 1} UIDVALIDITY {self.server.validez} '
                f'HIGHESTMODSEQ {int(marcas[:12], 16)})')

    def handle(self):
        carpetas = self.server.carpetas
        actual = None
        tocados = []
        self.responder("* OK listo")
        while True:
            linea = self.rfile.readline().decode().rstrip("\r\n")
            if not linea:
                return
            etiqueta, orden, *resto = linea.split(" ", 2)
            resto = resto[0] if resto else ""
            orden = orden.upper()
            if orden == "CAPABILITY":
                self.responder("* CAPABILITY IMAP4rev1"
                               + (" UIDPLUS" if self.server.uidplus else "")
                               + (" X-GM-EXT-1" if self.server.gmail else "")
                               + (" CONDSTORE" if self.server.condstore else "")
                               + (" LIST-STATUS" if self.server.lista_estados else ""))
            elif orden == "LIST" and "RETURN" in resto:
                for nombre in carpetas:
                    self.responder(f'* LIST () "{self.server.separador}" "{nombre}"')
                    self.responder(self.estado(nombre))
            elif orden == "LIST":
                for nombre in carpetas:
                    marcas = self.server.marcas.get(nombre, "\\HasNoChildren")
                    self.responder(f'* LIST ({marcas}) "{self.server.separador}" "{nombre}"')
            elif orden in ("SELECT", "EXAMINE"):
                actual = resto.strip('"')
                if actual not in carpetas:
                    self.responder(f"{etiqueta} NO no existe")
                    continue
                self.server.ordenes.append(orden)
                self.responder(f"* {sum(m is not None for m in carpetas[actual])} EXISTS")
                self.responder(f"* OK [UIDVALIDITY {self.server.validez}] ok")
                if self.server.condstore:
                    self.responder("* OK [HIGHESTMODSEQ 100] ok")
            elif orden == "STATUS":
                nombre = resto[:resto.rindex("(")].strip().strip('"')
                if nombre not in carpetas:
                    self.responder(f"{etiqueta} NO no existe")
                    continue
                self.server.ordenes_estado += 1
                self.responder(self.estado(nombre))
            elif orden == "CREATE":
                carpetas.setdefault(resto.strip('"'), [])
            elif orden == "APPEND":
                m = re.match(r'"([^"]*)"(?: \(([^)]*)\))?(?: "([^"]*)")? \{(\d+)\}', resto)
                self.responder("+ adelante")
                cuerpo = self.rfile.read(int(m[4]))
                self.rfile.readline()
                if self.server.rechaza_cuerpo and self.server.rechaza_cuerpo in cuerpo:
                    self.responder(f"{etiqueta} BAD rechazado")
                    continue
                if self.server.rechaza_marcas and m[2]:
                    self.responder(f"{etiqueta} NO marcas no admitidas")
                    continue
                if self.server.cortar_antes_append:
                    self.server.cortar_antes_append -= 1
                    return  # corta sin guardar el mensaje
                carpetas[m[1]].append((cuerpo, m[2] or "", m[3] or FECHA))
                if self.server.cortar_tras_append:
                    self.server.cortar_tras_append -= 1
                    return  # guarda el mensaje y corta sin contestar
            elif orden == "UID":
                sub, args = resto.split(" ", 1)
                mensajes = carpetas[actual]
                if sub.upper() == "SEARCH" and self.server.rechaza_search:
                    self.responder(f"{etiqueta} NO ocupado")
                    continue
                if sub.upper() == "SEARCH":
                    self.responder("* SEARCH " + " ".join(
                        str(n) for n, m in enumerate(mensajes, 1) if m is not None))
                elif sub.upper() == "STORE":
                    uids, signo, _ = args.split(" ", 2)
                    if signo == "(UNCHANGEDSINCE":
                        signo = args.split(") ", 1)[1].split(" ")[0]
                        tocados = [u for u in map(int, uids.split(",")) if u in self.server.tocados]
                        self.server.ordenes.append("CONDICIONAL")
                    self.server.ordenes.append("STORE" + signo[0])
                    for uid in map(int, uids.split(",")):
                        if uid in tocados:
                            continue
                        cuerpo, flags, fecha = mensajes[uid - 1]
                        marcas = [x for x in flags.split() if x != "\\Deleted"]
                        if signo.startswith("+"):
                            marcas.append("\\Deleted")
                        mensajes[uid - 1] = (cuerpo, " ".join(marcas), fecha)
                elif sub.upper() == "EXPUNGE":
                    self.server.ordenes.append("EXPUNGE")
                    if self.server.rechaza_expunge:
                        self.responder(f"{etiqueta} NO no se puede")
                        continue
                    for uid in map(int, args.split(",")):
                        if mensajes[uid - 1] and "\\Deleted" in mensajes[uid - 1][1]:
                            mensajes[uid - 1] = None  # los UID de los demás no cambian
                else:
                    uids, que = args.split(" ", 1)
                    if "BODY.PEEK[])" in que and str(self.server.veneno) in uids.split(","):
                        self.responder(f"{etiqueta} NO no se puede leer")
                        continue
                    for uid in map(int, uids.split(",")):
                        if mensajes[uid - 1] is None:
                            continue
                        cuerpo, flags, fecha = mensajes[uid - 1]
                        if "BODY.PEEK" in que:
                            if "HEADER" in que:
                                cabecera = re.split(rb"\r?\n\r?\n", cuerpo)[0]
                                cuerpo = b"".join(
                                    linea + b"\r\n" for linea in cabecera.splitlines()
                                    if linea.lower().startswith((b"message-id:", b"date:", b"subject:"))
                                ) + b"\r\n"
                            self.wfile.write(
                                f"* {uid} FETCH (UID {uid} BODY[] {{{len(cuerpo)}}}\r\n".encode()
                                + cuerpo + b")\r\n")
                        elif "X-GM-MSGID" in que:
                            ident = int(hashlib.sha1(cuerpo).hexdigest()[:12], 16)
                            self.responder(f"* {uid} FETCH (X-GM-MSGID {ident} UID {uid})")
                        else:
                            self.responder(
                                f'* {uid} FETCH (UID {uid} FLAGS ({flags}) INTERNALDATE '
                                f'"{fecha}" RFC822.SIZE {len(cuerpo)})')
            elif orden == "LOGOUT":
                self.responder("* BYE")
                self.responder(f"{etiqueta} OK")
                return
            codigo = f"[MODIFIED {','.join(map(str, tocados))}] " if tocados else ""
            tocados = []
            self.responder(f"{etiqueta} OK {codigo}hecho")


class Servidor(socketserver.ThreadingTCPServer):
    daemon_threads = True

    def __init__(self, carpetas):
        super().__init__(("127.0.0.1", 0), Manejador)
        self.carpetas = carpetas
        self.ordenes = []
        self.marcas = {}
        self.separador = "."
        self.validez = 7
        self.gmail = False
        self.condstore = self.lista_estados = False
        self.ordenes_estado = 0
        self.uidplus = True
        self.tocados = set()
        self.rechaza_expunge = False
        self.veneno = None
        self.rechaza_search = self.rechaza_marcas = False
        self.rechaza_cuerpo = None
        self.cortar_tras_append = self.cortar_antes_append = 0
        threading.Thread(target=self.serve_forever, daemon=True).start()


class Pruebas(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.origen = self.servidor({
            "INBOX": [(correo(1), "\\Seen", FECHA), (correo(2, ident=False), "", FECHA)],
            "INBOX.Env&AO0-os": [(correo(3), "\\Seen \\Recent", FECHA)],
            "INBOX.Vac&AO0-a": [],
        })

    def servidor(self, carpetas):
        s = Servidor(carpetas)
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        return s

    def buzon(self, servidor):
        b = cc.Buzon("127.0.0.1", servidor.server_address[1], "a@b.c", "x",
                     conexion=lambda h, p: imaplib.IMAP4(h, p, timeout=10))
        self.addCleanup(b.cerrar)
        return b

    def copiar(self):
        return cc.copiar_buzon(self.buzon(self.origen), self.tmp / "a@b.c", aviso=lambda t: None)

    def test_copia_completa_en_solo_lectura(self):
        resumen = self.copiar()
        self.assertTrue(resumen["completo"])
        self.assertEqual([2, 1, 0], [f["copiados"] for f in resumen["carpetas"]])
        self.assertEqual("INBOX.Envíos", resumen["carpetas"][1]["carpeta"])
        cuerpos = sorted(p.read_bytes() for p in self.tmp.rglob("*.eml"))
        self.assertEqual(sorted(correo(n, n != 2) for n in (1, 2, 3)), cuerpos)
        self.assertEqual({"EXAMINE"}, set(self.origen.ordenes))
        self.assertEqual((3, sum(map(len, cuerpos)), []), cc.verificar(self.tmp))

    def test_mismo_numero_en_varias_carpetas_copiando_a_la_vez(self):
        # el número lo pone el servidor y solo es único dentro de su carpeta
        nombres = ["INBOX", "INBOX.Uno", "INBOX.Dos"]
        for i, nombre in enumerate(nombres):
            self.origen.carpetas[nombre] = [(correo(f"{i}-{n}"), "", FECHA) for n in range(60)]
        with mock.patch.object(cc, "LOTE_MENSAJES", 3):  # muchos lotes repartidos entre conexiones
            self.assertTrue(self.copiar()["completo"])
        for i, nombre in enumerate(nombres):
            (carpeta,) = self.tmp.rglob(nombre.replace(".", "?") + "_*")
            self.assertEqual({f"7-{n + 1}.eml": correo(f"{i}-{n}") for n in range(60)},
                             {p.name: p.read_bytes() for p in carpeta.glob("*.eml")}, nombre)
        self.assertEqual([], cc.verificar(self.tmp)[2])

    def test_repetir_solo_baja_lo_que_falta_y_conserva_lo_borrado(self):
        self.copiar()
        next(self.tmp.rglob("7-1.eml")).write_bytes(b"cortado")
        self.assertEqual(1, len(cc.verificar(self.tmp)[2]))
        self.assertEqual(1, sum(f["nuevos"] for f in self.copiar()["carpetas"]))
        self.assertEqual([], cc.verificar(self.tmp)[2])
        del self.origen.carpetas["INBOX"][1]
        self.copiar()
        self.assertEqual(3, len(list(self.tmp.rglob("*.eml"))))

    def repetir(self):
        """Copia otra vez y da (carpetas abiertas, resumen)."""
        del self.origen.ordenes[:]
        resumen = self.copiar()
        return len(self.origen.ordenes), resumen

    def test_lo_que_no_ha_cambiado_no_se_vuelve_a_recorrer(self):
        self.origen.condstore = True
        self.copiar()
        abiertas, resumen = self.repetir()
        self.assertEqual(0, abiertas)
        self.assertTrue(resumen["completo"])
        self.assertEqual([2, 1, 0], [f["copiados"] for f in resumen["carpetas"]])

    def test_cualquier_novedad_vuelve_a_abrir_su_carpeta(self):
        self.origen.condstore = True
        self.copiar()
        entrada = self.origen.carpetas["INBOX"]
        entrada[0] = (entrada[0][0], "\\Seen \\Answered", entrada[0][2])  # solo una marca
        self.assertEqual(1, self.repetir()[0])
        marcas = next(self.tmp.rglob("INBOX_*/marcas.json")).read_text(encoding="utf-8")
        self.assertIn("Answered", marcas)
        entrada.append((correo(9), "", FECHA))
        abiertas, resumen = self.repetir()
        self.assertEqual((2, 1), (abiertas, resumen["carpetas"][0]["nuevos"]))  # la sesión y la de bajar
        entrada[0] = None
        self.assertEqual(1, self.repetir()[0])
        self.assertEqual(0, self.repetir()[0])

    def test_un_archivo_danado_se_recupera_aunque_el_servidor_siga_igual(self):
        self.origen.condstore = True
        self.copiar()
        next(self.tmp.rglob("INBOX_*/7-1.eml")).write_bytes(b"cortado")
        abiertas, resumen = self.repetir()
        self.assertEqual((2, 1), (abiertas, resumen["carpetas"][0]["nuevos"]))  # la sesión y la de bajar
        self.assertEqual([], cc.verificar(self.tmp)[2])

    def test_con_list_status_no_se_pregunta_carpeta_por_carpeta(self):
        self.origen.condstore = self.origen.lista_estados = True
        self.copiar()
        abiertas, resumen = self.repetir()
        self.assertEqual((0, 0, True), (abiertas, self.origen.ordenes_estado, resumen["completo"]))

    def test_sin_condstore_se_recorre_todo(self):
        self.copiar()
        self.assertEqual(3, self.repetir()[0])

    def test_restaurar_crea_carpetas_y_no_duplica(self):
        self.copiar()
        nuevo = self.servidor({"INBOX": []})
        for esperado in ((3, 0, 0), (0, 3, 0)):
            resultado = cc.restaurar_buzon(self.buzon(nuevo), self.tmp / "a@b.c",
                                           aviso=lambda t: None)
            self.assertEqual(esperado, resultado)
        self.assertEqual(set(self.origen.carpetas), set(nuevo.carpetas))
        cuerpo, flags, fecha = nuevo.carpetas["INBOX.Env&AO0-os"][0]
        self.assertEqual((correo(3), "\\Seen", FECHA), (cuerpo, flags, fecha))

    def test_restaurar_sin_fecha_ni_identificador_no_duplica(self):
        cuerpo = b"Date: Tue, 03 Mar 2020 09:00:00 +0100\r\nSubject: sin ficha\r\n\r\nHola\r\n"
        self.origen.carpetas["INBOX"] = [(cuerpo, "", FECHA)]
        self.copiar()
        for ruta in self.tmp.rglob("indice.jsonl"):
            ruta.write_text(ruta.read_text(encoding="utf-8").replace(FECHA, ""), encoding="utf-8")
        nuevo = self.servidor({"INBOX": []})
        for _ in range(2):
            cc.restaurar_buzon(self.buzon(nuevo), self.tmp / "a@b.c", aviso=lambda t: None)
        self.assertEqual(1, sum(c == cuerpo for c, _, _ in nuevo.carpetas["INBOX"]))
        fecha = next(f for c, _, f in nuevo.carpetas["INBOX"] if c == cuerpo)
        self.assertEqual(cc.instante("03-Mar-2020 09:00:00 +0100"), cc.instante(fecha))

    def test_clave_guardada_evita_preguntar(self):
        datos = ("prueba.invalid", "copia-correo-test@prueba.invalid")
        self.addCleanup(almacen.borrar, *datos)
        almacen.guardar(*datos, "valor-ficticio-ñ")
        self.assertEqual("valor-ficticio-ñ", almacen.leer(*datos))
        self.assertTrue(almacen.borrar(*datos))
        self.assertIsNone(almacen.leer(*datos))

        class Guardadas:
            leer = staticmethod(lambda servidor, cuenta: "x")

        puerto = self.origen.server_address[1]
        with mock.patch("getpass.getpass", side_effect=AssertionError("no debe preguntar")):
            buzones, saltadas = cc.pedir_acceso(
                "127.0.0.1", puerto, ["a@b.c"], guardadas=Guardadas,
                conexion=lambda h, p: imaplib.IMAP4(h, p, timeout=10))
        self.assertEqual((["a@b.c"], []), ([c for c, _ in buzones], saltadas))
        buzones[0][1].cerrar()

    def test_generar_y_leer_el_bloc(self):
        bloc = self.tmp / "claves.txt"
        cc.generar_claves(["a@b.c", "d@b.c"], bloc)
        leidas = cc.DeArchivo(bloc)
        self.assertEqual(20, len(leidas.leer("s", "a@b.c")))
        self.assertNotEqual(leidas.leer("s", "a@b.c"), leidas.leer("s", "d@b.c"))
        with self.assertRaises(FileExistsError):
            cc.generar_claves(["a@b.c"], bloc)


class Cifrado(unittest.TestCase):
    def test_en_el_143_cifra_antes_de_identificarse(self):
        error = imaplib.IMAP4.error
        with mock.patch.object(cc.imaplib, "IMAP4") as sin_cifrar:
            sin_cifrar.error = error
            sesion = cc.conectar("mail.ejemplo.es", 143)
        sesion.starttls.assert_called_once()
        self.assertTrue(sesion.starttls.call_args[0][0].check_hostname)

    def test_sin_starttls_no_se_sigue(self):
        error = imaplib.IMAP4.error
        with mock.patch.object(cc.imaplib, "IMAP4") as sin_cifrar:
            sin_cifrar.error = error
            sin_cifrar.return_value.starttls.side_effect = error("no")
            with self.assertRaises(ssl.SSLError):
                cc.conectar("mail.ejemplo.es", 143)
        sin_cifrar.return_value.shutdown.assert_called_once()


class Fechas(unittest.TestCase):
    def test_la_lectura_rapida_da_lo_mismo_que_la_de_siempre(self):
        for fecha in ("05-Jan-2020 10:00:00 +0100", " 5-feb-1969 23:59:59 -0730", "29-Feb-2024 00:00:00 +0000"):
            lenta = datetime.strptime(fecha.strip(), "%d-%b-%Y %H:%M:%S %z").timestamp()
            self.assertEqual(lenta, cc.instante(fecha))
        for rara in ("31-Feb-2020 10:00:00 +0100", "ayer", ""):
            self.assertEqual(rara, cc.instante(rara))


if __name__ == "__main__":
    unittest.main()
