"""Las funciones de la 1.3.0: segunda copia, avisos, plazos, archivo, adjuntos,
informe, secciones y cambio de hosting."""
import threading
import bandeja
import imaplib
import json
import shutil
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

import app_api
import buzones as bz
import copia_correo as cc
import extras
import test_copia_correo as base

SERVIDOR = "mail.empresa.com"


def con_adjunto(n, nombre, bytes_=1_200_000):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = "a@b.c", "c@d.e", f"grande {n}"
    m["Message-ID"] = f"<g{n}@p>"
    m.set_content("hola")
    m.add_attachment(b"x" * bytes_, maintype="application", subtype="pdf", filename=nombre)
    return m.as_bytes().replace(b"\n", b"\r\n")


class Con(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        claves = {}
        for p in (mock.patch.dict("os.environ", {"COPIA_CORREO_DATOS": str(self.tmp / "datos")}),
                  mock.patch("almacen.guardar", lambda s, c, k: claves.__setitem__((s, c), k)),
                  mock.patch("almacen.leer", lambda s, c: claves.get((s, c))),
                  mock.patch("almacen.borrar", lambda s, c: claves.pop((s, c), None) is not None),
                  mock.patch("os.startfile", create=True)):
            p.start()
            self.addCleanup(p.stop)
        self.correos = [(base.correo(n), "", base.FECHA) for n in range(1, 131)]
        self.servidor = base.Servidor({"INBOX": list(self.correos)})
        self.addCleanup(self.servidor.server_close)
        self.addCleanup(self.servidor.shutdown)
        puerto = self.servidor.server_address[1]
        self.api = app_api.Api(conexion=lambda h, p: imaplib.IMAP4("127.0.0.1", puerto, timeout=10),
                               mx=lambda d: "", ip=lambda x: "", programar=lambda *a: None)
        self.id = self.anadir("ana@empresa.com")
        self.carpeta = self.tmp / "copias" / "ana@empresa.com"

    def anadir(self, correo, **mas):
        ident = bz.nuevo_id()
        bz.anadir({"id": ident, "correo": correo, "usuario": correo, "tipo": "otro", "puerto": 993,
                   "servidor": SERVIDOR, "destino": str(self.tmp / "copias"), "recordar": True,
                   "repetir": "no", "hora": "09:00", "creado": datetime.now().isoformat(), **mas})
        import almacen
        almacen.guardar(SERVIDOR, correo, "x")
        return ident

    def buzon(self):
        return bz.buscar(self.id)

    def copiar(self):
        r = app_api.hacer_copia(self.id, "x", self.api._conexion)
        self.assertEqual("bien", r["estado"], r["problemas"])
        return r

    def esperar(self, r):
        self.assertEqual({}, r)
        while self.api.estado_trabajo()["activo"]:
            time.sleep(0.05)
        return self.api.estado_trabajo()["resultado"]

    def archivos(self):
        return len(list(self.carpeta.rglob("*.eml")))


class Avisos(Con):
    def test_borrado_masivo_avisa_frena_la_limpieza_y_no_quita_nada(self):
        bz.actualizar(self.id, conservar=3, limpieza=6)
        self.copiar()
        self.assertEqual(130, self.buzon()["en_servidor"])
        del self.servidor.carpetas["INBOX"][10:]
        self.copiar()
        self.assertIn("120", self.buzon()["alerta"]["texto"])
        self.assertEqual(130, self.archivos())
        self.assertIn("aviso", app_api.limpiar(self.id, "x", self.api._conexion))
        self.api.aviso_visto(self.id)
        self.assertIsNone(self.buzon()["alerta"])

    def test_lo_normal_no_avisa(self):
        self.assertIsNone(extras.cambio_raro(None, 5))
        self.assertIsNone(extras.cambio_raro(1000, 900))
        self.assertIsNone(extras.cambio_raro(1000, 1200))
        self.assertIsNotNone(extras.cambio_raro(1000, 700))
        self.assertIsNotNone(extras.cambio_raro(40, 5))  # pocos correos, pero casi todos
        self.assertIsNone(extras.cambio_raro(1000, 700, True))
        self.assertIsNotNone(extras.cambio_raro(1000, 300, True))


class Plazo(Con):
    def test_por_defecto_no_se_quita_nada_y_con_plazo_solo_lo_vencido(self):
        self.copiar()
        self.servidor.carpetas["INBOX"][0] = None
        self.copiar()
        self.assertEqual(130, self.archivos())
        idos = next(self.carpeta.glob("*/idos.json"))
        self.assertEqual(1, len(json.loads(idos.read_text())))
        despues = datetime.now() + timedelta(days=200)
        self.assertEqual(0, extras.rotar(self.carpeta, 12, despues)[0])
        self.assertEqual(1, extras.rotar(self.carpeta, 6, despues)[0])  # vence, pero no se borra
        self.assertEqual(130, self.archivos())
        self.assertEqual(1, extras.rotar(self.carpeta, 6, despues, quitar=True)[0])
        self.assertEqual(129, self.archivos())
        self.assertEqual([], cc.verificar(self.carpeta)[2])
        self.copiar()
        self.assertEqual(129, self.archivos())

    def vencer(self):
        """Un correo que ya no está en el buzón desde hace más que el plazo."""
        self.servidor.carpetas["INBOX"][0] = None
        self.copiar()
        idos = next(self.carpeta.glob("*/idos.json"))
        clave = next(iter(json.loads(idos.read_text())))
        idos.write_text(json.dumps({clave: "2020-01-01"}))

    def test_ninguna_copia_automatica_borra_lo_vencido(self):
        self.copiar()
        self.api.conservar(self.id, 3, True)
        self.vencer()
        self.copiar()
        self.assertEqual(130, self.archivos())
        self.assertEqual(1, self.buzon()["por_vencer"]["correos"])
        self.assertEqual({"borrados": 1}, self.api.quitar_vencidos(self.id, False, self.api.contar_vencidos(self.id)["correos"]))
        self.assertEqual(129, self.archivos())
        self.assertIsNone(self.buzon()["por_vencer"])

    def test_vencidos_de_las_dos_copias_solo_si_se_pide(self):
        usb = self.tmp / "usb"
        usb.mkdir()
        bz.preferir(segunda=str(usb))
        self.copiar()
        self.api.conservar(self.id, 3, True)
        self.vencer()
        self.copiar()
        segunda = next((usb / "ana@empresa.com").glob("*/carpeta.json")).parent
        self.assertEqual({"borrados": 1}, self.api.quitar_vencidos(self.id, True, self.api.contar_vencidos(self.id)["correos"]))
        self.assertEqual(129, len(list(segunda.glob("*.eml"))))
        self.assertEqual(129, self.archivos())

    def test_borrar_la_copia_pide_la_direccion_y_respeta_lo_ajeno(self):
        self.copiar()
        ajeno = self.carpeta / "mis notas.txt"
        ajeno.write_text("no es del programa")
        bz.actualizar(self.id, repetir="semana")
        self.assertEqual({}, self.api.borrar_copia(self.id))
        self.assertEqual(0, self.archivos())
        self.assertEqual(["mis notas.txt"], [p.name for p in self.carpeta.iterdir()])
        b = self.buzon()
        self.assertEqual(("no", None, ""), (b["repetir"], b["ultima"], b["ultima_correcta"]))
        self.assertIn("error", self.api.borrar_copia(self.id))

    def test_quitar_borrar_o_las_dos_cosas_con_varios(self):
        self.copiar()
        otro = self.anadir("luis@empresa.com")
        self.assertEqual({"hechos": 1}, self.api.varios([otro, "nadie"], "quitar"))
        self.assertEqual(130, self.archivos())
        self.assertIn("error", self.api.varios([self.id], "otra cosa"))
        self.assertEqual({"hechos": 1}, self.api.varios([self.id], "borrar"))
        self.assertEqual((0, 1), (self.archivos(), len(bz.cargar())))
        self.copiar()
        self.assertEqual({"hechos": 1}, self.api.varios([self.id], "todo"))
        self.assertEqual((0, []), (self.archivos(), bz.cargar()))

    def esperar(self):
        while self.api.estado_trabajo()["activo"]:
            time.sleep(0.02)
        return self.api.estado_trabajo()["resultado"]

    def otro_disco(self):
        """Como si el destino fuera otro disco: no se puede renombrar."""
        return mock.patch("os.rename", side_effect=OSError(17, "otro disco"))

    def test_mover_a_otra_carpeta(self):
        self.copiar()
        nueva = self.tmp / "disco d"
        self.assertEqual(1, self.api.que_mover(str(nueva))["buzones"])
        self.assertEqual({}, self.api.mover_copias(str(nueva)) and {})
        self.assertEqual("bien", self.esperar()["estado"])
        self.assertFalse(self.carpeta.exists())
        self.assertEqual(str(nueva), self.buzon()["destino"])
        self.assertEqual(str(nueva), bz.preferencias()["destino"])
        self.assertEqual([], cc.verificar(nueva / "ana@empresa.com")[2])

    def test_entre_discos_se_compara_antes_de_quitar_la_original(self):
        self.copiar()
        nueva = self.tmp / "disco d"
        with self.otro_disco():
            self.api.mover_copias(str(nueva), self.id)
            self.assertEqual("bien", self.esperar()["estado"])
        self.assertFalse(self.carpeta.exists())
        self.assertEqual(130, len(list((nueva / "ana@empresa.com").rglob("*.eml"))))

    def test_si_lo_copiado_no_coincide_la_original_se_queda(self):
        self.copiar()
        nueva = self.tmp / "disco d"
        with self.otro_disco(), mock.patch("shutil.copy2",
                                           side_effect=lambda de, a: Path(a).write_bytes(b"roto")):
            self.api.mover_copias(str(nueva), self.id)
            self.assertEqual("problemas", self.esperar()["estado"])
        self.assertEqual(130, self.archivos())
        self.assertFalse((nueva / "ana@empresa.com").exists())
        self.assertNotEqual(str(nueva), self.buzon()["destino"])

    def test_no_pisa_una_carpeta_que_ya_existe(self):
        self.copiar()
        nueva = self.tmp / "disco d"
        (nueva / "ana@empresa.com").mkdir(parents=True)
        (nueva / "ana@empresa.com" / "algo.txt").write_text("x")
        self.api.mover_copias(str(nueva), self.id)
        self.assertEqual("problemas", self.esperar()["estado"])
        self.assertEqual(130, self.archivos())

    def test_espacio_por_disco(self):
        self.copiar()
        (d,) = self.api.espacio()["discos"]
        self.assertEqual(extras.pesa(self.carpeta), d["copias"])
        self.assertEqual(self.id, d["buzones"][0]["id"])

    def test_nombre_propio(self):
        self.api.renombrar(self.id, "  Ana   de ventas ")
        self.assertEqual("Ana de ventas", self.buzon()["nombre"])

    def test_pide_confirmacion(self):
        self.copiar()
        self.assertEqual({"correos": 0, "bytes": 0}, self.api.conservar(self.id, 6)["confirmar"])
        self.assertNotIn("conservar", self.buzon())
        self.assertEqual({}, self.api.conservar(self.id, 6, True))
        self.assertEqual(6, self.buzon()["conservar"])
        self.assertIn("error", self.api.conservar(self.id, 7))


class Segunda(Con):
    def test_se_actualiza_sola_nunca_borra_y_no_bloquea(self):
        usb = self.tmp / "usb"
        usb.mkdir()
        bz.preferir(segunda=str(usb))
        self.copiar()
        self.assertEqual(130, len(list(usb.rglob("*.eml"))))
        self.assertEqual("", self.buzon()["copia2"]["error"])
        self.servidor.carpetas["INBOX"][0] = None
        self.copiar()
        self.assertEqual(130, len(list(usb.rglob("*.eml"))))
        shutil.rmtree(usb)
        self.copiar()  # la copia sigue saliendo bien
        self.assertIn("conectado", self.buzon()["copia2"]["error"])
        self.assertTrue(self.buzon()["copia2"]["fecha"])

    def test_no_puede_estar_dentro_de_la_primera(self):
        with self.assertRaises(ValueError):
            extras.espejo(self.tmp, self.tmp / "dentro")


class Ensayo(Con):
    def test_tras_la_copia_y_detecta_un_archivo_roto(self):
        self.copiar()
        self.assertEqual((25, 0), (self.buzon()["ensayo"]["revisados"], self.buzon()["ensayo"]["fallos"]))
        next(self.carpeta.rglob("*.eml")).write_bytes(b"roto")
        self.assertEqual(1, extras.ensayo(self.carpeta, 200)["fallos"])


class Archivo(Con):
    def test_copia_final_comprueba_y_saca_de_la_rotacion(self):
        r = self.esperar(self.api.archivar(self.id, 12))
        self.assertEqual("bien", r["estado"], r.get("problemas"))
        b = self.buzon()
        self.assertTrue(b["archivado"] and b["conservar_hasta"] > b["archivado"])
        self.assertFalse(b["recordar"])
        self.assertIn("error", self.api.copiar(self.id))
        self.assertIn("error", self.api.copiar_todos())
        self.api.reactivar(self.id)
        self.assertFalse(self.buzon()["archivado"])


class Adjuntos(Con):
    def test_lista_los_grandes_y_los_guarda_sin_salirse(self):
        self.servidor.carpetas["INBOX"].append(
            (con_adjunto(1, "..\\..\\CON.pdf"), "", base.FECHA))
        self.copiar()
        lista = self.api.grandes(self.id)["correos"]
        self.assertEqual(1, len(lista))
        fuera = self.tmp / "fuera"
        r = self.api.guardar_adjuntos(self.id, lista + [{"dir": "..", "clave": "x"}], str(fuera))
        self.assertEqual((1, 0), (r["archivos"], r["fallos"]))
        guardado, = fuera.iterdir()
        self.assertEqual(1_200_000, guardado.stat().st_size)
        self.assertIn("ZoneId=3", Path(f"{guardado}:Zone.Identifier").read_text())

    def test_nombres_trampa(self):
        for malo in ("../../x.exe", "C:\\x", "CON", "nul.txt", "a‮gpj.exe", "", "a" * 500 + ".pdf"):
            limpio = extras.nombre_seguro(malo)
            self.assertNotRegex(limpio, r'[\\/:‮]|^(CON|NUL)(\.|$)')
            self.assertTrue(0 < len(limpio) < 100)


class Orden(Con):
    def test_secciones_etiquetas_e_informe(self):
        otro = self.anadir("luis@empresa.com", empresa="Antigua", etiqueta="Jefe")
        fila = {b["id"]: b for b in self.api.inicio()["buzones"]}[otro]
        self.assertEqual(("Antigua", ["Jefe"]), (fila["seccion"], fila["etiquetas"]))
        self.api.ordenar({"secciones": ["Sol", "Sol", ""], "buzones": [
            {"id": otro, "seccion": "Sol"}, {"id": self.id, "seccion": "Luna"}]})
        self.assertEqual(["Sol", "Luna"], bz.preferencias()["secciones"])
        self.api.etiquetar(otro, {"etiquetas": ["A", "a", " B "], "seccion": "Mar"})
        self.api.etiquetar_varios([otro, self.id], "Oficina")
        self.assertEqual(["A", "B", "Oficina"], bz.buscar(otro)["etiquetas"])
        self.assertIn("Mar", bz.preferencias()["secciones"])
        self.copiar()
        mes = datetime.now().strftime("%Y-%m")
        r = self.api.informe({"seccion": "Luna", "mes": mes, "carpeta": str(self.tmp)})
        datos = Path(r["archivo"]).read_bytes()
        self.assertTrue(datos.startswith(b"%PDF") and datos.rstrip().endswith(b"%%EOF"))
        self.assertIn(b"ana@empresa.com", datos)
        self.assertNotIn(b"luis@empresa.com", datos)
        self.assertIn("error", self.api.informe({"mes": "../x"}))


class Dominios(Con):
    def test_con_varios_dominios_se_agrupan_solos_y_lo_puesto_a_mano_manda(self):
        seccion = lambda: {b["correo"]: b["seccion"] for b in self.api.inicio()["buzones"]}
        self.assertEqual({"ana@empresa.com": ""}, seccion())
        otro = self.anadir("luis@otra.es")
        self.assertEqual({"ana@empresa.com": "empresa.com", "luis@otra.es": "otra.es"}, seccion())
        # reordenar no fija la automática; sacar uno de su sección sí se respeta
        self.api.ordenar({"secciones": ["empresa.com", "otra.es"], "buzones": [
            {"id": self.id, "seccion": "empresa.com"}, {"id": otro, "seccion": ""}]})
        self.assertNotIn("seccion", bz.buscar(self.id))
        self.assertEqual({"ana@empresa.com": "empresa.com", "luis@otra.es": ""}, seccion())


class Hosting(Con):
    def test_comparar_y_cambiar_de_servidor_sin_perder_nada(self):
        self.copiar()
        r = self.esperar(self.api.comparar({"servidor": "mail.nuevo.com", "ids": [self.id],
                                           "claves": {"ana@empresa.com": "x"}}))
        self.assertEqual((130, 130, "bien"), (r["comparados"][0]["copia"], r["comparados"][0]["nuevo"], r["estado"]))
        # en el servidor nuevo, mismos números para correos distintos
        self.servidor.carpetas["INBOX"] = [(base.correo(n), "", base.FECHA) for n in range(500, 630)]
        self.assertTrue(self.api.cambiar_servidor(self.id, "mail.nuevo.com")["falta_clave"])
        self.assertEqual({}, self.api.cambiar_servidor(self.id, "mail.nuevo.com", "x"))
        self.assertEqual("mail.nuevo.com", self.buzon()["servidor"])
        self.copiar()
        cuerpos = {p.read_bytes() for p in self.carpeta.rglob("*.eml")}
        self.assertEqual(260, len(cuerpos))


class Velocidad(unittest.TestCase):
    def test_el_freno_reparte_y_respeta_la_franja(self):
        antes = time.monotonic()
        freno = extras.Freno(100)
        freno.pasa(20_000), freno.pasa(20_000)
        self.assertGreater(time.monotonic() - antes, 0.35)
        noche = datetime(2026, 1, 1, 23, 0)
        self.assertTrue(extras.en_franja("22:00", "07:00", noche))
        self.assertFalse(extras.en_franja("09:00", "18:00", noche))

    def test_prevision_de_disco(self):
        ahora = datetime(2026, 12, 1)
        sucesos = [{"tipo": "copia", "estado": "bien", "bytes": b,
                    "fecha": (ahora - timedelta(days=d)).isoformat()} for d, b in ((30, 10**9), (0, 4 * 10**9))]
        self.assertEqual("2026-12-11", extras.llenado([sucesos], 10**9, ahora))
        self.assertIsNone(extras.llenado([sucesos[:1]], 10**9, ahora))


class Revision(Con):
    """Lo que encontró la revisión independiente."""

    def con_segunda(self):
        usb = self.tmp / "usb"
        usb.mkdir()
        bz.preferir(segunda=str(usb))
        return usb

    def test_al_cambiar_de_servidor_no_viaja_la_agenda_vieja_ni_se_borra_nada(self):
        self.copiar()
        bz.actualizar(self.id, conservar=3, limpieza=12,
                      agenda={"contactos": "https://viejo-proveedor.com/dav/"})
        r = self.api.cambiar_servidor(self.id, "nuevo.empresa.com", "otra")
        b = self.buzon()
        self.assertEqual(({}, 0, 0, 130), (b["agenda"], b["conservar"], b["limpieza"], b["en_servidor"]))
        self.assertIn("plazo", r["aviso"])

    def test_dos_cuentas_no_comparten_carpeta_en_la_segunda_copia(self):
        uno = extras.sitio_de(self.tmp, "ana@empresa.com", "a" * 12)
        otro = extras.sitio_de(self.tmp, "ana@empresa.com", "b" * 12)
        self.assertNotEqual(uno, otro)
        self.assertEqual(uno, extras.sitio_de(self.tmp, "ana@empresa.com", "a" * 12))

    def test_la_segunda_copia_aguanta_un_original_roto_y_una_carpeta_rehecha(self):
        usb = self.con_segunda()
        self.copiar()
        espejo = usb / "ana@empresa.com"
        roto = next(self.carpeta.rglob("*.eml"))
        bueno = espejo / roto.relative_to(self.carpeta)
        antes = bueno.read_bytes()
        roto.write_bytes(b"")
        extras.espejo(self.carpeta, espejo)
        self.assertEqual(antes, bueno.read_bytes())
        # la carpeta principal se pierde y se rehace con menos correo en el servidor
        shutil.rmtree(self.carpeta)
        del self.servidor.carpetas["INBOX"][:100]
        r = app_api.hacer_copia(self.id, "x", self.api._conexion)  # avisa de que falta
        self.assertTrue(r["falta_copia"])
        bz.actualizar(self.id, ultima_correcta="")  # como al insistir
        self.copiar()
        self.assertEqual(130, len(cc.leer_indice(bueno.parent)))

    def test_lo_que_vence_por_plazo_sigue_en_la_segunda(self):
        usb = self.con_segunda()
        self.copiar()
        self.servidor.carpetas["INBOX"][0] = None
        self.copiar()
        extras.rotar(self.carpeta, 3, datetime.now() + timedelta(days=120), quitar=True)
        extras.espejo(self.carpeta, usb / "ana@empresa.com")
        local = next(self.carpeta.glob("*/carpeta.json")).parent
        self.assertEqual(129, len(cc.leer_indice(local)))
        directorio = next((usb / "ana@empresa.com").glob("*/carpeta.json")).parent
        self.assertEqual(130, len(cc.leer_indice(directorio)))

    def test_comparar_con_contrasena_mala_lo_dice(self):
        self.copiar()
        with mock.patch.object(self.api, "_sesion_en", side_effect=app_api.Aviso("Contraseña mala")):
            r = self.esperar(self.api.comparar({"servidor": "nuevo.empresa.com", "ids": [self.id],
                                                "claves": {"ana@empresa.com": "no"}}))
        self.assertEqual("Contraseña mala", r["comparados"][0]["problema"])

    def test_con_la_cuenta_cerrada_se_archiva_la_ultima_copia(self):
        self.copiar()
        with mock.patch.object(self.api, "_copia_final",
                               return_value={"estado": "fallo", "problemas": ["no existe"]}):
            r = self.esperar(self.api.archivar(self.id, 12, "x"))
        self.assertEqual(12, r["sin_copia"])
        self.assertFalse(self.buzon().get("archivado"))
        r = self.esperar(self.api.archivar(self.id, 12, "", True))
        self.assertEqual(("bien", 130), (r["estado"], r["correos"]))
        self.assertTrue(self.buzon()["archivado"])
        with self.assertRaises(app_api.Aviso):
            app_api.hacer_copia(self.id, "x", self.api._conexion)

    def test_un_ensayo_con_fallos_se_repite(self):
        self.assertTrue(extras.toca_ensayo({"ensayo": {"fallos": 2, "fecha": datetime.now().isoformat()}}))


class Bandeja(unittest.TestCase):
    def test_la_linea_del_icono(self):
        self.assertIn("sin buzones", bandeja.estado([], False))
        bien = {"ultima": {"estado": "bien"}}
        self.assertIn("todo al día", bandeja.estado([bien], False))
        mal = {"ultima": {"estado": "fallo"}}
        aparte = {"ultima": {"estado": "fallo"}, "archivado": "2026-01-01"}
        self.assertIn("1 buzón para revisar", bandeja.estado([bien, mal, aparte], False))
        self.assertIn("trabajando", bandeja.estado([mal], True))
        for linea in (bandeja.estado([mal] * 9999, False), bandeja.estado([], True)):
            self.assertLessEqual(len(linea), 63)

    def test_lo_que_se_dice_al_acabar(self):
        self.assertEqual(bandeja.resumen({"estado": "bien", "buzones": [{"estado": "bien"}]}),
                         ("Copia terminada: 1 buzón.", False))
        texto, aviso = bandeja.resumen({"estado": "problemas", "sin_clave": ["a@b.es"],
                                        "buzones": [{"estado": "bien"}]})
        self.assertTrue(aviso)
        self.assertIn("1 de 2", texto)

    def test_una_segunda_ventana_avisa_a_la_primera(self):
        nombre = "CopiaCorreo-prueba-mostrar"
        self.assertFalse(bandeja.pedir_mostrar(nombre))
        llamado = threading.Event()
        bandeja.escuchar(llamado.set, nombre)
        self.assertTrue(bandeja.pedir_mostrar(nombre))
        self.assertTrue(llamado.wait(3))


class VersionNueva(Con):
    def test_avisa_solo_si_es_posterior_calla_si_falla_y_se_puede_apagar(self):
        with mock.patch("app_api.VERSION", "1.4.1"):
            for etiqueta, esperado in (("v1.5.0", {"version": "1.5.0"}), ("v1.10.0", {"version": "1.10.0"}),
                                       ("v1.4.1", {}), ("v1.4.0", {}), ("v9<script>", {}), (None, {})):
                self.api._ultima = lambda: etiqueta
                self.assertEqual(esperado, self.api.hay_version(), etiqueta)

            def sin_red():
                raise OSError("sin internet")
            self.api._ultima = sin_red
            self.assertEqual({}, self.api.hay_version())

            self.api._ultima = lambda: self.fail("apagado no se consulta")
            self.api.preferir({"avisar_version": False})
            self.assertEqual({}, self.api.hay_version())


if __name__ == "__main__":
    unittest.main()
