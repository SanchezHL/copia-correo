import hashlib
import json
import tempfile
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import Mock, patch

import archivo_nas as nas
import copia_correo as cc
import indice_local as idx


class Archivo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name) / "NAS"
        self.db = self.base.parent / "local.sqlite"
        nombre = "Clientes/Uno.SL"
        self.d = self.base / cc.nombre_en_disco(nombre)
        self.d.mkdir(parents=True)
        cc.escribir_json(self.d / "carpeta.json", dict(nombre_imap=nombre,delimitador="/"))
        cc.escribir_json(self.base / "resumen.json", dict(completo=True,carpetas=[
            dict(directorio=self.d.name,carpeta=nombre)]))
        m = EmailMessage()
        m["Subject"],m["From"],m["To"] = "Contrato", "ana@ejemplo.es", "david@example.org"
        m.set_content("Prórroga del alquiler")
        m.add_attachment(b"PDF",maintype="application",subtype="pdf",filename="costes.pdf")
        raw = m.as_bytes()
        (self.d/"7-1.eml").write_bytes(raw)
        self.f = dict(clave="7-1",fecha="05-Jan-2020 10:00:00 +0000",bytes=len(raw),
                      flags=r"\Flagged",sha256=hashlib.sha256(raw).hexdigest())
        cc.escribir_json(self.d/"presentes.json",["7-1"])
        (self.d/"indice.jsonl").write_text(json.dumps(self.f)+"\n")

    def test_busqueda_sin_nas(self):
        self.assertEqual(idx.actualizar(self.base,self.db),1)
        self.assertEqual(idx.actualizar(self.base,self.db),0)
        self.base.rename(self.base.parent/"fuera")
        r = idx.consultar(self.base,dict(cuerpo="prorroga",de="ana",para="david",archivo="costes",
            destacado=True,adjuntos=True,partes=["Clientes"],desde=1), self.db)
        self.assertEqual(r["total"],1)
        self.assertEqual(r["carpetas"][0]["partes"],["Clientes","Uno.SL"])
        self.assertEqual(idx.consultar(self.base,dict(maximo=1),self.db)["total"],0)

    def test_marcas_y_fallo_de_red(self):
        idx.actualizar(self.base,self.db)
        cc.escribir_json(self.d/"marcas.json",{"7-1":""})
        idx.actualizar(self.base,self.db)
        self.assertEqual(idx.consultar(self.base,dict(destacado=True),self.db)["total"],0)
        for nombre in ["indice.jsonl","presentes.json"]:
            (self.d/nombre).unlink()
        self.assertTrue(cc.verificar(self.base,True)[2])
        with self.assertRaises(OSError):
            idx.actualizar(self.base,self.db)
        self.assertEqual(idx.consultar(self.base,{},self.db)["total"],1)

    def test_migrar(self):
        nuevo = self.base.parent/"nuevo"
        nas.migrar(self.base,nuevo)
        self.assertEqual(cc.verificar(nuevo,True)[2],[])
        self.assertEqual(len(next(nas.metas(nuevo)).relative_to(nuevo).parts),3)
        self.assertTrue((self.d/"7-1.eml").exists())
        with self.assertRaises(ValueError):
            nas.migrar(self.base,nuevo)

    def test_bloqueo(self):
        with nas.escritor(self.base), self.assertRaises(OSError), nas.escritor(self.base):
            self.fail()

    def test_visor_y_cambios(self):
        with patch.object(idx, "cache", return_value=self.db):
            idx.actualizar(self.base)
            r = idx.mensaje(self.base,self.d.name,"7-1")
            self.assertEqual(r["adjuntos"],["costes.pdf"])
            (self.d/"7-1.eml").write_bytes(b"alterado")
            with self.assertRaises(ValueError):
                idx.mensaje(self.base,self.d.name,"7-1")

    def test_html(self):
        import buscar
        raw = '<p onclick="x()">Hola</p><img src="https://example.org"><iframe></iframe>'
        self.assertEqual(buscar.html_seguro(raw),"<p>Hola</p>")

    def test_colision(self):
        b = Mock()
        b.mensaje.return_value = b"otro"
        self.assertEqual(cc.faltantes_exactos(b,[("a","h",hashlib.sha256(b"este").digest())],
                                             {1:("h",4)}),["a"])

    def test_uidvalidity(self):
        equipo = cc.Equipo(Mock(validez=1))
        self.addCleanup(equipo.cerrar)
        with patch.object(equipo,"sesion",return_value=Mock(validez=2)):
            with self.assertRaises(cc.ErrorDisco):
                list(cc.descargar(equipo,"INBOX",[1],{1:dict(tamano=1)}))
