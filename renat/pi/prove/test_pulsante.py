"""Prove di pulsante.py con un gpiozero finto."""

import os
import sys
import types

import conftest  # noqa: F401  (mette renat/pi nel percorso)
import pytest

from pulsante import ErrorePulsante, Pulsante, Tastiera


@pytest.fixture
def bottone(monkeypatch):
    """Il Button di gpiozero creato da Pulsante: .when_pressed() = qualcuno preme."""
    creati = []

    class Button:
        def __init__(self, pin, **opzioni):
            self.pin, self.opzioni, self.when_pressed, self.chiuso = pin, opzioni, None, False
            creati.append(self)

        def close(self):
            self.chiuso = True

    monkeypatch.setitem(sys.modules, "gpiozero", types.SimpleNamespace(Button=Button))
    return creati


def test_una_pressione_conta_una_volta(bottone):
    p = Pulsante(17)
    assert not p.premuto()
    bottone[0].when_pressed()
    assert p.premuto()
    assert not p.premuto()


def test_azzera_dimentica_le_pressioni(bottone):
    p = Pulsante(17)
    bottone[0].when_pressed()
    p.azzera()
    assert not p.premuto()


def test_piedino_e_antirimbalzo(bottone):
    p = Pulsante(22)
    assert bottone[0].pin == 22 and bottone[0].opzioni["bounce_time"] == 0.05
    p.close()
    assert bottone[0].chiuso


def test_gpiozero_che_manca(monkeypatch):
    monkeypatch.setitem(sys.modules, "gpiozero", None)
    with pytest.raises(ErrorePulsante, match="python3-gpiozero"):
        Pulsante(17)


def test_tastiera():
    lettura, scrittura = os.pipe()
    with os.fdopen(lettura) as ingresso, os.fdopen(scrittura, "w") as mano:
        t = Tastiera(ingresso)
        assert not t.premuto()
        mano.write("\n")
        mano.flush()
        assert t.premuto() and not t.premuto()
        mano.write("\n\n")
        mano.flush()
        t.azzera()
        assert not t.premuto()


def test_tastiera_chiusa_non_preme_da_sola():
    lettura, scrittura = os.pipe()
    os.close(scrittura)
    with os.fdopen(lettura) as ingresso:
        t = Tastiera(ingresso)
        assert not t.premuto() and not t.premuto()
