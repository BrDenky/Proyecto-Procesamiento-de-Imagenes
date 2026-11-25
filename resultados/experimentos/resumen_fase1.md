# Resumen de Fase 1 — Filtros de contexto fuera de línea (calibración)

Total de corridas registradas en Fase 1: **84** (partición `calibracion`, n=80 etiquetados, 9 deslizamientos totales / 7 dentro de A).

**Mejor combinación (`E09-combo-01`):** `slope_p90_30m > 17.0°`, `NDVI_pre > 0.4`, `HAND >= 0 m`, `JRC margin = 20`, `DW crops <= 0.3`, `quema = modis+dnbr0.15_e2600`, `min_drop = -0.15` → **P = 0.385**, **TP = 7/9** (7/7 de A), **FP = 11**.

## E01 · NDVI previo mínimo (T13)

| id | cambio | TP | FP | FN | P | R | F1 | F2 | dF1_vs_v1 | causas_eliminadas | aciertos_perdidos |
|---|---|---|---|---|---|---|---|---|---|---|---|
| E01-ndvi_pre-0.40 | ndvi_pre_min=0.40 | 6 | 27 | 3 | 0.1818 | 0.0081 | 0.0156 | 0.0100 | 0.0000 | 0 | 0 |
| E01-ndvi_pre-0.50 | ndvi_pre_min=0.50 | 6 | 27 | 3 | 0.1818 | 0.0081 | 0.0156 | 0.0100 | 0.0000 | 0 | 0 |
| E01-ndvi_pre-0.55 | ndvi_pre_min=0.55 | 6 | 26 | 3 | 0.1875 | 0.0081 | 0.0156 | 0.0101 | 0.0000 | 1 cultivo o pasto | 0 |
| E01-ndvi_pre-0.60 | ndvi_pre_min=0.60 | 6 | 25 | 3 | 0.1935 | 0.0081 | 0.0156 | 0.0101 | 0.0000 | 1 cultivo o pasto; 1 sin cambio visible | 0 |
| E01-ndvi_pre-0.65 | ndvi_pre_min=0.65 | 6 | 23 | 3 | 0.2069 | 0.0081 | 0.0156 | 0.0101 | 0.0001 | 3 sin cambio visible; 1 cultivo o pasto | 0 |

## E02 · HAND mínimo (T15)

| id | cambio | TP | FP | FN | P | R | F1 | F2 | dF1_vs_v1 | causas_eliminadas | aciertos_perdidos |
|---|---|---|---|---|---|---|---|---|---|---|---|
| E02-hand-0m | hand_min_m=0 | 6 | 27 | 3 | 0.1818 | 0.0081 | 0.0156 | 0.0100 | 0.0000 | 0 | 0 |
| E02-hand-3m | hand_min_m=3 | 5 | 27 | 4 | 0.1562 | 0.0068 | 0.0130 | 0.0084 | -0.0026 | 0 | 1 |
| E02-hand-5m | hand_min_m=5 | 5 | 27 | 4 | 0.1562 | 0.0068 | 0.0130 | 0.0084 | -0.0026 | 0 | 1 |
| E02-hand-10m | hand_min_m=10 | 5 | 27 | 4 | 0.1562 | 0.0068 | 0.0130 | 0.0084 | -0.0026 | 0 | 1 |
| E02-hand-15m | hand_min_m=15 | 5 | 26 | 4 | 0.1613 | 0.0068 | 0.0130 | 0.0084 | -0.0026 | 1 cultivo o pasto | 1 |

## E03 · Agua superficial JRC (T16)

| id | cambio | TP | FP | FN | P | R | F1 | F2 | dF1_vs_v1 | causas_eliminadas | aciertos_perdidos |
|---|---|---|---|---|---|---|---|---|---|---|---|
| E03-jrc-0m | jrc_margin_m=0 | 6 | 26 | 3 | 0.1875 | 0.0081 | 0.0156 | 0.0101 | 0.0000 | 1 río o erosión fluvial | 0 |
| E03-jrc-20m | jrc_margin_m=20 | 6 | 26 | 3 | 0.1875 | 0.0081 | 0.0156 | 0.0101 | 0.0000 | 1 río o erosión fluvial | 0 |
| E03-jrc-30m | jrc_margin_m=30 | 6 | 26 | 3 | 0.1875 | 0.0081 | 0.0156 | 0.0101 | 0.0000 | 1 río o erosión fluvial | 0 |

## E04 · Cultivos con Dynamic World (T17)

| id | cambio | TP | FP | FN | P | R | F1 | F2 | dF1_vs_v1 | causas_eliminadas | aciertos_perdidos |
|---|---|---|---|---|---|---|---|---|---|---|---|
| E04-dw-par-0.3 | dw_crops_pair <= 0.30 | 6 | 26 | 3 | 0.1875 | 0.0081 | 0.0156 | 0.0101 | 0.0000 | 1 cultivo o pasto | 0 |
| E04-dw-par-0.4 | dw_crops_pair <= 0.40 | 6 | 27 | 3 | 0.1818 | 0.0081 | 0.0156 | 0.0100 | 0.0000 | 0 | 0 |
| E04-dw-par-0.5 | dw_crops_pair <= 0.50 | 6 | 27 | 3 | 0.1818 | 0.0081 | 0.0156 | 0.0100 | 0.0000 | 0 | 0 |
| E04-dw-pre-0.3 | dw_crops_pre <= 0.30 | 6 | 26 | 3 | 0.1875 | 0.0081 | 0.0156 | 0.0101 | 0.0000 | 1 cultivo o pasto | 0 |
| E04-dw-pre-0.4 | dw_crops_pre <= 0.40 | 6 | 26 | 3 | 0.1875 | 0.0081 | 0.0156 | 0.0101 | 0.0000 | 1 cultivo o pasto | 0 |
| E04-dw-pre-0.5 | dw_crops_pre <= 0.50 | 6 | 27 | 3 | 0.1818 | 0.0081 | 0.0156 | 0.0100 | 0.0000 | 0 | 0 |

## E05 · Pendiente P90 / máx vs píxel (T14)

| id | cambio | TP | FP | FN | P | R | F1 | F2 | dF1_vs_v1 | causas_eliminadas | aciertos_perdidos |
|---|---|---|---|---|---|---|---|---|---|---|---|
| E05-slope-12 | slope > 12° | 7 | 30 | 2 | 0.1884 | 0.0093 | 0.0178 | 0.0115 | 0.0022 | +FP: 2 sin cambio visible, 1 cultivo o pasto | 0 (ganados: 1) |
| E05-slope-15 | slope > 15° | 6 | 27 | 3 | 0.1818 | 0.0081 | 0.0156 | 0.0100 | 0.0000 | 0 | 0 |
| E05-slope-17 | slope > 17° | 5 | 23 | 4 | 0.1786 | 0.0068 | 0.0131 | 0.0084 | -0.0025 | 1 sin cambio visible; 1 vía o construcción; 1 tala o desbroce; 1 quema | 1 |
| E05-slope-20 | slope > 20° | 3 | 21 | 6 | 0.1250 | 0.0041 | 0.0079 | 0.0050 | -0.0077 | 2 quema; 1 sin cambio visible; 1 vía o construcción; 1 tala o desbroce; 1 cultivo o pasto | 3 |
| E05-slope_p90_30m-12 | slope_p90_30m > 12° | 7 | 33 | 2 | 0.1757 | 0.0093 | 0.0177 | 0.0115 | 0.0022 | +FP: 5 sin cambio visible, 1 cultivo o pasto | 0 (ganados: 1) |
| E05-slope_p90_30m-15 | slope_p90_30m > 15° | 7 | 30 | 2 | 0.1884 | 0.0093 | 0.0178 | 0.0115 | 0.0022 | +FP: 3 sin cambio visible | 0 (ganados: 1) |
| E05-slope_p90_30m-17 | slope_p90_30m > 17° | 7 | 29 | 2 | 0.1931 | 0.0093 | 0.0178 | 0.0115 | 0.0022 | +FP: 2 sin cambio visible | 0 (ganados: 1) |
| E05-slope_p90_30m-20 | slope_p90_30m > 20° | 6 | 27 | 3 | 0.1802 | 0.0080 | 0.0153 | 0.0099 | -0.0003 | 1 tala o desbroce; 1 quema; +FP: 2 sin cambio visible | 1 (ganados: 1) |
| E05-slope_max_30m-12 | slope_max_30m > 12° | 7 | 33 | 2 | 0.1757 | 0.0093 | 0.0177 | 0.0115 | 0.0022 | +FP: 5 sin cambio visible, 1 cultivo o pasto | 0 (ganados: 1) |
| E05-slope_max_30m-15 | slope_max_30m > 15° | 7 | 32 | 2 | 0.1797 | 0.0093 | 0.0177 | 0.0115 | 0.0022 | +FP: 4 sin cambio visible, 1 cultivo o pasto | 0 (ganados: 1) |
| E05-slope_max_30m-17 | slope_max_30m > 17° | 7 | 30 | 2 | 0.1884 | 0.0093 | 0.0178 | 0.0115 | 0.0022 | +FP: 3 sin cambio visible | 0 (ganados: 1) |
| E05-slope_max_30m-20 | slope_max_30m > 20° | 6 | 28 | 3 | 0.1755 | 0.0080 | 0.0153 | 0.0099 | -0.0003 | 1 tala o desbroce; 1 quema; +FP: 3 sin cambio visible | 1 (ganados: 1) |

## E06 · Quemas (MODIS, dNBR, elevación) (T7, T19, T21)

| id | cambio | TP | FP | FN | P | R | F1 | F2 | dF1_vs_v1 | causas_eliminadas | aciertos_perdidos |
|---|---|---|---|---|---|---|---|---|---|---|---|
| E06-modis | exclude_burned=True (MODIS) | 6 | 21 | 3 | 0.2222 | 0.0081 | 0.0157 | 0.0101 | 0.0001 | 5 sin cambio visible; 1 tala o desbroce | 0 |
| E06-dnbr-0.10 | dNBR > 0.10 excluido | 1 | 2 | 8 | 0.3333 | 0.0014 | 0.0027 | 0.0017 | -0.0129 | 12 sin cambio visible; 4 quema; 3 tala o desbroce; 3 cultivo o pasto; 1 vía o construcción; 1 otro; 1 río o erosión fluvial | 5 |
| E06-dnbr-0.15 | dNBR > 0.15 excluido | 1 | 3 | 8 | 0.2500 | 0.0014 | 0.0027 | 0.0017 | -0.0129 | 12 sin cambio visible; 4 quema; 3 tala o desbroce; 3 cultivo o pasto; 1 vía o construcción; 1 otro | 5 |
| E06-dnbr-0.27 | dNBR > 0.27 excluido | 3 | 9 | 6 | 0.2500 | 0.0041 | 0.0080 | 0.0051 | -0.0076 | 9 sin cambio visible; 4 quema; 2 tala o desbroce; 1 vía o construcción; 1 otro; 1 cultivo o pasto | 3 |
| E06-dnbr-0.15-elev2600 | dNBR > 0.15 y elev >= 2600 m | 6 | 13 | 3 | 0.3158 | 0.0081 | 0.0158 | 0.0101 | 0.0003 | 8 sin cambio visible; 3 tala o desbroce; 2 quema; 1 otro | 0 |
| E06-dnbr-0.27-elev2600 | dNBR > 0.27 y elev >= 2600 m | 6 | 14 | 3 | 0.3000 | 0.0081 | 0.0158 | 0.0101 | 0.0003 | 8 sin cambio visible; 2 tala o desbroce; 2 quema; 1 otro | 0 |
| E06-dnbr-0.15-elev2800 | dNBR > 0.15 y elev >= 2800 m | 6 | 17 | 3 | 0.2609 | 0.0081 | 0.0158 | 0.0101 | 0.0002 | 7 sin cambio visible; 1 tala o desbroce; 1 otro; 1 quema | 0 |
| E06-modis-dnbr0.15-e2600 | MODIS + dNBR > 0.15 & elev >= 2600 | 6 | 13 | 3 | 0.3158 | 0.0081 | 0.0158 | 0.0101 | 0.0003 | 8 sin cambio visible; 3 tala o desbroce; 2 quema; 1 otro | 0 |
| E06-elev2600 | elevacion < 2600 m | 6 | 12 | 3 | 0.3333 | 0.0081 | 0.0159 | 0.0101 | 0.0003 | 9 sin cambio visible; 3 tala o desbroce; 2 quema; 1 otro | 0 |
| E06-elev2800 | elevacion < 2800 m | 6 | 17 | 3 | 0.2609 | 0.0081 | 0.0158 | 0.0101 | 0.0002 | 7 sin cambio visible; 1 tala o desbroce; 1 otro; 1 quema | 0 |

## E07 · Umbral adaptativo k y piso mínimo (T10)

| id | cambio | TP | FP | FN | P | R | F1 | F2 | dF1_vs_v1 | causas_eliminadas | aciertos_perdidos |
|---|---|---|---|---|---|---|---|---|---|---|---|
| E07-k-4.5 | adaptive_k=4.5, min_drop=-0.15 | 6 | 27 | 3 | 0.1818 | 0.0081 | 0.0156 | 0.0100 | 0.0000 | 0 | 0 |
| E07-k-5.0 | adaptive_k=5.0, min_drop=-0.15 | 6 | 27 | 3 | 0.1818 | 0.0081 | 0.0156 | 0.0100 | 0.0000 | 0 | 0 |
| E07-k-5.5 | adaptive_k=5.5, min_drop=-0.15 | 6 | 27 | 3 | 0.1818 | 0.0081 | 0.0156 | 0.0100 | 0.0000 | 0 | 0 |
| E07-k-6.0 | adaptive_k=6.0, min_drop=-0.15 | 5 | 24 | 4 | 0.1724 | 0.0068 | 0.0130 | 0.0084 | -0.0025 | 2 sin cambio visible; 1 cultivo o pasto | 1 |
| E07-k-6.5 | adaptive_k=6.5, min_drop=-0.15 | 4 | 16 | 5 | 0.2000 | 0.0054 | 0.0106 | 0.0067 | -0.0050 | 4 sin cambio visible; 3 cultivo o pasto; 2 quema; 1 tala o desbroce; 1 vía o construcción | 2 |
| E07-k-7.0 | adaptive_k=7.0, min_drop=-0.15 | 4 | 14 | 5 | 0.2222 | 0.0054 | 0.0106 | 0.0067 | -0.0050 | 5 sin cambio visible; 3 quema; 3 cultivo o pasto; 1 tala o desbroce; 1 vía o construcción | 2 |
| E07-drop--0.150 | adaptive_k=5.5, min_drop=-0.150 | 6 | 27 | 3 | 0.1818 | 0.0081 | 0.0156 | 0.0100 | 0.0000 | 0 | 0 |
| E07-drop--0.175 | adaptive_k=5.5, min_drop=-0.175 | 5 | 23 | 4 | 0.1786 | 0.0068 | 0.0131 | 0.0084 | -0.0025 | 3 sin cambio visible; 1 cultivo o pasto | 1 |
| E07-drop--0.200 | adaptive_k=5.5, min_drop=-0.200 | 4 | 14 | 5 | 0.2222 | 0.0054 | 0.0106 | 0.0067 | -0.0050 | 5 sin cambio visible; 3 quema; 3 cultivo o pasto; 1 tala o desbroce; 1 vía o construcción | 2 |
| E07-drop--0.225 | adaptive_k=5.5, min_drop=-0.225 | 3 | 9 | 6 | 0.2500 | 0.0041 | 0.0080 | 0.0051 | -0.0076 | 8 sin cambio visible; 4 quema; 3 cultivo o pasto; 2 tala o desbroce; 1 vía o construcción | 3 |
| E07-drop--0.250 | adaptive_k=5.5, min_drop=-0.250 | 3 | 6 | 6 | 0.3333 | 0.0041 | 0.0080 | 0.0051 | -0.0075 | 11 sin cambio visible; 4 quema; 3 cultivo o pasto; 2 tala o desbroce; 1 vía o construcción | 3 |
| E07-drop--0.300 | adaptive_k=5.5, min_drop=-0.300 | 1 | 4 | 8 | 0.2000 | 0.0014 | 0.0027 | 0.0017 | -0.0129 | 11 sin cambio visible; 4 quema; 3 cultivo o pasto; 2 tala o desbroce; 1 vía o construcción; 1 otro; 1 río o erosión fluvial | 5 |
| E07-drop--0.350 | adaptive_k=5.5, min_drop=-0.350 | 1 | 4 | 8 | 0.2000 | 0.0014 | 0.0027 | 0.0017 | -0.0129 | 11 sin cambio visible; 4 quema; 3 cultivo o pasto; 2 tala o desbroce; 1 vía o construcción; 1 otro; 1 río o erosión fluvial | 5 |

## E08 · Índices alternativos, recurrencia y dBSI (T5, T6, T8, T18)

| id | cambio | TP | FP | FN | P | R | F1 | F2 | dF1_vs_v1 | causas_eliminadas | aciertos_perdidos |
|---|---|---|---|---|---|---|---|---|---|---|---|
| E08-rdNDVI--0.08 | rdNDVI < -0.08 (sobre A + contexto B) | 6 | 27 | 3 | 0.1818 | 0.0081 | 0.0156 | 0.0100 | 0.0000 | 0 | 0 |
| E08-rdNDVI--0.10 | rdNDVI < -0.10 (sobre A + contexto B) | 6 | 27 | 3 | 0.1818 | 0.0081 | 0.0156 | 0.0100 | 0.0000 | 0 | 0 |
| E08-rdNDVI--0.12 | rdNDVI < -0.12 (sobre A + contexto B) | 6 | 27 | 3 | 0.1818 | 0.0081 | 0.0156 | 0.0100 | 0.0000 | 0 | 0 |
| E08-rdNDVI--0.15 | rdNDVI < -0.15 (sobre A + contexto B) | 4 | 24 | 5 | 0.1429 | 0.0054 | 0.0104 | 0.0067 | -0.0051 | 3 sin cambio visible | 2 |
| E08-rdNDVI--0.18 | rdNDVI < -0.18 (sobre A + contexto B) | 3 | 13 | 6 | 0.1875 | 0.0041 | 0.0080 | 0.0051 | -0.0076 | 5 sin cambio visible; 4 quema; 2 tala o desbroce; 2 cultivo o pasto; 1 vía o construcción | 3 |
| E08-rdNDVI--0.20 | rdNDVI < -0.20 (sobre A + contexto B) | 3 | 10 | 6 | 0.2308 | 0.0041 | 0.0080 | 0.0051 | -0.0076 | 7 sin cambio visible; 4 quema; 3 cultivo o pasto; 2 tala o desbroce; 1 vía o construcción | 3 |
| E08-rdNDVI--0.25 | rdNDVI < -0.25 (sobre A + contexto B) | 1 | 5 | 8 | 0.1667 | 0.0014 | 0.0027 | 0.0017 | -0.0129 | 11 sin cambio visible; 4 quema; 3 cultivo o pasto; 2 tala o desbroce; 1 vía o construcción; 1 otro | 5 |
| E08-dMSAVI--0.10 | dMSAVI < -0.10 (sobre A + contexto B) | 6 | 27 | 3 | 0.1818 | 0.0081 | 0.0156 | 0.0100 | 0.0000 | 0 | 0 |
| E08-dMSAVI--0.15 | dMSAVI < -0.15 (sobre A + contexto B) | 6 | 21 | 3 | 0.2222 | 0.0081 | 0.0157 | 0.0101 | 0.0001 | 3 cultivo o pasto; 1 vía o construcción; 1 sin cambio visible; 1 quema | 0 |
| E08-dMSAVI--0.20 | dMSAVI < -0.20 (sobre A + contexto B) | 3 | 13 | 6 | 0.1875 | 0.0041 | 0.0080 | 0.0051 | -0.0076 | 6 sin cambio visible; 3 quema; 3 cultivo o pasto; 1 tala o desbroce; 1 vía o construcción | 3 |
| E08-dMSAVI--0.25 | dMSAVI < -0.25 (sobre A + contexto B) | 2 | 4 | 7 | 0.3333 | 0.0027 | 0.0054 | 0.0034 | -0.0102 | 12 sin cambio visible; 4 quema; 3 cultivo o pasto; 2 tala o desbroce; 1 vía o construcción; 1 otro | 4 |
| E08-dNDMI--0.10 | dNDMI < -0.10 (sobre A + contexto B) | 6 | 25 | 3 | 0.1935 | 0.0081 | 0.0156 | 0.0101 | 0.0000 | 2 sin cambio visible | 0 |
| E08-dNDMI--0.15 | dNDMI < -0.15 (sobre A + contexto B) | 5 | 25 | 4 | 0.1667 | 0.0068 | 0.0130 | 0.0084 | -0.0025 | 2 sin cambio visible | 1 |
| E08-dNDMI--0.20 | dNDMI < -0.20 (sobre A + contexto B) | 3 | 19 | 6 | 0.1364 | 0.0041 | 0.0079 | 0.0050 | -0.0077 | 4 sin cambio visible; 2 cultivo o pasto; 1 tala o desbroce; 1 río o erosión fluvial | 3 |
| E08-dNDMI--0.25 | dNDMI < -0.25 (sobre A + contexto B) | 3 | 14 | 6 | 0.1765 | 0.0041 | 0.0079 | 0.0051 | -0.0076 | 6 sin cambio visible; 3 cultivo o pasto; 2 quema; 1 tala o desbroce; 1 río o erosión fluvial | 3 |
| E08-dNDVI--0.15 | dNDVI < -0.15 (sobre A + contexto B) | 6 | 27 | 3 | 0.1818 | 0.0081 | 0.0156 | 0.0100 | 0.0000 | 0 | 0 |
| E08-dNDVI--0.20 | dNDVI < -0.20 (sobre A + contexto B) | 4 | 14 | 5 | 0.2222 | 0.0054 | 0.0106 | 0.0067 | -0.0050 | 5 sin cambio visible; 3 quema; 3 cultivo o pasto; 1 tala o desbroce; 1 vía o construcción | 2 |
| E08-dNDVI--0.25 | dNDVI < -0.25 (sobre A + contexto B) | 3 | 6 | 6 | 0.3333 | 0.0041 | 0.0080 | 0.0051 | -0.0075 | 11 sin cambio visible; 4 quema; 3 cultivo o pasto; 2 tala o desbroce; 1 vía o construcción | 3 |
| E08-dNDVI--0.30 | dNDVI < -0.30 (sobre A + contexto B) | 1 | 4 | 8 | 0.2000 | 0.0014 | 0.0027 | 0.0017 | -0.0129 | 11 sin cambio visible; 4 quema; 3 cultivo o pasto; 2 tala o desbroce; 1 vía o construcción; 1 otro; 1 río o erosión fluvial | 5 |
| E08-recB-lt2 | recurrence_b < 2 | 4 | 24 | 5 | 0.1429 | 0.0054 | 0.0104 | 0.0067 | -0.0051 | 1 sin cambio visible; 1 río o erosión fluvial; 1 cultivo o pasto | 2 |
| E08-recB-lt3 | recurrence_b < 3 | 6 | 27 | 3 | 0.1818 | 0.0081 | 0.0156 | 0.0100 | 0.0000 | 0 | 0 |
| E08-dBSI-gt0.05 | B + dBSI > 0.05 | 6 | 27 | 3 | 0.1818 | 0.0081 | 0.0156 | 0.0100 | 0.0000 | 0 | 0 |
| E08-dBSI-gt0.10 | B + dBSI > 0.10 | 6 | 26 | 3 | 0.1875 | 0.0081 | 0.0156 | 0.0101 | 0.0000 | 1 sin cambio visible | 0 |
| E08-dBSI-gt0.15 | B + dBSI > 0.15 | 5 | 25 | 4 | 0.1667 | 0.0068 | 0.0130 | 0.0084 | -0.0025 | 2 sin cambio visible | 1 |
| E08-dBSI-gt0.20 | B + dBSI > 0.20 | 4 | 18 | 5 | 0.1818 | 0.0054 | 0.0105 | 0.0067 | -0.0050 | 5 sin cambio visible; 2 cultivo o pasto; 1 tala o desbroce; 1 río o erosión fluvial | 2 |

## E09 · Mejores combinaciones en rejilla (calibración)

| id | cambio | TP | FP | FN | P | R | F1 | F2 | dF1_vs_v1 | causas_eliminadas | aciertos_perdidos |
|---|---|---|---|---|---|---|---|---|---|---|---|
| E09-combo-01 | slope_p90_30m>17.0°, NDVIpre>0.4, HAND>=0, JRC=20, DW<=0.3, quema=modis+dnbr0.15_e2600, drop<=-0.15 | 7 | 11 | 2 | 0.3850 | 0.0093 | 0.0182 | 0.0116 | 0.0027 | 8 sin cambio visible; 3 tala o desbroce; 2 quema; 1 otro; 1 río o erosión fluvial; 1 cultivo o pasto | 0 (ganados: 1) |
| E09-combo-02 | slope_p90_30m>15.0°, NDVIpre>0.4, HAND>=0, JRC=20, DW<=0.3, quema=modis+dnbr0.15_e2600, drop<=-0.15 | 7 | 12 | 2 | 0.3668 | 0.0093 | 0.0182 | 0.0116 | 0.0026 | 8 sin cambio visible; 3 tala o desbroce; 2 quema; 1 otro; 1 río o erosión fluvial; 1 cultivo o pasto; +FP: 1 sin cambio visible | 0 (ganados: 1) |
| E09-combo-03 | slope_p90_30m>17.0°, NDVIpre>0.4, HAND>=0, JRC=20, DW<=None, quema=modis+dnbr0.15_e2600, drop<=-0.15 | 7 | 12 | 2 | 0.3646 | 0.0093 | 0.0182 | 0.0116 | 0.0026 | 8 sin cambio visible; 3 tala o desbroce; 2 quema; 1 otro; 1 río o erosión fluvial | 0 (ganados: 1) |
| E09-combo-04 | slope_p90_30m>15.0°, NDVIpre>0.4, HAND>=0, JRC=20, DW<=None, quema=modis+dnbr0.15_e2600, drop<=-0.15 | 7 | 13 | 2 | 0.3483 | 0.0093 | 0.0182 | 0.0116 | 0.0026 | 8 sin cambio visible; 3 tala o desbroce; 2 quema; 1 otro; 1 río o erosión fluvial; +FP: 1 sin cambio visible | 0 (ganados: 1) |
| E09-combo-05 | slope_p90_30m>17.0°, NDVIpre>0.4, HAND>=0, JRC=20, DW<=None, quema=modis+dnbr0.27_e2600, drop<=-0.15 | 7 | 13 | 2 | 0.3462 | 0.0093 | 0.0182 | 0.0116 | 0.0026 | 8 sin cambio visible; 2 tala o desbroce; 2 quema; 1 otro; 1 río o erosión fluvial | 0 (ganados: 1) |

## Desagregación de la mejor regla Fase 1 (partición calibración)

### Por estrato

| estrato | n | positivos | TP | FP | FN | TN | precision_conteo |
|---|---|---|---|---|---|---|---|
| ninguna variante | 27 | 2 | 0 | 0 | 2 | 25 | None |
| solo variante A | 20 | 1 | 1 | 0 | 0 | 19 | 1.0 |
| variantes A y B | 33 | 6 | 6 | 11 | 0 | 16 | 0.3529 |

### Por pendiente

| pendiente | n | positivos | TP | FP | FN | TN | precision_conteo |
|---|---|---|---|---|---|---|---|
| 25–35° | 16 | 2 | 2 | 4 | 0 | 10 | 0.3333 |
| ≥35° | 16 | 2 | 1 | 2 | 1 | 12 | 0.3333 |
| 15–25° | 22 | 3 | 3 | 5 | 0 | 14 | 0.375 |
| 0–5° | 8 | 0 | 0 | 0 | 0 | 8 | None |
| 5–15° | 18 | 2 | 1 | 0 | 1 | 16 | 1.0 |

### Por elevacion

| elevacion | n | positivos | TP | FP | FN | TN | precision_conteo |
|---|---|---|---|---|---|---|---|
| 1000–2000 m | 23 | 7 | 7 | 7 | 0 | 9 | 0.5 |
| ≥2600 m | 30 | 1 | 0 | 1 | 1 | 28 | 0.0 |
| 2000–2600 m | 12 | 0 | 0 | 3 | 0 | 9 | 0.0 |
| <1000 m | 15 | 1 | 0 | 0 | 1 | 14 | None |

### Por iige

| iige | n | positivos | TP | FP | FN | TN | precision_conteo |
|---|---|---|---|---|---|---|---|
| Muy alta | 21 | 2 | 2 | 6 | 0 | 13 | 0.25 |
| Alta | 34 | 5 | 5 | 4 | 0 | 25 | 0.5556 |
| Baja | 9 | 2 | 0 | 0 | 2 | 7 | None |
| Media | 12 | 0 | 0 | 1 | 0 | 11 | 0.0 |
| Muy baja | 4 | 0 | 0 | 0 | 0 | 4 | None |

### Por causa

| causa | n | positivos | TP | FP | FN | TN | precision_conteo |
|---|---|---|---|---|---|---|---|
| quema | 5 | 0 | 0 | 2 | 0 | 3 | 0.0 |
| sin cambio visible | 38 | 0 | 0 | 6 | 0 | 32 | 0.0 |
| cultivo o pasto | 12 | 0 | 0 | 2 | 0 | 10 | 0.0 |
| deslizamiento | 9 | 9 | 7 | 0 | 2 | 0 | 1.0 |
| vía o construcción | 5 | 0 | 0 | 1 | 0 | 4 | 0.0 |
| río o erosión fluvial | 7 | 0 | 0 | 0 | 0 | 7 | None |
| tala o desbroce | 3 | 0 | 0 | 0 | 0 | 3 | None |
| otro | 1 | 0 | 0 | 0 | 0 | 1 | None |
