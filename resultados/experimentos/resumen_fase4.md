# Resumen Fase 4 (P8) — Experimento de precipitación en el modelo ML

Evaluado estrictamente en validación cruzada espacial sobre **`calibracion`** (`53` candidatos) con `CHIRPS` (base `2001–2025`). Regla prefijada (§12.4): adoptar solo si `ΔAP ≥ 0.03`, no empeora `P@10` y `|Spearman ρ| ≤ 0.70` respecto a `elevation` y `NDVI_pre`.

## 1. Comparativa de variantes

| ID | Variante | Vars | AP (PR) | ΔAP vs a | P@10 | F1 OOF | TP | FP | P (cal) | Redundante | Decisión |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| `F4-LLUVIA-a-cal` | Modelo base sin lluvia (24 variables) | 24 | 0.4794 | +0.0000 | 0.600 | 0.7059 | 6 | 4 | 0.6000 | no | **referencia_sin_lluvia** |
| `F4-LLUVIA-b-cal` | + 3 variables de lluvia (RAIN_FEATURES) | 27 | 0.4810 | +0.0016 | 0.500 | 0.7000 | 7 | 6 | 0.5440 | sí | **descartado** |
| `F4-LLUVIA-c-cal` | + solo percentil máximo de 5 d (rain5_pct_max_pair) | 25 | 0.4763 | -0.0030 | 0.500 | 0.6667 | 7 | 7 | 0.5000 | no | **descartado** |

## 2. Control de proxy regional (Spearman ρ en calibración)

| Variable | ρ vs elevación | ρ vs NDVI_pre | Redundante (|ρ| > 0,70) |
|---|---:|---:|---|
| `rain5_max_pair` | -0.86 | -0.199 | sí |
| `rain5_pct_max_pair` | 0.33 | -0.016 | no |
| `rain_days_p95_pair` | 0.065 | 0.271 | no |
| `rain_anom_pair` | -0.418 | 0.231 | no |

## 3. Dependencia parcial de `rain5_pct_max_pair` (modelo c en calibración)

| Percentil máximo 5 d | Probabilidad media predicha |
|---:|---:|
| 99.02 | 0.2364 |
| 99.06 | 0.1830 |
| 99.17 | 0.1830 |
| 99.2 | 0.1830 |
| 99.23 | 0.1830 |
| 99.38 | 0.1830 |
| 99.43 | 0.1830 |

## 4. Importancia por permutación espacial de variables de lluvia (variante b)

- `rain5_max_pair`: caída media AP = `0.0` (±`0.0`)
- `rain_days_p95_pair`: caída media AP = `0.0` (±`0.0`)
- `rain5_pct_max_pair`: caída media AP = `-0.0131` (±`0.0318`)
