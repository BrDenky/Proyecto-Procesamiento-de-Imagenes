"""Lanzador de la app: ``streamlit run app.py``."""

import sys
from pathlib import Path

# Permite ejecutar sin instalar el paquete (``pip install -e .`` es lo recomendado).
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from deslizamientos.app.main import main

main()
