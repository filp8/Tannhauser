"""Prove del firmware octopus_colonne nel simulatore."""

import re
import time

import pytest
from conftest import CORSE

import config
from octopus import Octopus


@pytest.fixture
def durate(scheda):
    """Muove le sei colonne insieme e restituisce {colonna: secondi impiegati}."""
    def _durate(passi, secondi, giro):
        octopus = scheda(4, giro=giro)
        with Octopus(porta=octopus.porta, battito=0.4) as oct:
            config.applica(oct, {"corse": CORSE, "inverti": []})
            oct.home()
            for c, n in passi.items():
                oct.goto(c, n, durata=secondi, attendi=False)
            oct.attendi_fine(list(passi))
        partenze = {int(r.split()[1]): t for t, r in octopus.righe("<") if r.startswith("GOTO")}
        arrivi = {int(m[1]): t for t, r in octopus.righe(">") if (m := re.match(r"EV FINE c=(\d)", r))}
        return {c: arrivi[c] - partenze[c] for c in passi}
    return _durate


@pytest.mark.parametrize("giro", [0, 60])
def test_goto_dura_il_tempo_chiesto_anche_se_il_loop_e_lento(durate, giro):
    """Sulla scheda ogni passo parte un po' tardi: i ritardi non devono sommarsi."""
    misurate = durate({1: 20000, 2: 15000, 3: 8000, 4: 20000, 5: 3000, 6: 18000}, 7, giro)
    assert misurate == {c: pytest.approx(7, abs=0.08) for c in misurate}


def chiedi_al_simulatore(oct, comando):
    """Le sei risposte di "fis" (posizioni vere) o "vmax" (passi/s piu' ravvicinati)."""
    oct._invia(f"#SIM {comando}")
    for _ in range(50):
        riga = oct._ser.readline().decode()
        if riga.startswith(f"#SIM {comando} "):
            return [int(n) for n in riga.split()[2:8]]
    raise AssertionError("il simulatore non risponde")


def test_recuperare_i_ritardi_non_fa_correre_i_motori(scheda):
    """Con il loop lento i passi dopo un ritardo si avvicinano, ma mai piu' di un quarto."""
    with Octopus(porta=scheda(4, giro=60).porta, battito=0.4) as oct:
        config.applica(oct, {"corse": CORSE, "inverti": []})
        oct.home()
        for c in range(1, 7):
            oct.goto(c, 24000, durata=7, attendi=False)      # 4000 passi/s di crociera
        oct.attendi_fine()
        assert max(chiedi_al_simulatore(oct, "vmax")) < 4000 / 0.75 * 1.1
        assert chiedi_al_simulatore(oct, "fis") == [pytest.approx(24800, abs=3)] * 6


def test_se_il_pi_tace_le_colonne_frenano_senza_perdere_la_posizione(scheda):
    with Octopus(porta=scheda(4, giro=60).porta, battito=0.4) as oct:
        config.applica(oct, {"corse": CORSE, "inverti": []})
        oct.home()
        oct.goto(1, 50000, durata=16, attendi=False)
        time.sleep(1.8)                                     # 7 s della scheda senza una riga
        stato = oct.status()
        eventi = oct.eventi()
        assert any("SILENZIO" in e["testo"] and e["c"] == 1 for e in eventi)
        assert stato["stato"][0] == "FERMO" and stato["homed"][0] == 1
        assert 5000 < stato["pos"][0] < 30000
        assert chiedi_al_simulatore(oct, "fis")[0] == pytest.approx(stato["pos"][0] + 800, abs=3)
        oct.goto(1, 0, durata=12)                           # e riparte
        assert oct.status()["pos"][0] == 0


def test_eventi_legge_tutti_quelli_arrivati(scheda):
    """Uno alla volta, sei colonne arrivate insieme sembrerebbero in ritardo una dopo l'altra."""
    with Octopus(porta=scheda(4).porta, battito=0.4) as oct:
        config.applica(oct, {"corse": CORSE, "inverti": []})
        oct.home()
        for c in range(1, 7):
            oct.goto(c, 4000, durata=3, attendi=False)
        time.sleep(1)                                       # 4 s della scheda: tutte arrivate
        assert sorted(e["c"] for e in oct.eventi()) == [1, 2, 3, 4, 5, 6]
