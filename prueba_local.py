"""Visor de prueba sin cuentas IMAP. Usa el motor real y un directorio temporal."""
import json
import tempfile
from pathlib import Path
from email.message import EmailMessage
from email.utils import format_datetime
from datetime import datetime, timedelta, timezone

import indice_local
import copia_correo as cc

EJEMPLOS = [
    ("Clientes/Alameda", "Ana López", "Contrato de mantenimiento", "Adjunto el contrato actualizado. La renovación está prevista para el 15 de enero.", "contrato.txt"),
    ("Clientes/Alameda/Facturas", "Ana López", "Factura de diciembre", "La factura incluye los trabajos de mantenimiento del último trimestre.", "factura.csv"),
    ("Clientes/Norte", "Marcos Gil", "Reunión de seguimiento", "Nos vemos el jueves a las diez para revisar el presupuesto.", ""),
    ("Proveedores/Oficina", "Lucía Rey", "Pedido de material", "El pedido de papel y carpetas llegará el lunes.", "pedido.txt"),
    ("Proveedores/Red", "Andrés Soto", "Revisión del NAS", "La copia de seguridad ha finalizado correctamente.", ""),
    ("Equipo", "Sara Vidal", "Calendario de vacaciones", "El calendario del próximo año ya está disponible.", ""),
    ("Equipo/Proyectos", "Leo Pérez", "Plan de enero", "Revisaremos la migración del archivo con todo el equipo.", "plan.txt"),
    ("Equipo/Proyectos", "Irene Sanz", "Presupuesto aprobado", "Podemos empezar la primera fase del proyecto.", ""),
]


def preparar(base):
    for i, (nombre, de, asunto, texto, archivo) in enumerate(EJEMPLOS, 1):
        m = EmailMessage()
        m["From"] = f"{de} <persona{i}@example.org>"
        m["To"] = "Pruebas <demo@example.org>"
        m["Subject"] = asunto
        fecha = datetime(2026, 12, 24, 10, tzinfo=timezone.utc) - timedelta(days=i)
        m["Date"] = format_datetime(fecha)
        m.set_content("Hola,\n\n"+texto+"\n\n"+de)
        if archivo:
            m.add_attachment(b"Ejemplo de prueba.\n", maintype="text", subtype="plain", filename=archivo)
        d = base / nombre
        d.mkdir(parents=True, exist_ok=True)
        raw = m.as_bytes()
        k = f"1-{i}"
        (d / (k+".eml")).write_bytes(raw)
        import hashlib
        f = dict(clave=k, fecha=cc.imaplib.Time2Internaldate(fecha.timestamp()).strip('"'),
                 flags=r"\Flagged" if i in (1, 5) else "", bytes=len(raw),
                 sha256=hashlib.sha256(raw).hexdigest())
        with (d/"indice.jsonl").open("a", encoding="utf8") as out:
            out.write(json.dumps(f)+"\n")
        cc.escribir_json(d/"carpeta.json", dict(nombre_imap=nombre, delimitador="/"))
        cc.escribir_json(d/"presentes.json", [] if i==8 else list(cc.leer_indice(d)))


class Demo:
    def __init__(self, base):
        self._base = base
        self._db = base.parent / "indice.sqlite"

    def consultar_indice(self, carpeta, filtros):
        return indice_local.consultar(self._base, filtros, self._db)

    def actualizar_indice(self, carpeta):
        return {"nuevos": indice_local.actualizar(self._base, self._db)}

    def progreso_indice(self):
        return 0

    def ver_indexado(self, datos):
        import buscar
        return buscar.leer(self._base, datos["dir"], datos["clave"])


if __name__ == "__main__":
    import webview
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)/"muestra"
        preparar(base)
        demo = Demo(base)
        demo.actualizar_indice("")
        ventana = webview.create_window("Prueba local · Archivo", str(Path(__file__).parent.resolve()/"ui"/"prueba.html"),
                                       width=1180, height=780)
        ventana.expose(demo.consultar_indice, demo.actualizar_indice, demo.progreso_indice, demo.ver_indexado)
        webview.start(gui="edgechromium")
