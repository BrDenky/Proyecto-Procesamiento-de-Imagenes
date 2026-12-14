"""Runner reproducible de comparación de métodos de zonificación (Fases Z4–Z6).

Ejecuta la rejilla completa de métodos ``R0, R1, M1..M7`` definida en
``resultados/zonificacion/protocolo.json`` (o ``protocolo_v2.json`` si existe),
delegando el cómputo paralelo en ``deslizamientos.zoning_compare``.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

try:
    from deslizamientos.config import PROJECT_ROOT
except ImportError:  # pragma: no cover - ejecución directa sin instalar en editable
    PROJECT_ROOT = Path(__file__).resolve().parents[2]
    src_dir = PROJECT_ROOT / "src"
    if str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))

from deslizamientos.domain.zoning import load_protocol
from deslizamientos.zoning_compare import run_comparison


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Comparación reproducible de métodos de zonificación.")
    parser.add_argument("--carpeta", default=str(PROJECT_ROOT / "resultados" / "zonificacion"))
    parser.add_argument("--metodos", default=None, help="Lista separada por comas (p. ej. R0,R1,M1,M3).")
    parser.add_argument("--procesos", type=int, default=min(4, os.cpu_count() or 1))
    parser.add_argument("--bootstrap", type=int, default=30)
    args = parser.parse_args(list(argv) if argv is not None else None)

    folder = Path(args.carpeta)
    v2_path = folder / "protocolo_v2.json"
    proto_path = v2_path if v2_path.exists() else (folder / "protocolo.json")
    proto, _ = load_protocol(proto_path)
    methods = [m.strip() for m in args.metodos.split(",")] if args.metodos else None
    out = run_comparison(folder, proto, methods=methods, workers=args.procesos, bootstrap_reps=args.bootstrap)
    print(f"Métricas de comparación escritas en {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
