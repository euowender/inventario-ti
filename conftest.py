"""Garante que o pacote local seja importável ao rodar pytest sem instalar."""

import sys
from pathlib import Path

RAIZ = str(Path(__file__).parent)
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)
