import pytest

from deslizamientos.config import (
    DEFAULT_CONFIG_PATH,
    ConfigError,
    DetectionConfig,
    PeriodConfig,
    QualityConfig,
    Sentinel1Config,
    Settings,
    load_settings,
)


def test_project_config_file_loads_and_matches_notebook_defaults():
    settings = load_settings(DEFAULT_CONFIG_PATH)
    assert settings.periodo.years == tuple(range(2018, 2026))
    assert settings.deteccion.ndvi_drop == -0.25
    assert settings.deteccion.slope_min_deg == 15
    assert settings.sentinel2.cloud_prob_thresh == 40


def test_env_project_overrides_file(monkeypatch):
    monkeypatch.setenv("EE_PROJECT", "mi-proyecto")
    assert load_settings(DEFAULT_CONFIG_PATH).gee.project == "mi-proyecto"


def test_missing_file_falls_back_to_defaults(tmp_path, monkeypatch):
    monkeypatch.delenv("EE_PROJECT", raising=False)
    assert load_settings(tmp_path / "no_existe.toml") == Settings()


def test_unknown_keys_are_rejected():
    with pytest.raises(ConfigError, match="desconocidas"):
        Settings.from_dict({"deteccion": {"ndvi_dorp": -0.3}})
    with pytest.raises(ConfigError, match="Secciones"):
        Settings.from_dict({"detecion": {}})


@pytest.mark.parametrize(
    "factory",
    [
        lambda: DetectionConfig(ndvi_drop=0.2),
        lambda: DetectionConfig(slope_min_deg=95),
        lambda: DetectionConfig(stats_scale=15),
        lambda: QualityConfig(reliable_coverage=0.4, caution_coverage=0.6),
        lambda: PeriodConfig(2016, 2020),
        lambda: PeriodConfig(2020, 2020),
        lambda: Sentinel1Config(orbit_pass="BOTH"),
    ],
)
def test_invalid_values_raise(factory):
    with pytest.raises(ConfigError):
        factory()


def test_settings_are_hashable_for_caching():
    assert hash(Settings()) == hash(Settings())
    assert Settings() != Settings.from_dict({"deteccion": {"ndvi_drop": -0.3}})


def test_threshold_mode_validation():
    import pytest

    from deslizamientos.config import (
        AppConfig,
        ConfigError,
        DetectionConfig,
        Sentinel2Config,
        VariantB2Config,
    )

    assert DetectionConfig().threshold_mode == "adaptativo"
    assert DetectionConfig().adaptive_k == 5.5
    assert DetectionConfig().variant_mode == "B"
    assert Sentinel2Config().composite == "mediana"
    assert AppConfig().modo_avanzado is False
    assert VariantB2Config().composite in ("mediana", "max_ndvi", "p75", "p90")
    for bad in (
        {"threshold_mode": "otro"},
        {"adaptive_k": 0},
        {"adaptive_min_drop": 0.1},
        {"variant_mode": "C"},
    ):
        with pytest.raises(ConfigError):
            DetectionConfig(**bad)
    with pytest.raises(ConfigError):
        Sentinel2Config(composite="min")
    with pytest.raises(ConfigError):
        VariantB2Config(slope_mode="otro")


def test_method_check_uses_variant_of_the_sample():
    from dataclasses import replace

    from deslizamientos.config import load_settings
    from deslizamientos.domain.runlog import method_differences

    settings = load_settings()
    saved_b2 = replace(settings, deteccion=replace(settings.deteccion, variant_mode="B2")).to_dict()
    # Una muestra B2 no se marca como cambiada porque la app muestre B por defecto…
    assert method_differences(saved_b2, settings) == []
    # …pero sí si cambian los parámetros de B2.
    saved_b2["variante_b2"]["slope_min_deg"] = 99.0
    assert any("variante_b2.slope_min_deg" in d for d in method_differences(saved_b2, settings))
    # Una muestra B no compara la sección de B2.
    saved_b = settings.to_dict()
    saved_b["variante_b2"]["slope_min_deg"] = 99.0
    assert method_differences(saved_b, settings) == []


def test_precipitation_config_defaults_and_validation():
    from deslizamientos.config import PrecipitationConfig

    settings = load_settings(DEFAULT_CONFIG_PATH)
    pc = settings.precipitacion
    assert pc.producto_principal == "chirps"
    assert pc.producto_control == "imerg"
    assert pc.ventanas_dias == (3, 5, 10)
    assert isinstance(pc.ventanas_dias, tuple)

    loaded = Settings.from_dict({"precipitacion": {"ventanas_dias": [3, 5], "ventana_episodio_dias": 5}})
    assert loaded.precipitacion.ventanas_dias == (3, 5)
    assert hash(loaded) == hash(replace_precip(loaded))

    with pytest.raises(ConfigError, match="desconocidas"):
        Settings.from_dict({"precipitacion": {"producto": "chirps"}})

    for bad in (
        {"producto_principal": "desconocido"},
        {"producto_control": "chirps"},
        {"base_inicio": 2000, "base_fin": 2025},
        {"base_inicio": 2020, "base_fin": 2020},
        {"ventanas_dias": ()},
        {"ventanas_dias": (3, 90)},
        {"ventana_episodio_dias": 7},
        {"percentil_episodio": 100.0},
        {"percentil_episodio": 40.0},
        {"min_pixeles_episodio": 0},
        {"separacion_episodios_dias": -1},
        {"tolerancia_evento_dias": 4},
        {"margen_grilla_km": 60.0},
    ):
        with pytest.raises(ConfigError):
            PrecipitationConfig(**bad)


def replace_precip(settings: Settings) -> Settings:
    from dataclasses import replace

    return replace(settings, precipitacion=settings.precipitacion)


def test_zoning_config_defaults_and_validation(tmp_path):
    from dataclasses import replace

    from deslizamientos.config import ZoningConfig
    from deslizamientos.domain.runlog import method_differences

    settings = load_settings(DEFAULT_CONFIG_PATH)
    zc = settings.zonificacion
    assert zc.modo == "ninguna"
    assert zc.archivo == "data/zonas/zonas_v1.geojson"
    assert zc.campo_zona == "zona"
    assert zc.sigma_min_pixeles == 2000
    assert zc.transicion_m == 1000.0
    assert DetectionConfig(variant_mode="B2Z").variant_mode == "B2Z"

    geo = tmp_path / "zonas.geojson"
    assert ZoningConfig(archivo=str(geo)).file_sha256() is None
    geo.write_text('{"type": "FeatureCollection", "features": []}', encoding="utf-8")
    assert len(ZoningConfig(archivo=str(geo)).file_sha256() or "") == 64

    for bad in (
        {"modo": "invalido"},
        {"campo_zona": "   "},
        {"sigma_min_pixeles": 50},
        {"transicion_m": -10.0},
        {"transicion_m": 6000.0},
    ):
        with pytest.raises(ConfigError):
            ZoningConfig(**bad)

    saved_b = settings.to_dict()
    mod_z = replace(settings, zonificacion=replace(settings.zonificacion, transicion_m=500.0))
    assert method_differences(saved_b, mod_z) == []

    saved_b2z = replace(
        mod_z, deteccion=replace(mod_z.deteccion, variant_mode="B2Z")
    ).to_dict()
    assert method_differences(saved_b2z, mod_z) == []
    assert any(
        "zonificacion.transicion_m" in d for d in method_differences(saved_b2z, settings)
    )
