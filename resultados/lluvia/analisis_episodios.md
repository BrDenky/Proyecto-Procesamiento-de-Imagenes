# Análisis exploratorio por episodio de lluvia (Fase P7 · T27)

Resultados **exploratorios** con ventanas cortas antes/después alrededor de episodios extremos (`CHIRPS ≥ P95`), comparados contra el par anual correspondiente en la misma zona circular. La muestra estratificada independiente queda lista para fotointerpretación ciega.

- **Muestra del episodio:** Muestra independiente sorteada (30 puntos): `data\validacion\muestra_episodio_20240102.csv`

| Rol | Episodio | Pico | mm (5 d) | Ventana | Cob. S2 pre/post | Área B ep. (ha) | Área B par anual (ha) | SNGR eval. ep. | SNGR ep. | SNGR par | Azar radio B (%) |
|---|---|---|---:|---:|---|---:|---:|---|---|---|---:|
| prioritario_2023 | `EP-20240102-chirps` | 2024-01-02 | 310.64 | ±90 d | 48.5% / 75.8% | 7.93 | 36.0 | 0/11 | 0/11 | 5/11 | 0.0 |
| prioritario_2021 | `EP-20211211-chirps` | 2021-12-11 | 194.63 | ±90 d | 41.9% / 26.9% | 1.34 | 189.7 | 0/6 | 0/6 | 6/6 | None |
| prioritario_sngr | `EP-20230426-chirps` | 2023-04-26 | 182.79 | ±60 d | 89.2% / 97.2% | 539.61 | 240.2 | 5/8 | 3/8 | 5/8 | 11.8 |
| control_sin_sngr | `EP-20210127-chirps` | 2021-01-27 | 408.51 | ±90 d | 98.9% / 39.7% | 0.07 | 242.5 | 0/0 | 0/0 | None/0 | 0.0 |
| control_sin_sngr | `EP-20241229-chirps` | 2024-12-29 | 281.46 | ±90 d | 100.0% / 92.3% | 200.77 | 132.0 | 0/0 | 0/0 | None/0 | 0.0 |
