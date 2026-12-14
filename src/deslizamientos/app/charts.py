"""Gráficos plotly con un estilo sobrio y consistente."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, timedelta

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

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


def annual_rain_chart(
    df: pd.DataFrame, events_per_year: Mapping[int, int] | None = None
) -> go.Figure:
    """Barras de lluvia anual (mm) y eventos SNGR por año en eje secundario."""
    years_int = [int(y) for y in df["anio"]]
    years_lbl = [str(y) for y in years_int]
    totals = list(df["total_mm"])
    is_prov = list(df.get("provisional", [False] * len(df)))
    opacities = [0.55 if p else 0.9 for p in is_prov]

    fig = make_subplots(specs=[[{"secondary_y": True}]])
    prod = str(df["producto"].iloc[0]).upper() if not df.empty and "producto" in df else "LLUVIA"
    fig.add_trace(
        go.Bar(
            x=years_lbl,
            y=totals,
            name=f"Total anual ({prod})",
            marker={"color": SERIES_1, "opacity": opacities, "cornerradius": 4},
            hovertemplate="%{x}: %{y:.0f} mm<extra>Total anual</extra>",
        ),
        secondary_y=False,
    )

    if not df.empty and "media_base_mm" in df and df["media_base_mm"].notna().any():
        base_mean = float(df["media_base_mm"].dropna().iloc[0])
        fig.add_hline(
            y=base_mean,
            line={"color": MUTED, "dash": "dot", "width": 1.5},
            annotation_text=f"Media base {base_mean:.0f} mm",
            annotation_position="top left",
            annotation_font_color=MUTED,
            annotation_font_size=11,
        )

    if events_per_year is not None:
        ev_vals = [int(events_per_year.get(y, 0)) for y in years_int]
        fig.add_trace(
            go.Scatter(
                x=years_lbl,
                y=ev_vals,
                mode="lines+markers",
                name="Eventos SNGR",
                line={"color": SERIES_2, "width": 2, "dash": "dash"},
                marker={"color": SERIES_2, "size": 9},
                hovertemplate="%{x}: %{y} eventos SNGR<extra></extra>",
            ),
            secondary_y=True,
        )
        fig.update_yaxes(title_text="Eventos SNGR", secondary_y=True, showgrid=False, rangemode="tozero")

    _layout(fig, "Precipitación anual acumulada y eventos SNGR", "mm/año")
    fig.update_xaxes(type="category")
    fig.update_yaxes(title_text="mm/año", secondary_y=False, gridcolor=GRID, zeroline=False)
    return fig


def monthly_rain_chart(df: pd.DataFrame) -> go.Figure:
    """Climatología mensual: barras del producto principal y línea opcional de control."""
    fig = go.Figure()
    if df.empty:
        return _layout(fig, "Régimen mensual (climatología base)", "mm/mes")

    products = list(dict.fromkeys(df["producto"])) if "producto" in df else ["principal"]
    primary = products[0]
    p_df = df[df["producto"] == primary] if "producto" in df else df
    fig.add_bar(
        x=list(p_df["nombre_mes"]),
        y=list(p_df["media_mm"]),
        name=str(primary).upper(),
        marker={"color": SERIES_1, "cornerradius": 4},
        hovertemplate="%{x}: %{y:.1f} mm<extra>" + str(primary).upper() + "</extra>",
    )
    for idx, prod in enumerate(products[1:], start=1):
        sub = df[df["producto"] == prod]
        color = SERIES_2 if idx == 1 else SERIES_3
        fig.add_scatter(
            x=list(sub["nombre_mes"]),
            y=list(sub["media_mm"]),
            mode="lines+markers",
            name=str(prod).upper(),
            line={"color": color, "width": 2},
            marker={"size": 7},
            hovertemplate="%{x}: %{y:.1f} mm<extra>" + str(prod).upper() + "</extra>",
        )
    fig.update_xaxes(type="category")
    return _layout(fig, "Régimen mensual medio (bimodal)", "mm/mes")


def event_rain_chart(
    series: pd.Series,
    event_date: date,
    p95_daily: float | None = None,
    windows: Sequence[int] = (3, 5, 10),
) -> go.Figure:
    """Lluvia diaria (−30 a +10 días) alrededor de un evento y ventanas de acumulación."""
    d_start = event_date - timedelta(days=30)
    d_end = event_date + timedelta(days=10)
    if not series.empty:
        idx_dates = pd.to_datetime(series.index).date
        mask = [(d_start <= d <= d_end) for d in idx_dates]
        sub = series.loc[mask]
    else:
        sub = series

    fig = go.Figure()
    for w, alpha in sorted(
        [(w, 0.14 if i % 2 == 0 else 0.08) for i, w in enumerate(sorted(windows, reverse=True))],
        reverse=True,
    ):
        w_start = max(d_start, event_date - timedelta(days=w - 1))
        fig.add_vrect(
            x0=w_start.isoformat(),
            x1=event_date.isoformat(),
            fillcolor=f"rgba(235, 104, 52, {alpha})",
            line_width=0,
            annotation_text=f"{w}d" if w in (min(windows), max(windows)) else None,
            annotation_position="top left",
        )

    if not sub.empty:
        x_vals = [pd.Timestamp(x).date().isoformat() for x in sub.index]
        fig.add_bar(
            x=x_vals,
            y=[None if pd.isna(v) else float(v) for v in sub],
            name="Lluvia diaria (mm)",
            marker={"color": SERIES_1, "cornerradius": 2},
            hovertemplate="%{x}: %{y:.1f} mm<extra></extra>",
        )

    ev_iso = event_date.isoformat()
    fig.add_vline(
        x=ev_iso,
        line={"color": SERIES_2, "width": 2, "dash": "dash"},
    )
    if p95_daily is not None:
        fig.add_hline(
            y=float(p95_daily),
            line={"color": MUTED, "dash": "dot", "width": 1.2},
            annotation_text=f"P95 diario ({p95_daily:.0f} mm)",
            annotation_position="top right",
        )
    return _layout(fig, f"Lluvia diaria alrededor de {ev_iso} (−30 a +10 d)", "mm/día", height=320)
