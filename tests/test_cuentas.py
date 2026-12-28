"""Dos cuentas con la misma dirección en servidores distintos no se mezclan."""
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import app_api
import buzones as bz
import copia_correo as cc
import test_app as base

OTRO = "mail.hostinganterior.example"


class MismaDireccion(unittest.TestCase):
    setUp = base.Aplicacion.setUp
    nuevo_servidor = base.Aplicacion.nuevo_servidor
    conectar = base.Aplicacion.conectar
    datos = base.Aplicacion.datos

    def cuentas(self):
        primera = self.api.alta(self.datos())
        segunda = self.api.alta(self.datos(servidor=OTRO))
        self.assertNotIn("error", primera)
        self.assertNotIn("error", segunda)
        return bz.buscar(primera["id"]), bz.buscar(segunda["id"])

    def test_la_misma_direccion_en_otro_servidor_es_otra_cuenta(self):
        primera, segunda = self.cuentas()
        self.assertEqual(len(bz.cargar()), 2)
        self.assertNotEqual(primera["servidor"], segunda["servidor"])

    def test_cada_una_guarda_en_su_carpeta(self):
        primera, segunda = self.cuentas()
        # la primera no se mueve: las copias que ya existen siguen en su sitio
        self.assertEqual(bz.carpeta_de(primera).name, "ana@empresa.com")
        self.assertEqual(bz.carpeta_de(segunda).name, f"ana@empresa.com ({OTRO})")

    def test_repetir_la_misma_cuenta_sigue_sin_dejarse(self):
        _, segunda = self.cuentas()
        r = self.api.alta(self.datos(servidor=segunda["servidor"].upper()))
        self.assertIn("ya está en la lista", r["error"])
        self.assertEqual(len(bz.cargar()), 2)

    def test_sin_escribir_servidor_avisa_de_como_anadir_la_otra(self):
        self.api.alta(self.datos())
        r = self.api.alta(self.datos())
        self.assertIn("escribe el servidor", r["error"])
        self.assertEqual(r["campo"], "servidor")

    def test_con_el_servidor_a_mano_no_manda_el_dominio(self):
        self.api._mx = lambda dominio: "aspmx.l.google.com"
        r = self.api.alta(self.datos(servidor=OTRO, clave="con espacios"))
        self.assertEqual("otro", bz.buscar(r["id"])["tipo"])
        self.assertEqual("google", bz.tipo_de_cuenta("ana@empresa.com", "", self.api._mx))

    def test_varias_cuentas_con_otro_servidor_anaden_otra(self):
        self.api.alta(self.datos())
        self.api.alta_varias({"lista": "ana@empresa.com x", "servidor": OTRO, "destino": self.datos()["destino"]})
        base.Aplicacion.esperar(self)
        self.assertEqual(2, len(bz.cargar()))

    def test_antes_de_recuperar_se_sabe_a_que_servidor_va(self):
        primera, segunda = self.cuentas()
        r = self.api.destino_restauracion({"carpeta": str(bz.carpeta_de(segunda)), "correo": "ana@empresa.com"})
        self.assertEqual(segunda["servidor"], r["servidor"])

    def test_cambiar_solo_el_usuario_no_vuelve_a_bajar_nada(self):
        primera, _ = self.cuentas()
        self.assertEqual({}, self.api.cambiar_servidor(primera["id"], primera["servidor"], "x", "", "otro-usuario"))
        nueva = bz.buscar(primera["id"])
        self.assertEqual("otro-usuario", nueva["usuario"])
        self.assertEqual("x", self.claves[(primera["servidor"], "otro-usuario")])

    def test_la_copia_de_una_cuenta_quitada_no_la_hereda_otro_servidor(self):
        r = self.api.alta(self.datos())
        self.api.copiar(r["id"])
        base.Aplicacion.esperar(self)
        self.api.quitar(r["id"])
        otra = self.api.alta(self.datos(servidor=OTRO))
        self.assertEqual(f"ana@empresa.com ({OTRO})", bz.carpeta_de(bz.buscar(otra["id"])).name)

    def test_si_falta_la_copia_no_se_vuelve_a_bajar_sin_avisar(self):
        ident = self.api.alta(self.datos())["id"]
        self.api.copiar(ident)
        base.Aplicacion.esperar(self)
        (bz.carpeta_de(bz.buscar(ident)) / "resumen.json").unlink()
        self.api.copiar(ident)
        self.assertTrue(base.Aplicacion.esperar(self)["falta_copia"])
        self.api.copiar(ident)  # la segunda vez se entiende que es a propósito
        self.assertEqual("bien", base.Aplicacion.esperar(self)["estado"])

    def test_sin_marca_de_enviados_se_reconoce_por_el_nombre(self):
        datos = {"nombre_imap": "INBOX.Sent", "delimitador": "."}
        usos = {"[Gmail]/Enviados": "\\sent"}
        self.assertEqual("[Gmail]/Enviados", cc.carpeta_destino(datos, list(usos), usos, "/"))

    def test_restaurar_no_adivina_entre_dos_cuentas(self):
        self.cuentas()
        origen = self.tmp / "copia-suelta" / "ana@empresa.com"
        (origen / "INBOX").mkdir(parents=True)
        self.api.mirar_copia = lambda carpeta: {"carpeta": str(carpeta)}
        r = self.api.restaurar({"carpeta": str(origen), "correo": "ana@empresa.com"})
        self.assertIn("dos cuentas", r["error"])

    def test_restaurar_desde_la_copia_de_una_usa_su_servidor(self):
        _, segunda = self.cuentas()
        self.api.mirar_copia = lambda carpeta: {"carpeta": str(carpeta)}
        elegida = self.api._cuenta_de("ana@empresa.com", "", bz.carpeta_de(segunda))
        self.assertEqual(elegida["id"], segunda["id"])

    def test_el_nombre_de_la_carpeta_no_estorba_al_abrir_la_copia(self):
        self.assertEqual(bz.correo_de_carpeta(Path(f"C:/x/ana@empresa.com ({OTRO})")), "ana@empresa.com")
        self.assertEqual(bz.correo_de_carpeta(Path("C:/x/Copia vieja")), "Copia vieja")



class Panel(unittest.TestCase):
    """Lo que la interfaz nueva pide además: ajustes del programa, semanas y etiquetas."""
    setUp = base.Aplicacion.setUp
    nuevo_servidor = base.Aplicacion.nuevo_servidor
    conectar = base.Aplicacion.conectar
    datos = base.Aplicacion.datos

    def test_arranque_solo_se_guarda_si_windows_deja(self):
        self.api._arranque = mock.Mock(side_effect=OSError)
        self.assertIn("error", self.api.preferir({"arranque": True}))
        self.assertFalse(self.api.inicio()["preferencias"]["arranque"])
        self.api._arranque = mock.Mock()
        self.assertEqual({}, self.api.preferir({"arranque": True, "tema": "oscuro"}))
        self.api._arranque.assert_called_once_with(True)
        self.assertEqual("oscuro", self.api.inicio()["preferencias"]["tema"])
        self.api.preferir({"tema": "azul"})
        self.assertEqual("azul", self.api.inicio()["preferencias"]["tema"])

    def test_preferencias_desconocidas_no_entran(self):
        self.api.preferir({"tema": "rosa", "destino": "relativa", "otra": 1})
        p = self.api.inicio()["preferencias"]
        self.assertEqual(("sistema", ""), (p["tema"], p["destino"]))
        self.assertNotIn("otra", p)

    def test_proveedor(self):
        self.assertEqual(["Thebits", "Dinahosting", "Google", "ejemplo.es"], [app_api.proveedor(s) for s in (
            "thebits-net.correoseguro.dinaserver.com", "otra.correoseguro.dinaserver.com",
            "imap.gmail.com", "mail.ejemplo.es")])

    def test_semanas_una_copia_buena_basta(self):
        hoy = date(2026, 12, 23)
        copia = lambda dia, estado: {"tipo": "copia", "fecha": dia, "estado": estado}
        semanas = app_api.por_semanas([copia("2026-12-22", "fallo"), copia("2026-12-21", "bien"),
                                       copia("2026-12-15", "fallo"), copia("2026-10-01", "bien")], hoy)
        self.assertEqual(["nada"] * 6 + ["no", "ok"], [s["estado"] for s in semanas])


if __name__ == "__main__":
    unittest.main()
