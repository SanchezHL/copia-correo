"""Carga sintética del catálogo. No accede a buzones ni al NAS."""
import sqlite3
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter

from indice_local import ESQUEMA, consultar


def medir(n=100000):
    with tempfile.TemporaryDirectory() as carpeta:
        ruta = Path(carpeta) / "prueba.db"
        db = sqlite3.connect(ruta)
        db.executescript(ESQUEMA)
        db.execute("""INSERT INTO carpetas VALUES('a','["Clientes"]','')""")
        db.executemany("INSERT INTO mensajes VALUES('a',?,'',?,3000,0,0,0)",
                       ((str(k),k) for k in range(n)))
        db.executemany("INSERT INTO texto VALUES('ana','equipo',?,'contrato de alquiler','')",
                       (("cliente"+str(k),) for k in range(n)))
        db.commit()
        db.close()
        for texto in ("cliente1234", "alquiler", ""):
            tiempos = []
            for _ in range(7):
                t = perf_counter()
                r = consultar(None, {"texto":texto}, ruta)
                tiempos.append((perf_counter()-t)*1000)
            print(texto or "lista", r["total"], "mensajes", round(median(tiempos),2), "ms")


if __name__ == "__main__":
    medir()
