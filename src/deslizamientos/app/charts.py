"""Gráficos plotly con un estilo sobrio y consistente."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import plotly.graph_objects as go

from deslizamientos.domain.quality import YearCoverage
from deslizamientos.domain.results import Confidence, PairStats

SERIES_1 = "#2a78d6"  # azul
SERIES_2 = "#eb6834"  # naranja
SERIES_3 = "#1baf7a"  # aqua
MUTED = "#8a8985"
GRID = "rgba(128,128,128,0.18)"


def _layout(fig: go.Figure, title: str, y_title: str, height: int = 340) -> go.Figure:
    fig.update_layout(
        title={"text": title, "font": {"size": 15}},
        height=height,
        margin={"l": 50, "r": 20, "t": 50, "b": 40},
        legend={"orientation": "h", "y": -0.18},
        hovermode="x unified",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        bargap=0.3,
    )
    fig.update_yaxes(title=y_title, gridcolor=GRID, zeroline=False)
    fig.update_xaxes(showgrid=False)
    return fig


def coverage_chart(
    coverages: Sequence[YearCoverage], min_obs: int, reliable: float, caution: float
) -> go.Figure:
    years = [str(c.year) for c in coverages]
    fig = go.Figure()
    fig.add_bar(
        x=years,
        y=[c.coverage_any * 100 for c in coverages],
        name="≥ 1 observación limpia",
        marker={"color": SERIES_1, "cornerradius": 4},
        hovertemplate="%{y:.1f} %<extra>≥ 1 obs.</extra>",
    )
    fig.add_bar(
        x=years,
        y=[c.coverage_min_obs * 100 for c in coverages],
        name=f"≥ {min_obs} observaciones limpias",
        marker={"color": SERIES_2, "cornerradius": 4},
        hovertemplate=f"%{{y:.1f}} %<extra>≥ {min_obs} obs.</extra>",
    )
    for value, label in ((reliable, "confiable"), (caution, "mínimo")):
        fig.add_hline(
            y=value * 100,
            line={"color": MUTED, "dash": "dot", "width": 1},
            annotation_text=f"{label} {value:.0%}",
            annotation_position="right",
            annotation_font_color=MUTED,
            annotation_font_size=11,
        )
    fig.update_yaxes(range=[0, 105])
    fig.update_xaxes(type="category")  # los años son categorías: mostrar todos
    fig.update_layout(margin={"r": 90})
    return _layout(fig, "Fracción del AOI con datos válidos por año", "% del AOI")


def pair_stats_chart(rows: Sequence[PairStats]) -> go.Figure:
    labels = [r.pair_label for r in rows]
    fig = go.Figure()
    for level in Confidence:
        fig.add_bar(
            x=labels,
            y=[r.area_km2_by_confidence.get(level, 0.0) for r in rows],
            name=f"Confianza {level.label}",
            marker={"color": level.color, "line": {"width": 1, "color": "white"}},
            hovertemplate="%{y:.2f} km²<extra>" + level.label + "</extra>",
        )
    fig.update_layout(barmode="stack")
    return _layout(fig, "Área de candidatos por par de años", "km²")


def ndvi_series_chart(
    observations: Sequence[tuple[str, float]], annual: Mapping[int, float], title: str
) -> go.Figure:
    fig = go.Figure()
    if observations:
        dates, values = zip(*observations, strict=True)
        fig.add_scatter(
            x=list(dates),
            y=list(values),
            mode="markers",
            name="Observación limpia",
            marker={"color": SERIES_1, "size": 8, "opacity": 0.45},
            hovertemplate="%{x}: %{y:.2f}<extra></extra>",
        )
    if annual:
        years = sorted(annual)
        fig.add_scatter(
            x=[f"{y}-07-01" for y in years],
            y=[annual[y] for y in years],
            mode="lines+markers",
            name="Composite anual (mediana)",
            line={"color": SERIES_2, "width": 2},
            marker={"size": 9},
            hovertemplate="%{x|%Y}: %{y:.2f}<extra>anual</extra>",
        )
    fig.update_yaxes(range=[-0.2, 1.0])
    fig.update_layout(hovermode="closest")
    return _layout(fig, title, "NDVI", height=320)


def variant_comparison_chart(table) -> go.Figure:
    """Barras agrupadas de precisión, exhaustividad y F1 por variante (escala 0–100)."""
    metrics = (("Precisión (%)", SERIES_1), ("Exhaustividad (%)", SERIES_2), ("F1", SERIES_3))
    fig = go.Figure()
    for column, color in metrics:
        values = [None if v is None else (v * 100 if column == "F1" else v) for v in table[column]]
        fig.add_bar(
            x=list(table["Variante"]),
            y=values,
            name=column.replace(" (%)", "") + (" × 100" if column == "F1" else ""),
            marker={"color": color, "cornerradius": 4},
            hovertemplate="%{y:.1f}<extra>" + column + "</extra>",
        )
    fig.update_yaxes(range=[0, 105])
    return _layout(fig, "Variante A vs. variante B", "%")


def threshold_sweep_chart(df, index: str) -> go.Figure:
    """F1, precisión y exhaustividad según el umbral del índice de cambio."""
    fig = go.Figure()
    for column, name, color in (
        ("f1", "F1", SERIES_3),
        ("precision", "Precisión", SERIES_1),
        ("exhaustividad", "Exhaustividad", SERIES_2),
    ):
        fig.add_scatter(
            x=df["umbral"],
            y=df[column],
            mode="lines+markers",
            name=name,
            line={"color": color, "width": 2},
            marker={"size": 8},
            hovertemplate=f"{index} < %{{x}}: %{{y:.2f}}<extra>{name}</extra>",
        )
    fig.update_xaxes(
        title=f"Umbral de {index} (se detecta si el cambio es menor)", autorange="reversed"
    )
    fig.update_yaxes(range=[0, 1.05])
    fig.update_layout(hovermode="x unified")
    return _layout(fig, "Desempeño según el umbral (partición de calibración)", "valor (0–1)")
