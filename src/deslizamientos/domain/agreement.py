"""Doble revisión: acuerdo entre dos intérpretes (kappa de Cohen).

Una sola persona etiquetando no produce una "verdad de referencia" defendible: produce su
opinión. El protocolo estándar es que un segundo intérprete etiquete, **a ciegas** (sin ver el
modelo ni las etiquetas del primero), un subconjunto de la muestra, y reportar el acuerdo.

- ``double_review_ids``: 20 % de los puntos, estratificado por estrato y reproducible.
- ``blind_csv`` / ``blind_kml``: archivos para el segundo intérprete sin estrato ni datos del
  modelo (el orden se baraja para que no pueda deducir el estrato).
- ``cohen_kappa``: acuerdo corregido por azar, para las tres clases y en binario
  (deslizamiento / no deslizamiento, sin los "incierto").

Interpretación habitual (Landis y Koch, 1977): < 0,20 pobre; 0,21–0,40 débil; 0,41–0,60
moderado; 0,61–0,80 sustancial; > 0,80 casi perfecto.
"""

from __future__ import annotations

import csv
import hashlib
import io
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from xml.sax.saxutils import escape

from deslizamientos.domain.validation import (
    LABELS,
    LANDSLIDE,
    NOT_LANDSLIDE,
    ValidationError,
    ValidationSample,
    normalize_label,
)

BLIND_COLUMNS = ("id", "lat", "lon", "etiqueta", "causa", "interprete", "notas")


def _rank(sample_id: str, seed: int) -> str:
    return hashlib.sha256(f"{seed}:{sample_id}".encode()).hexdigest()


def double_review_ids(
    samples: Sequence[ValidationSample], fraction: float = 0.2, seed: int = 42
) -> list[str]:
    """Ids del subconjunto de doble revisión: ``fraction`` de cada estrato (mínimo 1)."""
    if not 0 < fraction <= 1:
        raise ValidationError("La fracción de doble revisión debe estar en (0, 1].")
    chosen = []
    for stratum in sorted({s.stratum for s in samples}):
        members = sorted(
            (s for s in samples if s.stratum == stratum), key=lambda s: _rank(s.id, seed)
        )
        k = max(1, round(fraction * len(members)))
        chosen.extend(s.id for s in members[:k])
    return sorted(chosen)


def _subset(samples: Sequence[ValidationSample], ids: Sequence[str], seed: int):
    wanted = set(ids)
    # Orden barajado (determinista): el orden original agrupa por estrato.
    return sorted((s for s in samples if s.id in wanted), key=lambda s: _rank(s.id, seed + 1))


def blind_csv(samples: Sequence[ValidationSample], ids: Sequence[str], seed: int = 42) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(BLIND_COLUMNS)
    for s in _subset(samples, ids, seed):
        writer.writerow((s.id, f"{s.lat:.6f}", f"{s.lon:.6f}", "", "", "", ""))
    return out.getvalue()


def blind_kml(
    samples: Sequence[ValidationSample], ids: Sequence[str], title: str, seed: int = 42
) -> str:
    """KML sin estrato ni datos del modelo, todos los puntos con el mismo estilo."""
    marks = "".join(
        f"<Placemark><name>{escape(s.id)}</name>"
        "<description>Compare imágenes históricas antes y después del par de años y anote "
        "deslizamiento / no_deslizamiento / incierto y la causa del cambio.</description>"
        f"<Point><coordinates>{s.lon:.6f},{s.lat:.6f},0</coordinates></Point></Placemark>"
        for s in _subset(samples, ids, seed)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        f"<name>{escape(title)}</name>{marks}</Document></kml>"
    )


def parse_second_labels(text: str) -> dict[str, dict[str, str]]:
    """Lee el CSV del segundo intérprete: ``id → {etiqueta, causa, interprete, notas}``."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    if (
        not reader.fieldnames
        or "id" not in reader.fieldnames
        or "etiqueta" not in reader.fieldnames
    ):
        raise ValidationError(
            "El CSV de la segunda revisión necesita las columnas 'id' y 'etiqueta'."
        )
    out = {}
    for line, row in enumerate(reader, start=2):
        try:
            label = normalize_label(row.get("etiqueta"))
        except ValidationError as exc:
            raise ValidationError(f"Línea {line}: {exc}") from exc
        if label is None:
            continue
        out[row["id"].strip()] = {
            "etiqueta": label,
            "causa": (row.get("causa") or "").strip(),
            "interprete": (row.get("interprete") or "").strip(),
            "notas": (row.get("notas") or "").strip(),
        }
    return out


@dataclass(frozen=True)
class Agreement:
    n: int
    observed: float | None  # acuerdo observado
    kappa: float | None
    confusion: Mapping[tuple[str, str], int]  # (intérprete 1, intérprete 2) → puntos

    @property
    def strength(self) -> str:
        k = self.kappa
        if k is None:
            return "sin datos"
        for limit, text in (
            (0.20, "pobre"),
            (0.40, "débil"),
            (0.60, "moderado"),
            (0.80, "sustancial"),
        ):
            if k <= limit:
                return text
        return "casi perfecto"


def cohen_kappa(pairs: Sequence[tuple[str, str]], categories: Sequence[str]) -> Agreement:
    """Kappa de Cohen para pares (etiqueta 1, etiqueta 2) restringidos a ``categories``."""
    pairs = [(a, b) for a, b in pairs if a in categories and b in categories]
    n = len(pairs)
    confusion = Counter(pairs)
    if n == 0:
        return Agreement(0, None, None, dict(confusion))
    observed = sum(1 for a, b in pairs if a == b) / n
    first, second = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    expected = sum(first[c] * second[c] for c in categories) / n**2
    kappa = 1.0 if expected == 1 else (observed - expected) / (1 - expected)
    return Agreement(n, observed, kappa, dict(confusion))


def agreement_report(
    samples: Sequence[ValidationSample], second: Mapping[str, Mapping[str, str]]
) -> dict[str, Agreement]:
    """Kappa en tres clases y en binario entre las etiquetas de la muestra y las del 2º."""
    pairs = [
        (s.label, second[s.id]["etiqueta"])
        for s in samples
        if s.label is not None and s.id in second
    ]
    return {
        "tres_clases": cohen_kappa(pairs, LABELS),
        "binario": cohen_kappa(pairs, (LANDSLIDE, NOT_LANDSLIDE)),
    }
