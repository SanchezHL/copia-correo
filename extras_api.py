"""Las funciones de la 1.3.0 que pide la pantalla, y lo que se hace tras cada copia."""
import archivo_nas as nas
import imaplib
import json
import os
import re
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import almacen
import buzones as bz
import copia_correo as cc
import dav
import extras
import historial
import pdf
from registro import log

MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre")
ERRORES = (OSError, RuntimeError, imaplib.IMAP4.error, EOFError)


def larga(ruta):
    ruta = os.path.abspath(ruta)
    if ruta.startswith("\\\\?\\"):
        return Path(ruta)
    return Path("\\\\?\\UNC\\" + ruta[2:] if ruta.startswith("\\\\") else "\\\\?\\" + ruta)


def lo_copiado(carpeta):
    """Las subcarpetas que puso el programa dentro de una copia."""
    if not carpeta.is_dir():
        return []
    return [s for s in carpeta.iterdir()
            if s.is_dir() and (s.name == dav.CARPETA or (s / "carpeta.json").is_file())]


def borrar_lo_copiado(carpeta):
    """carpeta.json y resumen.json se borran los últimos: si algo está en uso y
    falla a medias, se puede volver a intentar."""
    for sitio in lo_copiado(carpeta):
        for dentro in sitio.iterdir():
            if dentro.name != "carpeta.json":
                shutil.rmtree(dentro) if dentro.is_dir() else dentro.unlink()
        shutil.rmtree(sitio)
    (carpeta / "resumen.json").unlink(missing_ok=True)
    if carpeta.is_dir() and not any(carpeta.iterdir()):
        carpeta.rmdir()


def seccion_de(buzon):
    """La «empresa» de la 1.2 pasa a ser la sección."""
    return str(buzon.get("seccion", buzon.get("empresa", "")))


def secciones_de(lista):
    """La sección de cada buzón. La elegida a mano manda (también «ninguna»); si no hay
    y los buzones son de varios dominios, cada uno va a la de su dominio."""
    dominio = lambda b: str(b.get("correo", "")).rpartition("@")[2].lower()
    varios = len({dominio(b) for b in lista if not b.get("archivado")}) > 1
    return {b["id"]: seccion_de(b) if "seccion" in b or b.get("empresa")
            else dominio(b)[:40] if varios else "" for b in lista}


def etiquetas_de(buzon):
    if "etiquetas" in buzon:
        return [str(e) for e in buzon["etiquetas"]]
    return [buzon["etiqueta"]] if buzon.get("etiqueta") else []


def limpias(nombres):
    """Sin repetidas, recortadas y no más de ocho."""
    salida = {}
    for n in nombres if isinstance(nombres, list) else []:
        n = " ".join(str(n).split())[:24]
        if n:
            salida.setdefault(n.casefold(), n)
    return list(salida.values())[:8]


def segunda_copia(ident, carpeta, parar=None):
    """Recomendada, nunca obligatoria: si falla, se anota y la copia sigue bien."""
    destino = bz.preferencias()["segunda"]
    if not destino:
        return
    previa = (bz.buscar(ident) or {}).get("copia2") or {}
    ahora = datetime.now().isoformat(timespec="seconds")
    try:
        if not os.path.isdir(destino):
            raise FileNotFoundError(destino)
        extras.espejo(carpeta, extras.sitio_de(larga(destino), carpeta.name, ident), parar)
        estado = {"fecha": ahora, "error": ""}
    except cc.Cancelado:
        estado = {**previa, "error": "Se paró antes de terminar."}
    except FileNotFoundError:
        estado = {**previa, "error": "El disco o la carpeta no está conectado."}
    except (OSError, ValueError):
        log.exception("segunda copia")
        estado = {**previa, "error": "No se ha podido escribir: comprueba el sitio y los permisos."}
    bz.actualizar(ident, copia2=estado)


def apuntar_vencidos(ident, carpeta, meses):
    cuantos, octetos = extras.rotar(carpeta, meses)
    bz.actualizar(ident, por_vencer={"correos": cuantos, "bytes": octetos} if cuantos else None)


def cambio_del_buzon(buzon, resumen):
    """Solo con la copia completa: si no, los números no dicen nada."""
    ahora = sum(f["en_servidor"] for f in resumen["carpetas"])
    # en Gmail un correo cuenta en cada etiqueta: solo las caídas grandes dicen algo
    aviso = extras.cambio_raro(buzon.get("en_servidor"), ahora, buzon["tipo"] == "google")
    if aviso and ahora > buzon.get("en_servidor", 0):
        desde = str(buzon.get("ultima_correcta") or "")
        if any(s["tipo"] == "restauracion" and str(s.get("fecha", "")) > desde
               for s in historial.leer(buzon["id"])):
            aviso = None  # los ha puesto el propio programa
    cambios = {"en_servidor": ahora}
    if aviso:
        cambios["alerta"] = {"texto": aviso, "fecha": datetime.now().isoformat(timespec="seconds")}
    bz.actualizar(buzon["id"], **cambios)


def tras_copia(buzon, carpeta, resumen, bien, progreso=None, parar=None):
    """Avisos, plazo de conservación, segunda copia y ensayo. Buzon: como estaba antes."""
    ident = buzon["id"]
    try:
        if resumen["completo"]:
            cambio_del_buzon(buzon, resumen)
        if progreso:
            progreso({"comprobando": False, "segunda": bool(bz.preferencias()["segunda"])})
        segunda_copia(ident, carpeta, parar)  # antes del plazo: así ya está allí
        if progreso:
            progreso({"segunda": False})
        ahora = bz.buscar(ident) or {}
        if bien:
            apuntar_vencidos(ident, carpeta, ahora.get("conservar", 0))
        if bien and extras.toca_ensayo(ahora):
            bz.actualizar(ident, ensayo=extras.ensayo(carpeta))
    except (OSError, ValueError, KeyError, TypeError, cc.ErrorDisco):
        log.exception("tras la copia")


class Extras:
    """Parte de app_api.Api: usa sus claves, su ventana y su forma de lanzar trabajos."""

    def _de(self, ident):
        buzon = bz.buscar(ident)
        if not buzon:
            return None, None
        return buzon, larga(bz.carpeta_de(buzon))

    # --- secciones y etiquetas -------------------------------------------------
    def ordenar(self, datos):
        """Las secciones en su orden y los buzones en el suyo, de una vez."""
        secciones = [" ".join(str(s).split())[:40] for s in datos.get("secciones") or []]
        secciones = list(dict.fromkeys(s for s in secciones if s))[:60]
        puestos = {str(b.get("id")): (n, " ".join(str(b.get("seccion", "")).split())[:40])
                   for n, b in enumerate(datos.get("buzones") or [])}
        with bz.cambiando():
            lista = bz.cargar()
            solas = secciones_de(lista)
            for b in lista:
                if b["id"] in puestos:
                    b["orden"], seccion = puestos[b["id"]]
                    # la que sale sola no se apunta: así sigue siendo automática
                    if seccion != solas[b["id"]] or "seccion" in b:
                        b["seccion"] = seccion
                    if seccion and seccion not in secciones:
                        secciones.append(seccion)
            bz.guardar(lista)
        antes = bz.preferencias()
        a_mano = {b["seccion"] for b in lista if b.get("seccion")}
        a_mano |= set(antes["secciones"]) - set(antes["secciones_solas"])
        solas = set(antes["secciones_solas"]) | (set(solas.values()) - a_mano)
        bz.preferir(secciones=secciones, secciones_solas=[s for s in secciones if s in solas])
        return {}

    def etiquetar(self, ident, datos):
        """Nombres para reconocer el buzón; no cambian nada de la cuenta."""
        if not bz.buscar(ident):
            return {"error": "Ese buzón ya no está."}
        cambios = {}
        if "etiquetas" in datos:
            cambios["etiquetas"] = limpias(datos["etiquetas"])
        if "seccion" in datos:
            cambios["seccion"] = " ".join(str(datos["seccion"]).split())[:40]
            secciones = bz.preferencias()["secciones"]
            if cambios["seccion"] and cambios["seccion"] not in secciones:
                bz.preferir(secciones=secciones + [cambios["seccion"]])
        bz.actualizar(ident, **cambios)
        return {}

    def etiquetar_varios(self, ids, nombre):
        with bz.cambiando():
            lista = bz.cargar()
            for b in lista:
                if b["id"] in ids:
                    b["etiquetas"] = limpias(etiquetas_de(b) + [str(nombre)])
            bz.guardar(lista)
        return {}

    def color_etiqueta(self, nombre, color):
        colores = bz.preferencias()["colores"]
        if color in range(6):
            bz.preferir(colores={**colores, str(nombre)[:24]: color})
        return {}

    # --- segunda copia ---------------------------------------------------------
    def elegir_segunda(self):
        elegida = self.elegir_carpeta(bz.preferencias()["segunda"] or "")
        if not elegida:
            return {}
        principales = {str(bz.carpeta_de(b).parent) for b in bz.cargar()}
        principales.add(bz.preferencias()["destino"] or bz.destino_por_defecto())
        if any(extras.dentro(elegida, p) or extras.dentro(p, elegida) for p in principales):
            return {"error": "Elige una carpeta fuera de la de las copias: mejor otro disco."}
        bz.preferir(segunda=elegida)
        mismo = {os.path.splitdrive(os.path.abspath(p))[0].lower() for p in principales}
        aviso = ("Está en el mismo disco: si se rompe, se pierden las dos."
                 if os.path.splitdrive(elegida)[0].lower() in mismo else "")
        return {"carpeta": elegida, "aviso": aviso}

    def quitar_segunda(self):
        bz.preferir(segunda="")
        return {}

    def segunda_ahora(self):
        """Pone al día la segunda copia de todos, sin conectarse al correo."""
        if not bz.preferencias()["segunda"]:
            return {"error": "Elige primero dónde va la segunda copia."}
        lista = [b for b in bz.cargar() if (bz.carpeta_de(b) / "resumen.json").is_file()]

        def funcion(progreso, parar):
            hechos = []
            for n, b in enumerate(lista, 1):
                if parar():
                    break
                progreso({"correo": f"{b['correo']} ({n} de {len(lista)})", "segunda": True})
                try:
                    with bz.bloqueo(b["id"]):
                        segunda_copia(b["id"], larga(bz.carpeta_de(b)), parar)
                    problema = ((bz.buscar(b["id"]) or {}).get("copia2") or {}).get("error", "")
                except bz.Ocupado:
                    problema = "Se estaba copiando."
                hechos.append({"id": b["id"], "correo": b["correo"], "problema": problema,
                               "estado": "problemas" if problema else "bien"})
            bien = len(hechos) == len(lista) and all(h["estado"] == "bien" for h in hechos)
            return {"estado": "cancelada" if parar() else "bien" if bien else "problemas",
                    "buzones": hechos, "sin_clave": []}

        return self._lanzar({"tipo": "segunda", "correo": ""}, funcion)

    # --- ensayo, avisos y plazo ------------------------------------------------
    def ensayar(self, ident):
        buzon, carpeta = self._de(ident)
        if not buzon or not carpeta.is_dir():
            return {"error": "No encontramos la carpeta de la copia."}
        try:
            with bz.bloqueo(ident):
                resultado = extras.ensayo(carpeta)
        except bz.Ocupado:
            return {"error": "Espera a que termine la copia."}
        except OSError:
            return {"error": "No se ha podido leer la copia."}
        if not resultado["revisados"]:
            return {"error": "Todavía no hay correos en la copia."}
        bz.actualizar(ident, ensayo=resultado)
        return resultado

    def aviso_visto(self, ident):
        bz.actualizar(ident, alerta=None)
        return {}

    def conservar(self, ident, meses, confirmado=False):
        """Cuánto se guarda de lo que ya no está en el servidor."""
        buzon, carpeta = self._de(ident)
        if not buzon or meses not in extras.PLAZOS:
            return {"error": "Ese plazo no vale."}
        if meses and not confirmado:
            try:
                cuantos, octetos = extras.rotar(carpeta, meses)
            except OSError:
                return {"error": "No se ha podido leer la copia."}
            return {"confirmar": {"correos": cuantos, "bytes": octetos}}
        bz.actualizar(ident, conservar=meses)
        try:
            apuntar_vencidos(ident, carpeta, meses)
        except (OSError, cc.ErrorDisco):
            log.warning("no se ha podido contar lo vencido", exc_info=True)
        return {}

    def quitar_vencidos(self, ident, tambien_segunda=False):
        """Borra lo que pasó del plazo. Solo a mano y con la pantalla preguntando."""
        buzon, carpeta = self._de(ident)
        if not buzon or not buzon.get("conservar"):
            return {"error": "Este buzón no tiene plazo."}
        if buzon.get("alerta"):
            return {"error": "Revisa antes el aviso de este buzón."}
        segunda = None
        if tambien_segunda:
            destino = bz.preferencias()["segunda"]
            if not destino or not os.path.isdir(destino):
                return {"error": "La segunda copia no está conectada."}
        try:
            with bz.bloqueo(ident), nas.escritor(carpeta):
                if tambien_segunda:
                    segunda = extras.sitio_de(larga(destino), carpeta.name, ident)
                cuantos, octetos = extras.rotar(carpeta, buzon["conservar"], quitar=True,
                                                segunda=segunda)
                bz.actualizar(ident, por_vencer=None)
        except bz.Ocupado:
            return {"error": "Espera a que termine la copia."}
        except (OSError, cc.ErrorDisco):
            log.exception("quitar vencidos")
            return {"error": "No se han podido borrar todos. Comprueba el disco."}
        historial.anotar(ident, "borrado_copia", estado="bien", borrados=cuantos, bytes=octetos)
        return {"borrados": cuantos}

    def renombrar(self, ident, nombre):
        """Un nombre para reconocer el buzón; la cuenta y la carpeta no cambian."""
        if not bz.buscar(ident):
            return {"error": "Ese buzón ya no está."}
        bz.actualizar(ident, nombre=" ".join(str(nombre).split())[:40])
        return {}

    def borrar_copia(self, ident):
        """Borra de este ordenador toda la copia de un buzón. La pantalla exige mantener
        pulsado. Solo se toca lo que puso el programa; la segunda copia se queda."""
        buzon, carpeta = self._de(ident)
        if not buzon:
            return {"error": "Ese buzón ya no está."}
        if not ((carpeta / "resumen.json").is_file() or lo_copiado(carpeta)):
            return {"error": "No encontramos la carpeta de la copia."}
        if any(b["id"] != ident and larga(bz.carpeta_de(b)) == carpeta for b in bz.cargar()):
            return {"error": "Otro buzón usa la misma carpeta: quítalo antes."}
        try:
            with bz.bloqueo(ident):
                # primero se deja de copiar: si no, la tarea la volvería a bajar
                self._programar(ident, "no", "")
                bz.actualizar(ident, repetir="no", limpieza=0)
                borrar_lo_copiado(carpeta)
                bz.actualizar(ident, ultima=None, ultima_correcta="", correos_correctos=0,
                              bytes_correctos=0, contactos=None, citas=None, liberados=0,
                              ensayo=None, alerta=None, por_vencer=None, en_servidor=None)
        except bz.Ocupado:
            return {"error": "Espera a que termine la copia."}
        except (OSError, RuntimeError):
            log.exception("borrar copia")
            return {"error": "No se ha podido borrar todo. Cierra lo que esté usando la carpeta."}
        historial.anotar(ident, "borrado_copia", estado="bien", todo=True)
        return {}

    # --- sitio y mudanza --------------------------------------------------------
    def _por_mover(self, destino, ident=None):
        """Los buzones con copia que no están ya en destino."""
        destino = os.path.normcase(os.path.abspath(destino))
        return [b for b in bz.cargar()
                if (ident is None or b["id"] == ident)
                and (bz.carpeta_de(b) / "resumen.json").is_file()
                and os.path.normcase(os.path.abspath(bz.carpeta_de(b).parent)) != destino]

    def que_mover(self, destino):
        lista = self._por_mover(str(destino))
        return {"buzones": len(lista), "bytes": sum(extras.pesa(larga(bz.carpeta_de(b))) for b in lista)}

    def mover_copias(self, destino, ident=None):
        """Lleva las copias (todas o una) a otra carpeta. Cada original se quita
        solo cuando la nueva está entera."""
        destino = str(destino)
        if not os.path.isabs(destino):
            return {"error": "Elige una carpeta."}
        segunda = bz.preferencias()["segunda"]
        if segunda and (extras.dentro(destino, segunda) or extras.dentro(segunda, destino)):
            return {"error": "Esa carpeta es la de la segunda copia: elige otra."}
        lista = self._por_mover(destino, ident)
        nuevas = {os.path.normcase(os.path.abspath(os.path.join(destino, bz.carpeta_de(b).name)))
                  for b in lista}
        movidos = {b["id"] for b in lista}
        if any(os.path.normcase(os.path.abspath(bz.carpeta_de(b))) in nuevas
               for b in bz.cargar() if b["id"] not in movidos):
            return {"error": "Allí ya guarda su copia otro buzón: elige otra carpeta."}
        # los que tenían copia y ahora no se ve (disco sin conectar) se dicen al final
        sin_ver = [b for b in bz.cargar() if ident in (None, b["id"]) and b.get("ultima_correcta")
                   and not (larga(bz.carpeta_de(b)) / "resumen.json").is_file()]
        if any(extras.dentro(destino, bz.carpeta_de(b)) for b in bz.cargar()):
            return {"error": "Esa carpeta está dentro de una copia: elige otra."}
        if ident is None:
            bz.preferir(destino=destino)  # las copias nuevas, también
        if not lista and not sin_ver:
            return {"error": "No hay ninguna copia que mover."}

        def funcion(progreso, parar):
            hechos = []
            for b in lista:
                if parar():
                    break
                progreso({"correo": b["correo"], "hechos": 0, "total": 0})
                origen = larga(bz.carpeta_de(b))
                problema = ""
                try:
                    with bz.bloqueo(b["id"]):
                        entera = extras.mudar(
                            origen, larga(destino) / origen.name,
                            lambda: bz.actualizar(b["id"], destino=destino), parar,
                            lambda n, total: progreso({"hechos": n, "total": total}))
                    if not entera:
                        problema = "Movida, pero queda algo en la carpeta antigua: puedes borrarlo."
                except bz.Ocupado:
                    problema = "Se estaba copiando: no se ha movido."
                except cc.Cancelado:
                    break
                except ValueError as e:
                    problema = f"No se ha movido. {e}"
                except (OSError, cc.ErrorDisco):
                    log.exception("mover")
                    problema = "No se ha movido: no se puede leer o escribir. Sigue donde estaba."
                hechos.append({"id": b["id"], "correo": b["correo"], "problema": problema,
                               "estado": "problemas" if problema else "bien"})
            hechos += [{"id": b["id"], "correo": b["correo"], "estado": "problemas",
                        "problema": "No se ha movido: no vemos su copia. ¿Está conectado el disco?"}
                       for b in sin_ver]
            bien = len(hechos) == len(lista) + len(sin_ver) and all(h["estado"] == "bien" for h in hechos)
            return {"estado": "cancelada" if parar() else "bien" if bien else "problemas",
                    "buzones": hechos, "sin_clave": []}

        return self._lanzar({"tipo": "mover", "correo": ""}, funcion)

    def espacio(self):
        """Lo que ocupan las copias en cada disco, contado archivo a archivo."""
        discos = {}

        def disco(ruta):
            nombre = os.path.splitdrive(os.path.abspath(ruta))[0].upper()
            if nombre not in discos:
                try:
                    uso = shutil.disk_usage(nombre + os.sep)
                    total, libre = uso.total, uso.free
                except OSError:
                    total = libre = None
                discos[nombre] = {"nombre": nombre, "total": total, "libre": libre,
                                  "copias": 0, "segunda": 0, "buzones": []}
            return discos[nombre]

        for b in bz.cargar():
            carpeta = bz.carpeta_de(b)
            if not carpeta.is_dir():
                continue
            ocupa = extras.pesa(larga(carpeta))
            d = disco(carpeta)
            d["copias"] += ocupa
            d["buzones"].append({"id": b["id"], "correo": b.get("nombre") or b["correo"], "bytes": ocupa})
        segunda = bz.preferencias()["segunda"]
        if segunda and os.path.isdir(segunda):
            # solo las carpetas que puso el programa
            disco(segunda)["segunda"] = sum(extras.pesa(c) for c in larga(segunda).iterdir()
                                            if (c / ".buzon").is_file())
        for d in discos.values():
            d["buzones"].sort(key=lambda x: -x["bytes"])
        return {"discos": list(discos.values())}

    # --- informe ---------------------------------------------------------------
    def informe(self, datos):
        """PDF del mes para una sección (o para todos), y se abre."""
        seccion, mes = str(datos.get("seccion", "")), str(datos.get("mes", ""))
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", mes):
            return {"error": "Ese mes no vale."}
        todos = bz.cargar()
        suya = secciones_de(todos)
        lista = [b for b in todos if not seccion or suya[b["id"]] == seccion]
        if not lista:
            return {"error": "No hay buzones en esa sección."}
        carpeta = str(datos.get("carpeta") or "") or self.elegir_carpeta("")
        if not carpeta:
            return {}
        filas, notas = [], []
        for b in lista:
            sucesos = [s for s in historial.leer(b["id"])
                       if s["tipo"] == "copia" and str(s.get("fecha", "")).startswith(mes)]
            bien = sum(s.get("estado") == "bien" for s in sucesos)
            ultima = str(b.get("ultima_correcta") or "")[:10]
            mal = (b.get("alerta") or (b.get("ensayo") or {}).get("fallos") or bz.atrasado(b)
                   or (b.get("ultima") or {}).get("estado") != "bien"
                   or not (bz.carpeta_de(b) / "resumen.json").is_file())
            estado = ("Archivado" if b.get("archivado") else "Sin copia" if not ultima
                      else "Por revisar" if mal else "A salvo")
            correos = b.get("correos_correctos")
            if correos is not None:
                correos += b.get("liberados") or 0
            filas.append((b["correo"], estado, "/".join(ultima.split("-")[::-1]) if ultima else "—",
                          "—" if correos is None else correos, bien, len(sucesos) - bien))
            ensayo = b.get("ensayo") or {}
            if ensayo:
                notas.append(f"{b['correo']}: ensayo de recuperación del "
                             f"{'/'.join(ensayo['fecha'][:10].split('-')[::-1])}, "
                             f"{ensayo['revisados']} correos abiertos, {ensayo['fallos']} con fallo.")
            if b.get("alerta"):
                notas.append(f"{b['correo']}: {b['alerta']['texto']}")
        doc = pdf.Documento()
        doc.banda(f"Informe de {MESES[int(mes[5:]) - 1]} de {mes[:4]}",
                  f"{seccion or 'Todos los buzones'} · generado el {datetime.now():%d/%m/%Y a las %H:%M}")
        total = sum(f[3] for f in filas if isinstance(f[3], int))
        doc.tarjetas([(len(filas), "buzones"), (sum(f[1] == "A salvo" for f in filas), "a salvo"),
                      (sum(f[1] == "Por revisar" for f in filas), "por revisar"),
                      (f"{total:,}".replace(",", "."), "correos guardados")])
        doc.tabla(("Buzón", "Estado", "Última copia", "Correos", "Bien", "Fallidas"),
                  (195, 85, 85, 60, 40, 40), filas)
        if notas:
            doc.linea("Comprobaciones y avisos", 12, True, pdf.AZUL)
            for nota in notas:
                doc.linea(nota, 9)
        doc.salto(10)
        doc.linea("«A salvo» significa que la última copia se completó y se verificó. El estado es "
                  "el del día en que se genera el informe.", 8, False, pdf.GRIS)
        nombre = extras.nombre_seguro(f"Informe {seccion or 'todos'} {mes}.pdf")
        try:
            ruta = extras.sin_pisar(Path(carpeta) / nombre)
            ruta.write_bytes(doc.datos())
        except OSError:
            return {"error": "No se ha podido guardar el informe en esa carpeta."}
        self._abrir(ruta)
        return {"archivo": str(ruta)}

    def _abrir(self, ruta):
        try:
            os.startfile(ruta)
        except OSError:
            log.warning("no se puede abrir", exc_info=True)

    # --- buzones que se van ----------------------------------------------------
    def archivar(self, ident, meses, clave="", sin_copia=False):
        """Copia final, comprobación completa y fuera de la rotación. Con la cuenta
        ya cerrada, sin_copia archiva la última copia, comprobada igual."""
        buzon, carpeta = self._de(ident)
        if not buzon:
            return {"error": "Ese buzón ya no está."}
        if meses not in (0, 6, 12, 24, 60):
            return {"error": "Ese plazo no vale."}
        if sin_copia and not (buzon.get("ultima_correcta") and carpeta.is_dir()):
            return {"error": "No hay ninguna copia completa que archivar."}
        clave = "" if sin_copia else str(clave) or self._clave_de(buzon)
        if not clave and not sin_copia:
            return {"falta_clave": True}

        def funcion(progreso, parar):
            try:
                resultado = ({"estado": "bien", "problemas": []} if sin_copia
                             else self._copia_final(ident, clave, progreso, parar))
            except Exception as error:  # los avisos de app_api ya vienen redactados
                log.exception("copia final")
                resultado = {"estado": "fallo", "problemas": [str(error)]}
            if resultado["estado"] != "bien":
                puede = resultado["estado"] != "cancelada" and buzon.get("ultima_correcta")
                return {**resultado, "sin_copia": meses if puede else None,
                        "problemas": resultado["problemas"]
                        or ["La copia final no ha salido bien. El buzón no se ha archivado."]}
            progreso({"comprobando": True})
            try:
                with bz.bloqueo(ident):
                    leidos, _, problemas = cc.verificar(carpeta, completa=True, parar=parar)
                    resultado.setdefault("correos", leidos)
                    if problemas:
                        return {**resultado, "estado": "problemas", "problemas": problemas[:10]}
                    self._programar(ident, "no", "")
                    self._olvidar_clave(buzon)
                    self._claves.pop(ident, None)
                    hasta = (date.today() + timedelta(days=meses * 30.44)).isoformat() if meses else ""
                    bz.actualizar(ident, archivado=date.today().isoformat(), conservar_hasta=hasta,
                                  repetir="no", limpieza=0, conservar=0, por_vencer=None, recordar=False, alerta=None)
            except (cc.Cancelado, bz.Ocupado):
                return {**resultado, "estado": "cancelada", "problemas": ["No se ha archivado."]}
            return resultado

        return self._lanzar({"tipo": "archivo", "id": ident, "correo": buzon["correo"]}, funcion)

    def reactivar(self, ident):
        bz.actualizar(ident, archivado="", conservar_hasta="", en_servidor=None)
        return {}

    # --- adjuntos grandes ------------------------------------------------------
    def grandes(self, ident):
        buzon, carpeta = self._de(ident)
        if not buzon or not carpeta.is_dir():
            return {"error": "No encontramos la carpeta de la copia."}
        try:
            return {"correos": extras.grandes(carpeta)}
        except OSError:
            return {"error": "No se ha podido leer la copia."}

    def guardar_adjuntos(self, ident, elegidos, destino=""):
        buzon, carpeta = self._de(ident)
        if not buzon:
            return {"error": "Ese buzón ya no está."}
        indices = {m.parent.relative_to(carpeta).as_posix(): cc.leer_indice(m.parent) for m in nas.metas(carpeta)}
        rutas = [carpeta / e["dir"] / f"{e['clave']}.eml" for e in elegidos
                 if e.get("clave") in indices.get(e.get("dir"), {})]
        if not rutas:
            return {"error": "Marca algún correo."}
        destino = str(destino) or self.elegir_carpeta("")
        if not destino:
            return {}
        try:
            hechos, fallos = extras.sacar_adjuntos(rutas, destino)
        except OSError:
            return {"error": "No se ha podido escribir en esa carpeta."}
        return {"archivos": hechos, "fallos": fallos, "carpeta": destino}

    # --- cambio de hosting -----------------------------------------------------
    def comparar(self, datos):
        """Cuenta en el servidor nuevo y lo compara con la última copia. Solo lee."""
        servidor = str(datos.get("servidor", "")).strip().lower()
        if not bz.SERVIDOR.match(servidor) or "." not in servidor:
            return {"error": "Escribe el servidor nuevo, por ejemplo mail.tuempresa.com."}
        claves = {str(k).lower(): str(v) for k, v in (datos.get("claves") or {}).items()}
        ids = datos.get("ids") or []
        lista = [b for b in bz.cargar() if b["id"] in ids]
        if not lista:
            return {"error": "Marca algún buzón."}

        def funcion(progreso, parar):
            hechos = []
            for n, b in enumerate(lista, 1):
                if parar():
                    break
                progreso({"correo": f"{b['correo']} ({n} de {len(lista)})", "carpeta": ""})
                fila = {"id": b["id"], "correo": b["correo"], "copia": 0, "nuevo": 0, "problema": ""}
                hechos.append(fila)
                carpeta = larga(bz.carpeta_de(b))
                try:
                    for meta in carpeta.rglob("presentes.json"):
                        fila["copia"] += len(json.loads(meta.read_text(encoding="utf-8")))
                    clave = claves.get(b["correo"])  # la guardada es solo para su servidor
                    if not clave:
                        fila["problema"] = "Falta su contraseña en el servidor nuevo."
                        continue
                    sesion = self._sesion_en(b, servidor, clave)
                    try:
                        for nombre, _ in sesion.carpetas():
                            fila["nuevo"] += (sesion.estado(nombre) or {}).get("MESSAGES", 0)
                    finally:
                        sesion.cerrar()
                except Exception as error:  # contraseña mala incluida: se dice en su fila
                    log.warning("comparar", exc_info=True)
                    fila["problema"] = str(error)[:200] or "No se ha podido conectar."
            faltan = [h for h in hechos if h["problema"] or h["nuevo"] < h["copia"]]
            return {"estado": "cancelada" if parar() else "problemas" if faltan else "bien",
                    "comparados": hechos}

        return self._lanzar({"tipo": "comparar", "correo": ""}, funcion)

    def cambiar_servidor(self, ident, servidor, clave=""):
        """El mismo buzón, en su hosting nuevo. La carpeta de la copia no se mueve."""
        buzon, carpeta = self._de(ident)
        servidor = str(servidor).strip().lower()
        if not buzon:
            return {"error": "Ese buzón ya no está."}
        if not bz.SERVIDOR.match(servidor) or "." not in servidor:
            return {"error": "Ese nombre de servidor no es válido."}
        if servidor == buzon["servidor"].lower():
            return {"error": "Ya usa ese servidor."}
        if any(bz.misma_cuenta(b, buzon["correo"], servidor) for b in bz.cargar()):
            return {"error": "Esa cuenta en ese servidor ya está en la lista."}
        clave = str(clave)  # la guardada es solo para el servidor antiguo
        if not clave:
            return {"falta_clave": True}
        try:
            with bz.bloqueo(ident):
                sesion = self._sesion_en(buzon, servidor, clave)
                try:
                    self._separar(sesion, carpeta)
                finally:
                    sesion.cerrar()
                if buzon["recordar"]:
                    almacen.guardar(servidor, buzon["usuario"], clave)
                else:
                    self._claves[ident] = clave
                self._olvidar_clave(buzon)
                # las direcciones escritas del hosting viejo recibirían la contraseña nueva,
                # y un servidor a medio llenar no debe borrar nada
                agenda = {t: u for t, u in (buzon.get("agenda") or {}).items()
                          if (urlsplit(u).hostname or "") == servidor}
                apagado = [texto for texto, habia in (
                    ("el plazo de lo borrado", buzon.get("conservar")),
                    ("la limpieza del servidor", buzon.get("limpieza")),
                    ("las direcciones de contactos y calendario", agenda != (buzon.get("agenda") or {})))
                    if habia]
                bz.actualizar(ident, servidor=servidor, puerto=993, conservar=0, limpieza=0,
                              agenda=agenda, carpeta=bz.carpeta_de(buzon).name)
        except bz.Ocupado:
            return {"error": "Espera a que termine la copia."}
        except (*ERRORES, cc.ErrorDisco) as error:
            return {"error": str(error)}
        except Exception as error:  # los avisos de app_api ya vienen redactados
            log.exception("cambiar servidor")
            return {"error": str(error)}
        return {"aviso": "Se ha quitado " + ", ".join(apagado) + "."} if apagado else {}

    @staticmethod
    def _separar(sesion, carpeta):
        """Los números de correo del servidor nuevo no deben confundirse con los
        del antiguo, y ninguna carpeta debe darse por igual sin mirarla."""
        for nombre, _ in sesion.carpetas():
            directorio = carpeta / cc.nombre_en_disco(nombre)
            if not directorio.is_dir():
                continue
            (directorio / "estado.json").unlink(missing_ok=True)
            validez, _ = sesion.examinar(nombre)
            indice = cc.leer_indice(directorio)
            for clave in [k for k in indice if k.split("-")[0] == str(validez)]:
                cc.apartar(directorio, indice, clave)
