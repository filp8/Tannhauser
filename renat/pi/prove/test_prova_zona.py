"""Prove di prova_zona.py nel simulatore."""

import pytest
from conftest import CORSE

import config
import prova_zona
from octopus import Octopus


@pytest.fixture
def apri(scheda):
    def _apri():
        octopus = scheda(8)
        oct = Octopus(porta=octopus.porta, battito=0.2)
        config.applica(oct, {"corse": CORSE, "inverti": []})
        return oct, octopus
    return _apri


def test_va_avanti_e_indietro_solo_nella_zona(apri, capsys):
    oct, octopus = apri()
    with oct:
        assert prova_zona.prova(oct, 6, 130, 190, cicli=2, mms=10)
        assert oct.status()["pos"][5] == 0
    mosse = [r.split()[:3] for _, r in octopus.righe() if r.startswith("GOTO")]
    assert mosse[:5] == [["GOTO", "6", "52000"], ["GOTO", "6", "76000"], ["GOTO", "6", "52000"],
                         ["GOTO", "6", "76000"], ["GOTO", "6", "52000"]]
    testo = capsys.readouterr().out
    assert testo.count("avanti") == 2 and testo.count("indietro") == 2
    assert "nessun passo perso" in testo


def test_passi_persi(apri, capsys):
    oct, _ = apri()
    with oct:
        originale = oct.verifica_zero
        oct.verifica_zero = lambda c: originale(c) - 64
        assert not prova_zona.prova(oct, 6, 130, 135, cicli=1, mms=10)
    assert "PASSI PERSI" in capsys.readouterr().out


@pytest.mark.parametrize("da, a, atteso", [
    (130, 200, "197"), (190, 130, "prima"), (-1, 50, "0"), (100, 101, "almeno 5 mm")])
def test_zona_impossibile(da, a, atteso):
    with pytest.raises(prova_zona.ZonaSbagliata, match=atteso):
        prova_zona.controlla_zona(6, da, a, CORSE)
