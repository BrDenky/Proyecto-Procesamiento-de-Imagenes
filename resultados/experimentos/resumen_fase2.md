# Resumen de Fase 2 — Experimentos en Earth Engine (calibración)

**Mejor compuesto (E10):** `mediana` (sigmas por clase de pendiente: `{'mediana': [0.0462, 0.0403, 0.0287, 0.0287, 0.0289, 0.023], 'max_ndvi': [0.0462, 0.0345, 0.0286, 0.017, 0.0202, 0.0232], 'p75': [0.0346, 0.0345, 0.0228, 0.0202, 0.0202, 0.0202], 'p90': [0.0346, 0.0287, 0.0171, 0.0173, 0.0202, 0.0203]}`).

**Ganador Fase 2 (`E13-cs0.70-obs3`):** `mediana + E09 + cs_threshold=0.70, min_obs=3` → P=0.4959, R=0.0093, F1=0.0183, TP=7/9, FP=7.

## E10 · Compuestos (mediana, max_ndvi, p75, p90)

| id | cambio | TP | FP | FN | P | R | F1 | dF1_vs_v1 | aciertos_perdidos | nota |
|---|---|---|---|---|---|---|---|---|---|---|
| E10-mediana-v1B | composite=mediana sobre reglas v1 B | 6 | 27 | 3 | 0.1818 | 0.0081 | 0.0156 | 0.0000 | 0 | sin_cambio_visible=14/33 (42%); sigmas=[0.0462, 0.0403, 0.0287, 0.0287, 0.0289, 0.023] |
| E10-mediana-E09 | composite=mediana + E09 | 7 | 11 | 2 | 0.3850 | 0.0093 | 0.0182 | 0.0027 | 0 (ganados: 1) | sin_cambio_visible=6/18 (33%); sigmas=[0.0462, 0.0403, 0.0287, 0.0287, 0.0289, 0.023] |
| E10-max_ndvi-v1B | composite=max_ndvi sobre reglas v1 B | 1 | 12 | 8 | 0.0769 | 0.0014 | 0.0027 | -0.0129 | 5 | sin_cambio_visible=7/13 (54%); sigmas=[0.0462, 0.0345, 0.0286, 0.017, 0.0202, 0.0232] |
| E10-max_ndvi-E09 | composite=max_ndvi + E09 | 1 | 2 | 8 | 0.3333 | 0.0014 | 0.0027 | -0.0129 | 5 | sin_cambio_visible=1/3 (33%); sigmas=[0.0462, 0.0345, 0.0286, 0.017, 0.0202, 0.0232] |
| E10-p75-v1B | composite=p75 sobre reglas v1 B | 2 | 14 | 7 | 0.1250 | 0.0027 | 0.0053 | -0.0103 | 4 | sin_cambio_visible=7/16 (44%); sigmas=[0.0346, 0.0345, 0.0228, 0.0202, 0.0202, 0.0202] |
| E10-p75-E09 | composite=p75 + E09 | 2 | 3 | 7 | 0.4000 | 0.0027 | 0.0054 | -0.0102 | 4 | sin_cambio_visible=1/5 (20%); sigmas=[0.0346, 0.0345, 0.0228, 0.0202, 0.0202, 0.0202] |
| E10-p90-v1B | composite=p90 sobre reglas v1 B | 1 | 13 | 8 | 0.0714 | 0.0014 | 0.0027 | -0.0129 | 5 | sin_cambio_visible=6/14 (43%); sigmas=[0.0346, 0.0287, 0.0171, 0.0173, 0.0202, 0.0203] |
| E10-p90-E09 | composite=p90 + E09 | 1 | 2 | 8 | 0.3333 | 0.0014 | 0.0027 | -0.0129 | 5 | sin_cambio_visible=0/3 (0%); sigmas=[0.0346, 0.0287, 0.0171, 0.0173, 0.0202, 0.0203] |

## E11 · Persistencia como filtro (T25)

| id | cambio | TP | FP | FN | P | R | F1 | dF1_vs_v1 | aciertos_perdidos | nota |
|---|---|---|---|---|---|---|---|---|---|---|
| E11-mediana-rec0.3-si_hay_2021 | mediana + E09 + max_recovery<0.3 (si_hay_2021) | 1 | 4 | 8 | 0.1812 | 0.0012 | 0.0024 | -0.0132 | 6 (ganados: 1) | sin_cambio_visible=3/5 (60%) |
| E11-mediana-rec0.3-estricto | mediana + E09 + max_recovery<0.3 (estricto) | 1 | 3 | 8 | 0.2278 | 0.0012 | 0.0024 | -0.0132 | 6 (ganados: 1) | sin_cambio_visible=2/4 (50%) |
| E11-mediana-rec0.5-si_hay_2021 | mediana + E09 + max_recovery<0.5 (si_hay_2021) | 2 | 6 | 7 | 0.2391 | 0.0026 | 0.0051 | -0.0105 | 5 (ganados: 1) | sin_cambio_visible=4/8 (50%) |
| E11-mediana-rec0.5-estricto | mediana + E09 + max_recovery<0.5 (estricto) | 2 | 5 | 7 | 0.2738 | 0.0026 | 0.0051 | -0.0105 | 5 (ganados: 1) | sin_cambio_visible=3/7 (43%) |
| E11-mediana-rec0.7-si_hay_2021 | mediana + E09 + max_recovery<0.7 (si_hay_2021) | 4 | 9 | 5 | 0.3015 | 0.0053 | 0.0103 | -0.0052 | 3 (ganados: 1) | sin_cambio_visible=5/13 (38%) |
| E11-mediana-rec0.7-estricto | mediana + E09 + max_recovery<0.7 (estricto) | 4 | 8 | 5 | 0.3269 | 0.0053 | 0.0104 | -0.0052 | 3 (ganados: 1) | sin_cambio_visible=4/12 (33%) |

## E12 · Unidad mínima cartografiable (T24)

| id | cambio | TP | FP | FN | P | R | F1 | dF1_vs_v1 | aciertos_perdidos | nota |
|---|---|---|---|---|---|---|---|---|---|---|
| E12-mediana-mmu3 | mediana + E09 + min_patch_pixels=3 | 7 | 11 | 2 | 0.3850 | 0.0093 | 0.0182 | 0.0027 | 0 (ganados: 1) | area_A=10.17 km2; area_B_base=6.84 km2 |
| E12-mediana-mmu5 | mediana + E09 + min_patch_pixels=5 | 7 | 11 | 2 | 0.3850 | 0.0093 | 0.0182 | 0.0027 | 0 (ganados: 1) | area_A=8.50 km2; area_B_base=5.53 km2 |
| E12-mediana-mmu8 | mediana + E09 + min_patch_pixels=8 | 7 | 8 | 2 | 0.4625 | 0.0093 | 0.0183 | 0.0027 | 0 (ganados: 1) | area_A=7.10 km2; area_B_base=4.50 km2 |
| E12-mediana-mmu10 | mediana + E09 + min_patch_pixels=10 | 5 | 8 | 4 | 0.3791 | 0.0066 | 0.0130 | -0.0026 | 2 (ganados: 1) | area_A=6.34 km2; area_B_base=3.95 km2 |

## E13 · Sensibilidad de Cloud Score+ y min_obs (T3)

| id | cambio | TP | FP | FN | P | R | F1 | dF1_vs_v1 | aciertos_perdidos | nota |
|---|---|---|---|---|---|---|---|---|---|---|
| E13-cs0.50-obs3 | mediana + E09 + cs_threshold=0.50, min_obs=3 | 7 | 8 | 2 | 0.4625 | 0.0093 | 0.0183 | 0.0027 | 0 (ganados: 1) | cov2019=93.3%, cov2020=97.4%; sin_cambio_visible=5/15 (33%) |
| E13-cs0.60-obs3 | mediana + E09 + cs_threshold=0.60, min_obs=3 | 7 | 11 | 2 | 0.3850 | 0.0093 | 0.0182 | 0.0027 | 0 (ganados: 1) | cov2019=90.6%, cov2020=96.2%; sin_cambio_visible=6/18 (33%) |
| E13-cs0.65-obs3 | mediana + E09 + cs_threshold=0.65, min_obs=3 | 7 | 9 | 2 | 0.4334 | 0.0093 | 0.0183 | 0.0027 | 0 (ganados: 1) | cov2019=88.8%, cov2020=95.3%; sin_cambio_visible=4/16 (25%) |
| E13-cs0.70-obs3 | mediana + E09 + cs_threshold=0.70, min_obs=3 | 7 | 7 | 2 | 0.4959 | 0.0093 | 0.0183 | 0.0027 | 0 (ganados: 1) | cov2019=86.7%, cov2020=94.2%; sin_cambio_visible=3/14 (21%) |
| E13-cs0.60-obs2 | mediana + E09 + cs_threshold=0.60, min_obs=2 | 7 | 8 | 2 | 0.4625 | 0.0093 | 0.0183 | 0.0027 | 0 (ganados: 1) | cov2019=96.5%, cov2020=99.1%; sin_cambio_visible=5/15 (33%) |
| E13-cs0.60-obs5 | mediana + E09 + cs_threshold=0.60, min_obs=5 | 7 | 9 | 2 | 0.4334 | 0.0093 | 0.0183 | 0.0027 | 0 (ganados: 1) | cov2019=79.8%, cov2020=85.6%; sin_cambio_visible=4/16 (25%) |
