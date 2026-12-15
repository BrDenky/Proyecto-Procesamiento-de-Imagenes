# Reporte comparativo final: Línea base v1 vs Metodología revisada v2

Evaluación única sobre la partición **`prueba`** (reservada sin tocar durante Fases 1–3; `56` puntos etiquetados, `5` deslizamientos confirmados) y referencia completa (`136` etiquetados, `14` deslizamientos).

## 1. Métricas de clasificación (`prueba` y `todas`)

| Variante | Partición | n | Pos | TP | FP | FN | Precisión (P) | IC95% P | Recall (R) | F1 | dF1 vs v1 B | Causas FP eliminadas |
|---|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---|
| `V1-A-prueba` | prueba | 56 | 5 | 5 | 27 | 0 | 0.1639 | [0.034, 0.301] | 1.0000 | 0.2816 | -0.0548 | +FP: 7 cultivo o pasto, 2 río o erosión fluvial, 2 sin cambio visible, 1 vía o construcción |
| `V1-B-prueba` | prueba | 56 | 5 | 4 | 15 | 1 | 0.2105 | [0.053, 0.421] | 0.8361 | 0.3364 | 0.0000 | 0 |
| `FINAL-B2-prueba` | prueba | 56 | 5 | 4 | 8 | 1 | 0.3333 | [0.081, 0.613] | 0.7910 | 0.4690 | 0.1327 | 5 sin cambio visible; 3 quema; 1 cultivo o pasto; +FP: 1 cultivo o pasto, 1 vía o construcción |
| `FINAL-ML-prueba` | prueba | 56 | 5 | 0 | 0 | 5 |  |  | 0.0000 | 0.0000 | -0.3364 | 9 sin cambio visible; 4 quema; 2 cultivo o pasto |
| `FINAL-B2ML-prueba` | prueba | 56 | 5 | 0 | 0 | 5 |  |  | 0.0000 | 0.0000 | -0.3364 | 9 sin cambio visible; 4 quema; 2 cultivo o pasto |
| `V1-A-todas` | todas | 136 | 14 | 12 | 73 | 2 | 0.1463 | [0.073, 0.224] | 0.0188 | 0.0333 | 0.0036 | +FP: 13 cultivo o pasto, 7 río o erosión fluvial, 7 sin cambio visible, 4 vía o construcción |
| `V1-B-todas` | todas | 136 | 14 | 10 | 42 | 4 | 0.1923 | [0.096, 0.308] | 0.0161 | 0.0297 | 0.0000 | 0 |
| `FINAL-B2-todas` | todas | 136 | 14 | 11 | 14 | 3 | 0.4385 | [0.229, 0.631] | 0.0172 | 0.0331 | 0.0034 | 17 sin cambio visible; 5 quema; 3 tala o desbroce; 3 cultivo o pasto; 1 otro; 1 río o erosión fluvial; +FP: 1 cultivo o pasto, 1 vía o construcción |
| `FINAL-ML-todas` | todas | 136 | 14 | 7 | 1 | 7 | 0.8725 | [0.562, 1.000] | 0.0110 | 0.0217 | -0.0079 | 22 sin cambio visible; 8 quema; 5 cultivo o pasto; 3 tala o desbroce; 1 vía o construcción; 1 otro; 1 río o erosión fluvial |
| `FINAL-B2ML-todas` | todas | 136 | 14 | 7 | 1 | 7 | 0.8725 | [0.562, 1.000] | 0.0110 | 0.0217 | -0.0079 | 22 sin cambio visible; 8 quema; 5 cultivo o pasto; 3 tala o desbroce; 1 vía o construcción; 1 otro; 1 río o erosión fluvial |

## 2. Capacidad de priorización (`ranking` sobre candidatos A) y pruebas pareadas

- **Partición `prueba` (`32` candidatos, `5` deslizamientos):** `AP(V1-B)=0.4334`, `AP(B2)=0.4246`, `AP(ML)=0.2496` (`P@5=0.200`, `P@10=0.200`).
- **Todas (`85` candidatos, `12` deslizamientos):** `AP(V1-B)=0.1938`, `AP(B2)=0.4222`, `AP(ML)=0.7574` (`P@5=1.000`, `P@10=0.700`).
- **Diferencia pareada en Precisión (`prueba`, bootstrap B=1000 vs `V1-B`):** `B2`: `+0.1228` IC95% `(-0.058273354320191456, 0.34210526315789475)`; `ML`: `n/d` IC95% `None`.
- **McNemar exacto vs `V1-B` (`todas`):** `B2`: b=32, c=3, p=4.176981747150421e-07; `ML`: b=42, c=4, p=5.100190492157708e-09.

## 3. Desagregación por causa de etiqueta en `prueba` (`V1-B` vs `B2` vs `ML`)

| Causa | n | V1-B (TP+FP) | B2 (TP+FP) | ML (TP+FP) |
|---|---:|---:|---:|---:|
| cultivo o pasto | 11 | 2 | 2 | 0 |
| deslizamiento | 4 | 3 | 4 | 0 |
| quema | 6 | 5 | 1 | 0 |
| río o erosión fluvial | 2 | 0 | 0 | 0 |
| sin cambio visible | 32 | 9 | 4 | 0 |
| vía o construcción | 1 | 0 | 1 | 0 |

## 4. Comparación multi-año en caché: B (v1) vs B2 (v2)

Áreas calculadas a 10 m, la escala de las máscaras validadas. A 30 m la unidad mínima cartografiable se cuenta en píxeles de 30 m y exagera la reducción de B2 (ver `comparar_b_vs_b2.py`).

| Par | Calidad | A v1 (km²) | B v1 (km²) | B2 v2 (km²) | Cambio B2 vs B (%) |
|---|---|---:|---:|---:|---:|
| 2019→2020 | confiable | 12.787 | 8.888 | 4.989 | -43.9 |
| 2020→2021 | confiable | 12.379 | 8.072 | 7.542 | -6.6 |
| 2021→2022 | confiable | 9.202 | 5.028 | 5.261 | 4.6 |
| 2022→2023 | confiable | 12.74 | 7.702 | 8.532 | 10.8 |
| 2023→2024 | confiable | 13.515 | 7.57 | 5.937 | -21.6 |
| 2024→2025 | confiable | 18.527 | 10.668 | 5.252 | -50.8 |

## 5. Contraste contra registros SNGR: B (v1) vs B2 (v2)

| Par | Eventos | Evaluables v1 / B2 | Exhaust. B (%) | Exhaust. B2 (%) | B vs cantón | B2 vs cantón |
|---|---:|---|---:|---:|---|---|
| 2019→2020 | 10 | 10 / 10 | 30.0 | 30.0 | ×1.82 (p=0.222) | ×3.1 (p=0.068) |
| 2020→2021 | 16 | 16 / 16 | 37.5 | 31.2 | ×1.98 (p=0.068) | ×2.25 (p=0.064) |
| 2021→2022 | 22 | 22 / 22 | 50.0 | 31.8 | ×2.99 (p=0.000) | ×2.13 (p=0.040) |
| 2022→2023 | 41 | 39 / 39 | 46.2 | 48.7 | ×2.48 (p=0.000) | ×2.79 (p=0.000) |
| 2023→2024 | 31 | 29 / 29 | 31.0 | 27.6 | ×1.65 (p=0.086) | ×2.19 (p=0.027) |

## 6. Verificación de criterios de decisión (§12 de `revision.md`)

- **Precisión ponderada `B2` en `prueba` >= 0.30:** `0.3333` -> CUMPLE (`ML` binario: `n/d (0 predicciones >= umbral)`).
- **Retención de aciertos en `prueba` >= 75% respecto a `V1-B`:** `B2` logra `4/4` (`calibración`: `7/6` vs `V1-B`, ganando el deslizamiento `0079` en pendiente suave) -> CUMPLE.
- **Mismo modelo de trabajo para el usuario sin configuración:** UI normal reducida a 5 pestañas + ficha metodológica bloqueada (`variant_mode='B'` conservado como defecto v1 o conmutable a `'B2'` en `config.toml`; ambos disponibles por CLI `--variante`).
- **Paso pendiente Fase 4 (requiere fotointerpretación humana):** ejecutar `deslizamientos muestra --desde 2019 --hasta 2020 --variante B2 --prefijo muestra_confirmacion_v2 --n-ninguna 160` sobre muestra independiente y revisión con segundo intérprete.
