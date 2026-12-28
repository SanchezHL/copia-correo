"""Paquete de pruebas. Asegura que la raíz del proyecto esté en sys.path."""
import sys
from pathlib import Path

_RAIZ = str(Path(__file__).resolve().parent.parent)
_TESTS = str(Path(__file__).resolve().parent)
for _ruta in (_RAIZ, _TESTS):
    if _ruta not in sys.path:
        sys.path.insert(0, _ruta)
