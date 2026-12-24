"""Estructura del archivo compartido. Las rutas públicas son relativas y usan /."""
import json
import os
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path


def segmentos(datos):
    from copia_correo import utf7_imap
    nombre, sep = datos["nombre_imap"], datos.get("delimitador")
    return [utf7_imap(p) for p in (nombre.split(sep) if sep else [nombre])]


def directorio(nombre, sep):
    from copia_correo import nombre_en_disco
    partes = nombre.split(sep) if sep else [nombre]
    return "/".join(nombre_en_disco(p) for p in partes)


def ruta(base, nombre, sep):
    from copia_correo import nombre_en_disco
    antigua = nombre_en_disco(nombre)
    # No dividir entre dos rutas los incrementos de un archivo anterior.
    return antigua if (base / antigua / "carpeta.json").is_file() else directorio(nombre, sep)


def metas(base):
    base = Path(base)
    if not base.is_dir():
        return
    def fallo(error):
        raise error
    for raiz, dirs, files in os.walk(base, onerror=fallo):
        sitio = Path(raiz)
        dirs[:] = [d for d in dirs if not (sitio / d).is_symlink()
                   and not (sitio / d).is_junction() and not (sitio / d / "resumen.json").is_file()]
        if "carpeta.json" in files and sitio != base:
            yield sitio / "carpeta.json"


@contextmanager
def escritor(base):
    """Bloqueo de byte compartido por los clientes SMB. Al cerrar se libera."""
    base.mkdir(parents=True, exist_ok=True)
    with (base / ".archivo.lock").open("a+b") as f:
        f.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise OSError("Archivo ocupado o bloqueo de red no disponible") from exc
        yield


def migrar(origen, destino):
    import copia_correo as cc
    origen, destino = origen.resolve(), destino.resolve()
    if destino.exists() or destino.is_relative_to(origen):
        raise ValueError("Elige una carpeta nueva fuera del archivo")
    with escritor(origen), tempfile.TemporaryDirectory(dir=destino.parent) as tmp:
        if cc.verificar(origen, True)[2]:
            raise ValueError("Repara la copia antes de migrar")
        nuevo = Path(tmp) / "archivo"
        nuevo.mkdir()
        resumen = json.loads((origen / "resumen.json").read_text("utf8"))
        rutas = {}
        for meta in metas(origen):
            datos = json.loads(meta.read_text("utf8"))
            rel = directorio(datos["nombre_imap"], datos.get("delimitador"))
            if rel in rutas.values():
                raise ValueError("Dos carpetas comparten destino")
            rutas[meta.parent.relative_to(origen).as_posix()] = rel
            (nuevo / rel).mkdir(parents=True, exist_ok=True)
            for p in meta.parent.iterdir():
                if p.is_file():
                    shutil.copy2(p, nuevo / rel / p.name)
        for p in origen.iterdir():
            if p.is_file() and p.suffix != ".lock":
                shutil.copy2(p, nuevo / p.name)
            elif p.is_dir() and p.name not in {d.split("/")[0] for d in rutas}:
                shutil.copytree(p, nuevo / p.name)
        for fila in resumen["carpetas"]:
            if "directorio" in fila:
                fila["directorio"] = rutas[fila["directorio"]]
        cc.escribir_json(nuevo / "resumen.json", resumen)
        if not rutas or cc.verificar(nuevo, True) != cc.verificar(origen, True):
            raise ValueError("Verificación de destino fallida")
        nuevo.rename(destino)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Migrar una copia a un árbol nuevo")
    parser.add_argument("origen", type=Path)
    parser.add_argument("destino", type=Path)
    args = parser.parse_args()
    migrar(args.origen, args.destino)
