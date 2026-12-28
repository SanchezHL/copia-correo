"""Liberar espacio, contra el servidor de pruebas. Nunca un buzón real."""
import unittest

import copia_correo as cc
import liberar
import test_copia_correo as base

VIEJA, NUEVA = "05-Jan-2020 10:00:00 +0100", "05-Jan-2026 10:00:00 +0100"
CORTE = cc.instante("01-Jan-2024 00:00:00 +0100")


class Liberar(base.Pruebas):
    def setUp(self):
        super().setUp()
        self.origen = self.servidor({
            "INBOX": [(base.correo(1), "\\Seen", VIEJA), (base.correo(2), "", VIEJA),
                      (base.correo(3), "\\Flagged", VIEJA), (base.correo(4), "", NUEVA),
                      (base.correo(5), "\\Deleted", NUEVA)],
            "INBOX.Sent": [(base.correo(6), "\\Seen", VIEJA)],
        })
        self.copiar()
        self.destino = self.tmp / "a@b.c"
        self.dirs = {c["nombre"]: c["dir"] for c in liberar.inventario(self.destino)}

    def filtro(self, **mas):
        return liberar.filtro({"antes": CORTE, "carpetas": list(self.dirs.values()), **mas})

    def liberar(self, f, **mas):
        claves = liberar.elegidos(self.destino, f)
        return liberar.liberar(self.buzon(self.origen), self.destino, claves, f, **mas)

    def quedan(self, carpeta="INBOX"):
        return [n for n, m in enumerate(self.origen.carpetas[carpeta], 1) if m]

    def test_borra_solo_lo_antiguo_y_respeta_destacados(self):
        balance = self.liberar(self.filtro())
        self.assertEqual((3, 0, []), (balance["borrados"], balance["dudosos"], balance["problemas"]))
        self.assertEqual([3, 4, 5], self.quedan())  # el 5 marcado por otro programa sigue
        self.assertEqual([], self.quedan("INBOX.Sent"))
        self.assertEqual(6, len(list(self.destino.rglob("*.eml"))))
        self.assertEqual([], cc.verificar(self.destino, completa=True)[2])

    def test_todos_hay_que_pedirlo(self):
        self.assertRaises(ValueError, liberar.filtro, {"carpetas": []})
        self.assertRaises(ValueError, liberar.filtro, {"antes": None, "todos": "si"})
        self.assertEqual(5, self.liberar(self.filtro(todos=True))["borrados"])
        self.assertEqual([3], self.quedan())

    def test_un_remitente_en_blanco_no_es_cualquiera(self):
        self.assertRaises(ValueError, self.filtro, todos=True, remitente="   ")

    def test_un_remitente_enorme_no_cuelga(self):
        self.assertLessEqual(len(liberar.direccion("<" + "@" * 200_000)), 1000)

    def test_solo_leidos_y_carpetas_elegidas(self):
        f = self.filtro(solo_leidos=True, carpetas=[self.dirs["Entrada"]])
        self.assertEqual(1, self.liberar(f)["borrados"])
        self.assertEqual([2, 3, 4, 5], self.quedan())
        self.assertEqual([1], self.quedan("INBOX.Sent"))

    def test_no_borra_si_la_copia_esta_danada(self):
        claves = liberar.elegidos(self.destino, self.filtro())
        (self.destino / self.dirs["Entrada"] / "7-1.eml").write_bytes(b"roto")
        f = self.filtro()
        balance = liberar.liberar(self.buzon(self.origen), self.destino, claves, f)
        self.assertEqual((2, 1), (balance["borrados"], balance["dudosos"]))
        self.assertIn(1, self.quedan())

    def test_no_borra_si_el_servidor_tiene_otra_cosa(self):
        self.origen.carpetas["INBOX"][0] = (base.correo(99), "\\Seen", VIEJA)
        balance = self.liberar(self.filtro())
        self.assertEqual(1, balance["dudosos"])
        self.assertIn(1, self.quedan())

    def test_solo_los_de_un_remitente(self):
        def de(n, quien):
            return (f"From: {quien}\r\n".encode() if quien else b"") + base.correo(n)
        self.origen.carpetas["INBOX.Pub"] = [
            (de(10, "Ofertas <Ofertas@Tienda.es>"), "", NUEVA),
            (de(11, '"<ofertas@tienda.es>" <otro@x.es>'), "", NUEVA),  # el nombre despista
            (de(12, "ofertas@tienda.es"), "", NUEVA),
            (de(13, ""), "", NUEVA)]
        self.copiar()
        dirs = [c["dir"] for c in liberar.inventario(self.destino)]
        f = self.filtro(todos=True, carpetas=dirs, remitente=" OFERTAS@tienda.es ")
        self.assertEqual(2, self.liberar(f)["borrados"])
        self.assertEqual([2, 4], self.quedan("INBOX.Pub"))
        self.assertEqual([1, 2, 3, 4, 5], self.quedan())
        self.assertRaises(ValueError, self.filtro, remitente=["ofertas@tienda.es"])
        self.assertEqual({}, liberar.elegidos(self.destino, self.filtro(todos=True, remitente="nadie")))

    def test_marcas_de_ahora(self):
        claves = liberar.elegidos(self.destino, self.filtro())
        self.origen.carpetas["INBOX"][1] = (base.correo(2), "\\Flagged", VIEJA)
        liberar.liberar(self.buzon(self.origen), self.destino, claves, self.filtro())
        self.assertIn(2, self.quedan())

    def test_sin_uidplus_o_en_gmail_no_se_toca(self):
        for atributo, valor in (("uidplus", False), ("gmail", True)):
            setattr(self.origen, atributo, valor)
            self.assertRaises(liberar.NoSePuede, self.liberar, self.filtro())
            setattr(self.origen, atributo, not valor)
        self.assertNotIn("STORE+", self.origen.ordenes)
        self.assertEqual([1, 2, 3, 4, 5], self.quedan())

    def test_si_no_deja_borrar_desmarca(self):
        self.origen.rechaza_expunge = True
        balance = self.liberar(self.filtro())
        self.assertEqual(0, balance["borrados"])
        self.assertTrue(balance["problemas"])
        self.assertNotIn("\\Deleted", self.origen.carpetas["INBOX"][0][1])

    def test_otro_uidvalidity_no_borra(self):
        claves = liberar.elegidos(self.destino, self.filtro())
        self.origen.validez = 8
        balance = liberar.liberar(self.buzon(self.origen), self.destino, claves, self.filtro())
        self.assertEqual(0, balance["borrados"])
        self.assertEqual([1, 2, 3, 4, 5], self.quedan())

    def test_devolver_lo_liberado(self):
        self.liberar(self.filtro(todos=True, conservar_destacados=False))
        self.copiar()  # la siguiente copia ya no los ve en el servidor
        subidos, _, fallos = cc.restaurar_buzon(self.buzon(self.origen), self.destino,
                                                aviso=lambda t: None, solo_ultima=True)
        self.assertEqual((6, 0), (subidos, fallos))

    def test_otro_correo_con_el_mismo_numero_no_pisa_la_copia(self):
        self.origen.carpetas["INBOX"][0] = (base.correo(99), "", NUEVA)
        self.copiar()
        cuerpos = {p.read_bytes() for p in self.destino.rglob("*.eml")}
        self.assertTrue({base.correo(1), base.correo(99)} <= cuerpos)

    def test_mismo_numero_tamano_y_fecha_pero_otro_correo(self):
        self.origen.carpetas["INBOX"][0] = (base.correo(9), "\\Seen", VIEJA)
        self.assertEqual(1, self.liberar(self.filtro())["dudosos"])
        self.assertIn(1, self.quedan())

    def test_no_borra_si_solo_cambia_el_texto(self):
        cuerpo, flags, fecha = self.origen.carpetas["INBOX"][0]
        otro = cuerpo.replace(b"cuerpo", b"CUERPO")  # misma cabecera, tamaño y fecha
        self.assertNotEqual(cuerpo, otro)
        self.origen.carpetas["INBOX"][0] = (otro, flags, fecha)
        self.assertEqual(1, self.liberar(self.filtro())["dudosos"])
        self.assertIn(1, self.quedan())

    def test_parar_mientras_se_comprueba_no_borra(self):
        veces = []

        def parar():
            veces.append(1)
            return len(veces) > 1  # deja entrar en la carpeta y para al comprobar

        balance = self.liberar(self.filtro(carpetas=[self.dirs["Entrada"]]), parar=parar)
        self.assertEqual((0, True, 0), (balance["borrados"], balance["parado"], balance["dudosos"]))
        self.assertEqual([1, 2, 3, 4, 5], self.quedan())

    def test_restaurar_por_carpeta_y_fechas(self):
        nuevo = self.servidor({"INBOX": []})
        resultado = cc.restaurar_buzon(self.buzon(nuevo), self.destino, aviso=lambda t: None,
                                       solo={self.dirs["Entrada"]: None}, entre=(None, CORTE))
        self.assertEqual((3, 0), (resultado[0], resultado[2]))

    def test_no_borra_lo_que_no_se_vio_contado(self):
        claves = liberar.elegidos(self.destino, self.filtro())
        balance = liberar.liberar(self.buzon(self.origen), self.destino, claves, self.filtro(),
                                  vistas={})
        self.assertEqual(0, balance["borrados"])

    def test_corte_despues_de_borrar_se_cuenta_bien(self):
        real = liberar._quedan
        fallos = [OSError("corte")]

        def quedan(buzon, uids):
            if fallos:
                raise fallos.pop()
            return real(buzon, uids)

        with base.mock.patch.object(liberar, "_quedan", quedan):
            balance = self.liberar(self.filtro(carpetas=[self.dirs["Entrada"]]))
        self.assertEqual((2, False), (balance["borrados"], balance["incierto"]))
        self.assertTrue(balance["problemas"])

    def cortar(self):
        """Marca para borrar, el servidor no borra y la conexión se cae antes de desmarcar."""
        def sin_conexion(*_):
            raise OSError("corte")
        self.origen.rechaza_expunge = True
        with base.mock.patch.object(liberar, "_reabrir_para_escribir", sin_conexion):
            balance = self.liberar(self.filtro())
        self.origen.rechaza_expunge = False
        self.assertTrue(balance["incierto"])
        self.assertEqual([1, 2, 5], self.marcados())  # el 5 lo marcó el usuario

    def marcados(self):
        return [n for n, m in enumerate(self.origen.carpetas["INBOX"], 1)
                if m and "\\Deleted" in m[1]]

    def test_un_corte_a_medias_se_repara_sin_borrar_nada(self):
        self.cortar()
        self.origen.ordenes.clear()
        self.assertEqual(3, liberar.reparar(self.buzon(self.origen), self.destino))  # dos y uno
        self.assertEqual([1], self.quedan("INBOX.Sent"))
        self.assertNotIn("\\Deleted", self.origen.carpetas["INBOX.Sent"][0][1])
        self.assertEqual([5], self.marcados())  # la marca que puso el usuario no se toca
        self.assertEqual([1, 2, 3, 4, 5], self.quedan())
        self.assertIn("STORE-", self.origen.ordenes)
        self.assertNotIn("STORE+", self.origen.ordenes)
        self.assertNotIn("EXPUNGE", self.origen.ordenes)

    def test_reparado_una_vez_no_vuelve_a_preguntar_y_conserva_el_lote(self):
        self.cortar()
        lotes = liberar.liberados(self.destino / self.dirs["Entrada"])
        liberar.reparar(self.buzon(self.origen), self.destino)
        self.assertEqual(lotes, liberar.liberados(self.destino / self.dirs["Entrada"]))
        self.origen.ordenes.clear()
        self.assertEqual(0, liberar.reparar(self.buzon(self.origen), self.destino))
        self.assertEqual([], self.origen.ordenes)

    def test_sin_nada_pendiente_no_pregunta_nada(self):
        buzon = self.buzon(self.origen)
        self.origen.ordenes.clear()
        liberar.reparar(buzon, self.destino)
        self.assertEqual([], self.origen.ordenes)

    def test_carpeta_renumerada_no_se_desmarca(self):
        self.cortar()
        self.origen.validez = 8
        self.assertEqual(0, liberar.reparar(self.buzon(self.origen), self.destino))
        self.assertEqual([1, 2, 5], self.marcados())

    def test_contador_de_lo_que_solo_esta_en_la_copia(self):
        import app_api
        self.liberar(self.filtro(todos=True, conservar_destacados=False))
        self.copiar()
        self.assertEqual(6, app_api.solo_en_la_copia(self.destino))
        cc.restaurar_buzon(self.buzon(self.origen), self.destino, aviso=lambda t: None,
                           solo_ultima=True)
        self.copiar()
        self.assertEqual(0, app_api.solo_en_la_copia(self.destino))

    def test_historial(self):
        import os
        import historial
        with base.mock.patch.dict(os.environ, {"COPIA_CORREO_DATOS": str(self.tmp / "datos")}):
            historial.anotar("abc", "copia", estado="bien", correos=3)
            historial.anotar("abc", "liberar", estado="bien", borrados=1)
            self.assertEqual(["liberar", "copia"], [s["tipo"] for s in historial.leer("abc")])
            historial.olvidar("abc")
            self.assertEqual([], historial.leer("abc"))


    def test_lo_cambiado_mientras_se_borra_se_queda(self):
        self.origen.condstore = True
        self.origen.tocados = {2}  # otro lo marca entre la comprobación y el borrado
        buzon = self.buzon(self.origen)
        entrada = self.filtro(carpetas=[self.dirs["Entrada"]])
        balance = liberar.liberar(buzon, self.destino, liberar.elegidos(self.destino, entrada), entrada)
        self.assertIn("CONDICIONAL", self.origen.ordenes)
        self.assertEqual((1, 1, []), (balance["borrados"], balance["dudosos"], balance["problemas"]))
        self.assertEqual([2, 3, 4, 5], self.quedan())


for nombre in [n for n in dir(base.Pruebas) if n.startswith("test_")]:
    setattr(Liberar, nombre, None)  # las de la base ya se pasan en su archivo
del nombre

if __name__ == "__main__":
    unittest.main()
