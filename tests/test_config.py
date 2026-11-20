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

    from deslizamientos.config import ConfigError, DetectionConfig

    assert DetectionConfig().threshold_mode == "adaptativo"
    assert DetectionConfig().adaptive_k == 5.5
    for bad in ({"threshold_mode": "otro"}, {"adaptive_k": 0}, {"adaptive_min_drop": 0.1}):
        with pytest.raises(ConfigError):
            DetectionConfig(**bad)
