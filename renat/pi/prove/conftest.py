"""Attrezzi comuni alle prove: la Octopus simulata con il firmware vero."""

import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

PROVE = Path(__file__).resolve().parent
sys.path[:0] = [str(PROVE.parent), str(PROVE / "simulatore")]

import compila  # noqa: E402

CORSE = {1: 58800, 2: 58400, 3: 59200, 4: 59200, 5: 79200, 6: 78800}


@pytest.fixture(scope="session")
def octosim(tmp_path_factory):
    """Il simulatore compilato, una volta sola per tutte le prove.

    OCTOSIM=/percorso/octosim ne usa uno gia' compilato con simulatore/compila.py.
    """
    if os.environ.get("OCTOSIM"):
        return Path(os.environ["OCTOSIM"])
    if compila.manca():
        pytest.skip(f"per il simulatore manca {compila.manca()}")
    programma = tmp_path_factory.mktemp("octosim") / "octosim"
    compila.compila(programma)
    return programma


class Scheda:
    """La Octopus simulata, vista da fuori."""

    def __init__(self, porta, log, processo):
        self.porta = str(porta)
        self._log = log
        self._processo = processo

    def spegni(self):
        """Come staccare il cavo USB. scheda() la riaccende sulla stessa porta."""
        self._processo.kill()
        self._processo.wait()

    def righe(self, verso="<"):
        """[(secondi del simulatore, riga)]: "<" = comandi del Pi, ">" = risposte."""
        return [(float(t), riga) for t, v, riga in
                re.findall(r"^t=([\d.]+) ([<>]) (.*?)(?:  \[fis=.*)?$", self._log.read_text(), re.M)
                if v == verso]


@pytest.fixture
def scheda(octosim, tmp_path):
    """scheda(scala=4, posizioni={1: -300}, opzioni={2: ":nm"}) accende una Octopus simulata.

    I carrelli partono 1000 passi sopra il MIN, dove non e' scritto altro. giro:
    microsecondi di ogni giro del firmware, per averlo lento come sulla scheda.
    """
    accese = []

    def accendi(scala=4, posizioni=(), opzioni=(), giro=0):
        posizioni, opzioni = dict(posizioni), dict(opzioni)
        porta, log = tmp_path / "octopus", tmp_path / "octosim.log"
        comando = [str(octosim), "--link", str(porta), "--scala", str(scala),
                   "--giro", str(giro)]
        for c, corsa in CORSE.items():
            comando += ["--col", f"{c}:{corsa + 2000}:{posizioni.get(c, 1000)}{opzioni.get(c, '')}"]
        with open(log, "w") as f:
            accese.append(subprocess.Popen(comando, stderr=f))
        scadenza = time.monotonic() + 5
        while not porta.exists():
            assert time.monotonic() < scadenza, "il simulatore non parte"
            time.sleep(0.01)
        return Scheda(porta, log, accese[-1])

    yield accendi
    for processo in accese:
        processo.kill()
        processo.wait()
