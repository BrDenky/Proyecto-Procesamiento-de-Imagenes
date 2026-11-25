# Resumen Fase 3 — Geometría (E14) y Modelo Probabilístico ML (E15)

- **Candidatos de calibración (`pred_A=1`, con etiqueta):** 53 (7 deslizamientos en 6 bloques espaciales).
- **Positivos auxiliares SNGR (fuera de bloques/puntos de prueba):** 26.
- **Modelo seleccionado (OOF espacial en calibración):** `E15-hgb_depth2-sngr` (`AP=0.4794`, `F1_oof=0.7059`, umbral `=0.546`).
- **En calibración (`n=80`):** `6 TP`, `4 FP`, `3 FN`, `P=0.6000` (vs `V1-B`: `6 TP`, `27 FP`, `P=0.1818`).
- **Modelo serializado en:** `resultados\modelo_probabilidad.pkl`.

## Comparativa OOF espacial en calibración (`E15`)

| Experimento | Modelo | Aux SNGR | AP (PR) | F1 OOF | P@5 | P@10 | P@15 | Umbral | TP | FP | P (cal) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `E15-hgb_depth2-base` | `hgb_depth2` | base | 0.6571 | 0.6250 | 0.600 | 0.500 | 0.333 | 0.214 | 5 | 4 | 0.5627 |
| `E15-rf_depth3-base` | `rf_depth3` | base | 0.4858 | 0.6250 | 0.400 | 0.500 | 0.400 | 0.503 | 5 | 4 | 0.5498 |
| `E15-rf_depth2-base` | `rf_depth2` | base | 0.4806 | 0.6250 | 0.400 | 0.500 | 0.400 | 0.514 | 5 | 4 | 0.5498 |
| `E15-hgb_depth2-sngr` | `hgb_depth2` | sngr | 0.4794 | 0.7059 | 0.400 | 0.600 | 0.467 | 0.546 | 6 | 4 | 0.6000 |
| `E15-rf_depth3-sngr` | `rf_depth3` | sngr | 0.3895 | 0.5714 | 0.400 | 0.300 | 0.400 | 0.554 | 6 | 8 | 0.4321 |
| `E15-rf_depth2-sngr` | `rf_depth2` | sngr | 0.3828 | 0.5714 | 0.400 | 0.400 | 0.400 | 0.555 | 6 | 8 | 0.4321 |
| `E15-logreg_C0.3-sngr` | `logreg_C0.3` | sngr | 0.3753 | 0.4000 | 0.400 | 0.300 | 0.200 | 0.914 | 2 | 1 | 0.6667 |
| `E15-logreg_C0.1-sngr` | `logreg_C0.1` | sngr | 0.2754 | 0.3636 | 0.400 | 0.200 | 0.200 | 0.810 | 2 | 2 | 0.5000 |
| `E15-logreg_C1.0-sngr` | `logreg_C1.0` | sngr | 0.2677 | 0.3636 | 0.400 | 0.200 | 0.133 | 0.971 | 2 | 2 | 0.5148 |
| `E15-logreg_C0.05-sngr` | `logreg_C0.05` | sngr | 0.2217 | 0.3333 | 0.200 | 0.200 | 0.200 | 0.467 | 7 | 28 | 0.2020 |
| `E15-logreg_C1.0-base` | `logreg_C1.0` | base | 0.1985 | 0.3529 | 0.000 | 0.300 | 0.200 | 0.851 | 3 | 7 | 0.3071 |
| `E15-logreg_C0.3-base` | `logreg_C0.3` | base | 0.1972 | 0.3333 | 0.000 | 0.200 | 0.200 | 0.768 | 3 | 8 | 0.2785 |
| `E15-logreg_C0.05-base` | `logreg_C0.05` | base | 0.1945 | 0.3529 | 0.000 | 0.300 | 0.200 | 0.636 | 3 | 7 | 0.3000 |
| `E15-logreg_C0.1-base` | `logreg_C0.1` | base | 0.1912 | 0.3158 | 0.000 | 0.200 | 0.200 | 0.686 | 3 | 9 | 0.2549 |

## Top 10 variables por importancia de permutación espacial (caída de AP)

| Variable | AP base | Caída media AP | Desv. |
|---|---:|---:|---:|
| `elevation` | 0.6571 | 0.3032 | 0.0636 |
| `NDVI_pre` | 0.6571 | 0.2978 | 0.0659 |
| `compactness` | 0.6571 | 0.2043 | 0.0577 |
| `elongation` | 0.6571 | 0.0489 | 0.0808 |
| `recovery` | 0.6571 | 0.0042 | 0.0078 |
| `rectangularity` | 0.6571 | 0.0035 | 0.0029 |
| `rdNDVI` | 0.6571 | 0.0028 | 0.0047 |
| `dNBR` | 0.6571 | 0.0012 | 0.0023 |
| `hand` | 0.6571 | 0.0008 | 0.0024 |
| `dNDVI` | 0.6571 | 0.0000 | 0.0000 |
