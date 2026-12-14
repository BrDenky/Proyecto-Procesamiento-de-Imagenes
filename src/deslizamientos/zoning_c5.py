"""Fichas de interpretabilidad (criterio C5, §9.5 de plan_zonificacion.md).

Genera ``fichas_interpretabilidad.html``: una página autocontenida (abre con doble clic, sin
servidor) con, para cada zonificación candidata identificada solo por un código anónimo:

- un mapa de sus zonas con curvas de nivel y la ubicación aproximada de las parroquias;
- una tabla legible con el perfil físico medio de cada zona;
- la rúbrica 1–3 y un formulario para dos evaluadores que descarga ``interpretabilidad.json``.

La página **no** muestra el método, el puntaje ni ninguna métrica de ruido (C4), para que la
puntuación no se sesgue. La ubicación de las parroquias se aproxima con la mediana de las
coordenadas de los registros SNGR de cada parroquia (solo como referencia geográfica).
"""

from __future__ import annotations

import base64
import html
import io
import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import geopandas as gpd
import matplotlib
import numpy as np
import pandas as pd
from shapely.geometry import Point

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.tri as mtri

WORKING_CRS = "EPSG:32617"
ZONE_COLORS = ("#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b")

# (columna, etiqueta legible, unidad, decimales, factor)
SHEET_COLUMNS: tuple[tuple[str, str, str, int, float], ...] = (
    ("area_km2", "Área", "km²", 0, 1.0),
    ("elev_med", "Altitud media", "m", 0, 1.0),
    ("pend_media", "Pendiente media", "°", 1, 1.0),
    ("lluvia_anual", "Lluvia anual", "mm", 0, 1.0),
    ("lluvia_estac", "Estacionalidad de la lluvia", "0–1", 2, 1.0),
    ("ndvi_med", "NDVI mediano", "", 2, 1.0),
    ("dw_trees", "Bosque", "%", 0, 100.0),
    ("dw_crops", "Cultivos", "%", 0, 100.0),
    ("dw_grass", "Pasto / páramo", "%", 0, 100.0),
    ("frac_limpia", "Imágenes sin nubes", "%", 0, 100.0),
    ("vertiente", "Lado interandino (este)", "%", 0, 100.0),
)

RUBRIC = (
    (
        "3",
        "Cada zona tiene un nombre físico claro (p. ej. «Intag montano húmedo») y sus límites siguen "
        "rasgos reconocibles: divisoria de aguas, curvas de nivel, borde de un valle.",
    ),
    ("2", "La mayoría de las zonas se pueden nombrar, pero algún límite parece arbitrario."),
    ("1", "Las zonas son difíciles de explicar o tienen límites sin sentido físico."),
)


def _normalize(name: str) -> str:
    s = unicodedata.normalize("NFKD", str(name).replace("�", "")).encode("ascii", "ignore").decode()
    s = re.sub(r"\(.*?(\)|$)", "", s)
    s = re.sub(r"\s+", " ", s).strip().title()
    return {
        "Pearrera": "Peñaherrera",
        "Penaherrera": "Peñaherrera",
        "Garca Moreno": "García Moreno",
        "Garcia Moreno": "García Moreno",
        "Plaza Gutirrez": "Plaza Gutiérrez",
        "Plaza Gutierrez": "Plaza Gutiérrez",
        "6 De Julio De Cuellaje": "Cuellaje",
        "Sagrario": "Cotacachi (Sagrario)",
    }.get(s, s)


def parish_points(sngr_csv: Path) -> gpd.GeoDataFrame:
    """Punto aproximado por parroquia (mediana de coordenadas SNGR), en ``WORKING_CRS``."""
    if not Path(sngr_csv).exists():
        return gpd.GeoDataFrame({"parroquia": []}, geometry=[], crs=WORKING_CRS)
    d = pd.read_csv(sngr_csv, encoding_errors="replace").dropna(subset=["lat", "lon", "parroquia"])
    d["parroquia"] = d["parroquia"].map(_normalize)
    med = d.groupby("parroquia")[["lat", "lon"]].median().reset_index()
    return gpd.GeoDataFrame(
        med[["parroquia"]],
        geometry=[Point(xy) for xy in zip(med["lon"], med["lat"], strict=True)],
        crs="EPSG:4326",
    ).to_crs(WORKING_CRS)


def _map_png(
    cells: gpd.GeoDataFrame,
    zone_by_cell: Mapping[str, int],
    df_vars: pd.DataFrame,
    parishes: gpd.GeoDataFrame,
    title: str,
) -> str:
    g = cells[["cell_id", "geometry"]].copy()
    g["cell_id"] = g["cell_id"].astype(str)
    g["zona"] = g["cell_id"].map(zone_by_cell)
    g = g.dropna(subset=["zona"])
    g["zona"] = g["zona"].astype(int)
    fig, ax = plt.subplots(figsize=(9.0, 5.2), dpi=110)
    for z in sorted(g["zona"].unique()):
        g[g["zona"] == z].plot(
            ax=ax, color=ZONE_COLORS[(z - 1) % len(ZONE_COLORS)], edgecolor="none", alpha=0.75
        )
    # límites de zona
    g.dissolve("zona").boundary.plot(ax=ax, color="black", linewidth=1.2)
    # curvas de nivel desde la altitud media por celda
    v = df_vars.copy()
    v["cell_id"] = v["cell_id"].astype(str)
    cen = g.set_index("cell_id").geometry.centroid
    v = v[v["cell_id"].isin(cen.index)]
    xs = cen.loc[v["cell_id"]].x.to_numpy()
    ys = cen.loc[v["cell_id"]].y.to_numpy()
    zs = pd.to_numeric(v["elev_med"], errors="coerce").to_numpy()
    ok = np.isfinite(zs)
    if ok.sum() > 10:
        tri = mtri.Triangulation(xs[ok], ys[ok])
        edges = np.hypot(
            np.diff(xs[ok][tri.triangles], axis=1, append=xs[ok][tri.triangles][:, :1]),
            np.diff(ys[ok][tri.triangles], axis=1, append=ys[ok][tri.triangles][:, :1]),
        )
        tri.set_mask(edges.max(axis=1) > 2500)  # no unir celdas lejanas a través de huecos
        cs = ax.tricontour(
            tri,
            zs[ok],
            levels=[1000, 1500, 2000, 2500, 3000, 3500, 4000],
            colors="#333333",
            linewidths=0.6,
            linestyles="--",
        )
        ax.clabel(cs, fmt="%d m", fontsize=7)
    if len(parishes):
        minx, miny, maxx, maxy = g.total_bounds
        inside = parishes.cx[minx:maxx, miny:maxy]
        inside.plot(ax=ax, color="white", edgecolor="black", markersize=22, zorder=5)
        for _, r in inside.iterrows():
            ax.annotate(
                r["parroquia"],
                (r.geometry.x, r.geometry.y),
                xytext=(4, 4),
                textcoords="offset points",
                fontsize=7.5,
                zorder=6,
                bbox={"boxstyle": "round,pad=0.15", "fc": "white", "ec": "none", "alpha": 0.8},
            )
    handles = [
        plt.Rectangle((0, 0), 1, 1, color=ZONE_COLORS[(z - 1) % len(ZONE_COLORS)], alpha=0.75)
        for z in sorted(g["zona"].unique())
    ]
    ax.legend(
        handles, [f"Zona {z}" for z in sorted(g["zona"].unique())], loc="lower left", fontsize=8
    )
    ax.set_title(title, fontsize=11)
    ax.set_axis_off()
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def _profile_table(prof: pd.DataFrame) -> str:
    cols = [c for c in SHEET_COLUMNS if c[0] in prof.columns]
    head = "".join(
        f"<th>{html.escape(lbl)}{f' ({u})' if u else ''}</th>" for _, lbl, u, _, _ in cols
    )
    rows = []
    for _, r in prof.sort_values("zona").iterrows():
        z = int(r["zona"])
        cells = "".join(f"<td>{float(r[c]) * f:,.{d}f}</td>" for c, _, _, d, f in cols)
        sw = ZONE_COLORS[(z - 1) % len(ZONE_COLORS)]
        rows.append(
            f'<tr><td><span class="sw" style="background:{sw}"></span>Zona {z}</td>{cells}</tr>'
        )
    return (
        f"<table><thead><tr><th>Zona</th>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
    )


def write_sheets_html(
    out_path: Path,
    cells: gpd.GeoDataFrame,
    df_vars: pd.DataFrame,
    codes: Sequence[str],
    zones_by_code: Mapping[str, Mapping[str, int]],
    profiles_by_code: Mapping[str, pd.DataFrame],
    parishes: gpd.GeoDataFrame,
    existing: Mapping[str, Any] | None = None,
) -> Path:
    """Escribe la página de puntuación C5 (autocontenida)."""
    existing = existing or {}
    cards = []
    for code in codes:
        png = _map_png(cells, zones_by_code[code], df_vars, parishes, f"Zonificación {code}")
        prev = existing.get(code)
        prev = prev if isinstance(prev, list) else [prev, None]
        selects = "".join(
            f'<label>Persona {p + 1}: <select data-code="{code}" data-p="{p}">'
            + "".join(
                f'<option value="{v}"{" selected" if prev[p] is not None and str(int(prev[p])) == v else ""}>{t}</option>'
                for v, t in (("", "—"), ("3", "3"), ("2", "2"), ("1", "1"))
            )
            + "</select></label>"
            for p in range(2)
        )
        cards.append(
            f'<section class="card"><h2>{code}</h2><img src="data:image/png;base64,{png}" alt="Mapa {code}">'
            f"{_profile_table(profiles_by_code[code])}"
            f'<div class="nombres"><b>Ayuda:</b> intenta poner un nombre físico a cada zona, por ejemplo '
            f"«Intag bajo cálido y lluvioso». Si puedes nombrarlas todas y sus límites tienen sentido, es un 3.</div>"
            f'<div class="score">{selects}</div></section>'
        )
    rubric = "".join(f"<li><b>{n}</b> — {html.escape(t)}</li>" for n, t in RUBRIC)
    page = f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><title>Puntuación de interpretabilidad (C5)</title>
<style>
body{{font-family:system-ui,Segoe UI,sans-serif;max-width:1100px;margin:24px auto;padding:0 16px;color:#222}}
h1{{font-size:1.5rem}} .card{{border:1px solid #ccc;border-radius:8px;padding:12px 16px;margin:20px 0}}
img{{max-width:100%}} table{{border-collapse:collapse;font-size:.85rem;margin:8px 0;width:100%}}
th,td{{border:1px solid #ddd;padding:4px 6px;text-align:right}} th:first-child,td:first-child{{text-align:left}}
th{{background:#f3f3f3}} .sw{{display:inline-block;width:12px;height:12px;margin-right:6px;vertical-align:middle}}
.score{{display:flex;gap:24px;margin-top:8px;font-size:1rem}} select{{font-size:1rem}}
.nombres{{font-size:.85rem;color:#555}} .box{{background:#f6f8fa;border-radius:8px;padding:10px 16px}}
button{{font-size:1rem;padding:8px 16px;margin-top:8px}}
</style></head><body>
<h1>Puntuación de interpretabilidad de las zonificaciones (criterio C5)</h1>
<div class="box">
<p><b>Qué se evalúa:</b> si cada zonificación tiene <i>sentido físico</i>, es decir, si sus zonas se pueden
describir con palabras y sus límites coinciden con rasgos reales del terreno. <b>No</b> se evalúa si
es «la mejor» para detectar deslizamientos: eso ya lo miden los otros criterios.</p>
<p><b>Rúbrica (plan_zonificacion.md §9.5):</b></p><ul>{rubric}</ul>
<p><b>Cómo:</b> dos personas (estudiante y profesora) puntúan por separado, sin ponerse de acuerdo
antes. Las zonificaciones tienen códigos anónimos (ZA, ZB…) para no saber qué método las produjo.
Al terminar pulsa «Descargar notas»; se guarda <code>interpretabilidad.json</code>.</p>
<p><b>Cómo leer los mapas:</b> colores = zonas; línea negra = límite entre zonas; líneas discontinuas
= curvas de nivel (altitud media por celda de 1 km); puntos blancos = ubicación aproximada de las
parroquias. El oeste (izquierda) es la zona de Intag, más baja y lluviosa; el este es el lado
interandino, alto y más seco.</p>
</div>
{"".join(cards)}
<button onclick="dl()">Descargar notas (interpretabilidad.json)</button>
<p id="msg"></p>
<script>
function dl(){{
  const out = {{}};
  document.querySelectorAll('select').forEach(s => {{
    const c = s.dataset.code, p = +s.dataset.p;
    out[c] = out[c] || [null, null];
    out[c][p] = s.value === '' ? null : +s.value;
  }});
  const faltan = Object.entries(out).filter(([c, v]) => v[0] === null).map(([c]) => c);
  document.getElementById('msg').textContent = faltan.length
    ? 'Aviso: la persona 1 no puntuó ' + faltan.join(', ') + '. Se guardan igual.' : 'Notas guardadas.';
  const blob = new Blob([JSON.stringify(out, null, 2)], {{type: 'application/json'}});
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob);
  a.download = 'interpretabilidad.json'; a.click();
}}
</script>
</body></html>
"""
    out_path.write_text(page, encoding="utf-8")
    return out_path


def resolve_codes(raw: Mapping[str, Any], keys_path: Path) -> dict[str, Any]:
    """Traduce claves de código anónimo (ZA, ZB…) a ``run_id`` usando el archivo de claves."""
    if not keys_path.exists():
        return dict(raw)
    keys = json.loads(keys_path.read_text(encoding="utf-8"))
    return {keys.get(str(k), str(k)): v for k, v in raw.items()}
