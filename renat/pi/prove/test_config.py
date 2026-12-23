"""Prove delle voci del config.yaml usate da museo.py."""

import conftest  # noqa: F401  (mette renat/pi nel percorso)
import pytest

import config


def test_voci_del_museo_se_non_sono_scritte():
    cfg = config.controlla({})
    assert (cfg["pulsante_gpio"], cfg["pausa"], cfg["homing_ogni"]) == (17, 10, 10)


def test_voci_del_museo_scritte():
    cfg = config.controlla({"pulsante_gpio": 22, "pausa": 0.5, "homing_ogni": 1})
    assert (cfg["pulsante_gpio"], cfg["pausa"], cfg["homing_ogni"]) == (22, 0.5, 1)


@pytest.mark.parametrize("voce, valore", [
    ("pulsante_gpio", "17"), ("pulsante_gpio", 40), ("pausa", -1), ("pausa", "dieci"),
    ("homing_ogni", 0), ("homing_ogni", 2.5), ("homing_ogni", True)])
def test_voci_del_museo_sbagliate(voce, valore):
    with pytest.raises(config.ErroreConfig, match=voce):
        config.controlla({voce: valore})


def test_il_config_del_progetto_va_bene():
    assert all(config.carica()["corse"].values())
