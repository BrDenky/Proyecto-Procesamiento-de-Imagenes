"""Figura del área candidata por par (B frente a B2) a partir de ``variantes_B_vs_B2_por_par.csv``.

Reemplaza la Fig. 2 del manuscrito, que usaba áreas calculadas a 30 m. El CSV ya trae las áreas a
10 m (columna ``Escala (m)``); ver ``comparar_b_vs_b2.py``. Rótulos en inglés, como el manuscrito.

Uso:
    .\\.venv\\Scripts\\python.exe resultados/experimentos/figura_area_por_par.py
"""

from __future__ import annotations

import csv

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from deslizamientos.config import PROJECT_ROOT

ENTRADA = PROJECT_ROOT / "resultados" / "variantes_B_vs_B2_por_par.csv"
SALIDA = PROJECT_ROOT / "resultados" / "figuras" / "fig2_area_candidata_10m"

TINTA = "#222222"
TINTA_SECUNDARIA = "#666666"
REJILLA = "#e3e3e3"
SERIES = (
    # columna, rótulo, color (paleta categórica validada), marcador, trazo
    ("B_v1 (km²)", "Baseline B", "#257de0", "o", "-"),
    ("B2_v2 (km²)", "Contextual B2", "#f47230", "s", "--"),
)


def main() -> None:
    with ENTRADA.open(encoding="utf-8") as fh:
        filas = list(csv.DictReader(fh))
    escalas = {f.get("Escala (m)") for f in filas}
    if escalas != {"10"}:
        raise SystemExit(f"Se esperaban áreas a 10 m en {ENTRADA.name}; escala: {escalas}")

    pares = ["–".join(anio[2:] for anio in f["Par"].split("→")) for f in filas]  # "19–20"
    x = list(range(len(filas)))

    plt.rcParams.update({"font.family": "serif", "font.size": 8, "axes.linewidth": 0.6})
    fig, ax = plt.subplots(figsize=(3.5, 2.3), dpi=300)
    for col, rotulo, color, marcador, trazo in SERIES:
        y = [float(f[col]) for f in filas]
        ax.plot(
            x,
            y,
            color=color,
            linestyle=trazo,
            linewidth=1.5,
            marker=marcador,
            markersize=4.5,
            markeredgecolor="white",
            markeredgewidth=0.6,
            label=rotulo,
            zorder=3,
        )
        ax.annotate(
            rotulo.split()[-1],
            (x[-1], y[-1]),
            xytext=(5, 0),
            textcoords="offset points",
            va="center",
            ha="left",
            color=TINTA,
            fontsize=7.5,
        )

    ax.set_xticks(x, pares)
    ax.set_xlim(-0.3, len(x) - 1 + 0.55)
    ax.set_ylim(0, None)
    ax.set_xlabel("Calendar-year pair", color=TINTA)
    ax.set_ylabel("Candidate area (km²)", color=TINTA)
    ax.grid(axis="y", color=REJILLA, linewidth=0.5, zorder=0)
    ax.tick_params(colors=TINTA_SECUNDARIA, labelcolor=TINTA, width=0.5, length=2.5)
    for lado in ("top", "right"):
        ax.spines[lado].set_visible(False)
    for lado in ("left", "bottom"):
        ax.spines[lado].set_color(TINTA_SECUNDARIA)
    ax.legend(frameon=False, loc="lower left", fontsize=7, handlelength=2.6, labelcolor=TINTA)
    fig.tight_layout(pad=0.3)

    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    for ext in ("png", "pdf"):
        fig.savefig(SALIDA.with_suffix(f".{ext}"), facecolor="white")
    print(f"Escritas {SALIDA}.png y .pdf")


if __name__ == "__main__":
    main()
