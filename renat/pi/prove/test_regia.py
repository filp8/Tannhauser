"""Prove di regia.py: prima la scaletta da sola, poi spettacoli interi con il
firmware vero nel simulatore della Octopus e un mpv simulato.

Dalla cartella del repository:  python3 -m pytest renat/pi/prove
"""

import re
import time
from functools import partial
from pathlib import Path

import pytest
from conftest import CORSE

import config
import regia
import timeline
from octopus import ErroreColonna, Octopus
from player import ErrorePlayer, Player
from timeline import Luce, Movimento, Spettacolo

FINTO = Path(__file__).with_name("finto_mpv.py")
SCALA = 4


# -- la scaletta, da sola -------------------------------------------------------

class FintaOctopus:
    """Segna i comandi; gli eventi li mette la prova."""

    def __init__(self):
        self.comandi = []
        self.arrivati = []

    def fade(self, n, valore, ms):
        self.comandi.append(("fade", n, valore, ms))

    def goto(self, colonna, posizione, durata, attendi):
        assert attendi is False
        self.comandi.append(("goto", colonna, posizione, round(durata, 3)))

    def eventi(self):
        arrivati, self.arrivati = self.arrivati, []
        return arrivati

    def finito(self, colonna, tipo="FINE", testo=""):
        self.arrivati.append({"tipo": tipo, "c": colonna, "pos": 0, "testo": testo})


def spettacolo(*eventi, riposo=None):
    return Spettacolo("prova", Path("v.mp4"), None, riposo or {c: 0 for c in range(1, 7)},
                      {1: 150, 2: 0, 3: 0, 4: 0}, eventi, ())


def scaletta(*eventi, **opzioni):
    oct = FintaOctopus()
    return oct, regia.Scaletta(oct, spettacolo(*eventi), **opzioni)


def test_luce_al_suo_tempo():
    oct, s = scaletta(Luce(5, 1, 800, 2, 1))
    s.passo(4.99)
    assert oct.comandi == []
    s.passo(5)
    s.passo(5.02)
    assert oct.comandi == [("fade", 1, 800, 2000)]


def test_luce_in_ritardo_finisce_all_ora_giusta():
    oct, s = scaletta(Luce(5, 1, 800, 2, 1), Luce(5, 2, 100, 0, 2))
    s.passo(5.5)
    assert oct.comandi == [("fade", 1, 800, 1500), ("fade", 2, 100, 0)]


def test_movimento_arriva_all_ora_giusta():
    oct, s = scaletta(Movimento(5, 1, 60, 35280, 12, 1))
    s.passo(5.03)
    assert oct.comandi == [("goto", 1, 35280, 11.97)]


def test_colonna_ancora_in_moto_aspetta_la_fine():
    oct, s = scaletta(Movimento(0, 1, 10, 5880, 10, 1), Movimento(10, 1, 0, 0, 10, 2),
                      Luce(10, 1, 0, 1, 3))
    s.passo(0)
    s.passo(10)
    assert [c[0] for c in oct.comandi] == ["goto", "fade"]      # la luce non aspetta
    oct.finito(1)
    s.passo(10.2)
    assert oct.comandi[-1] == ("goto", 1, 0, 9.8)
    assert s.attese == [(2, 1, pytest.approx(0.2))]             # riga, colonna, secondi


def test_mai_piu_veloce_della_octopus():
    minima = timeline.durata_minima(40000)
    oct, s = scaletta(Movimento(0, 1, 68, 40000, round(minima + 0.1, 1), 1))
    s.passo(3)
    durata = oct.comandi[0][3]
    assert minima < durata < minima + 0.01


def test_movimento_gia_in_posizione_non_parte():
    oct, s = scaletta(Movimento(0, 1, 0, 0, 5, 1), Movimento(2, 1, 10, 5880, 5, 2))
    s.passo(0)
    assert oct.comandi == [] and not s.in_moto
    s.passo(2)
    assert oct.comandi == [("goto", 1, 5880, 5)]


def test_colonna_che_si_blocca():
    oct, s = scaletta(Movimento(0, 3, 10, 5920, 5, 1))
    s.passo(0)
    oct.finito(3, "ERR", "FC_MIN raggiunto")
    with pytest.raises(ErroreColonna, match="colonna 3: FC_MIN"):
        s.passo(1)


def test_solo_alcune_colonne():
    oct, s = scaletta(Movimento(0, 1, 10, 5880, 5, 1), Movimento(0, 2, 10, 5840, 5, 1),
                      Luce(0, 1, 0, 1, 2), colonne=[2])
    s.passo(0)
    assert sorted(c[:2] for c in oct.comandi) == [("fade", 1), ("goto", 2)]


def test_ritardo_massimo():
    _, s = scaletta(Luce(1, 1, 0, 0, 1), Luce(2, 1, 9, 0, 2))
    s.passo(1.01)
    s.passo(2.05)
    assert s.ritardo_massimo == pytest.approx(0.05)


def test_misura_anticipo_e_ritardo_degli_arrivi():
    detto = []
    oct, s = scaletta(Movimento(0, 1, 10, 5880, 10, 1), Movimento(0, 2, 10, 5840, 10, 2),
                      annuncia=lambda t, testo: detto.append(testo))
    s.passo(0)
    oct.finito(1)
    s.passo(9.9)
    oct.finito(2)
    s.passo(10.3)
    assert s.arrivi == [pytest.approx(-0.1), pytest.approx(0.3)]
    assert detto[-2:] == ["colonna 1 arrivata (-0.10 s)", "colonna 2 arrivata (+0.30 s)"]


# -- senza video ------------------------------------------------------------------

def test_orologio_al_posto_del_video():
    o = regia.Orologio(0.2)
    o.attesa(None)
    assert o.tempo() is None
    assert o.avvia("qualsiasi.mp4") == 0.2
    assert 0 <= o.tempo() < 0.1
    time.sleep(0.25)
    assert o.tempo() is None


# -- con il firmware vero ------------------------------------------------------------

FILE = """\
spettacolo: {nome: "Prova", video: atto1.mp4}
riposo: {immagine: attesa.png, colonne: [0, 0, 5, 0, 0, 0], luci: {1: 150}}
eventi:
  - {t: 0, luce: {n: 1, valore: 0, durata: 1}}
  - {t: 1, colonne: {a: [10, 10, 15, 10, 10, 10], durata: 4}}
  - {t: 2, luce: {n: 2, valore: 800, durata: 2}}
  - {t: 5, colonna: {n: 1, a: 0, durata: 2.5}}
  - {t: 5.5, colonna: {n: 5, a: 20, durata: 3}}
  - {t: 8, luce: {n: 4, valore: 300, durata: 0}}
"""


@pytest.fixture
def cartella(tmp_path, monkeypatch):
    (tmp_path / "spettacolo.yaml").write_text(FILE)
    (tmp_path / "atto1.mp4").write_text("durata=9")
    (tmp_path / "attesa.png").touch()
    monkeypatch.setenv("FINTO_MPV_SCALA", str(SCALA))
    monkeypatch.setenv("FINTO_MPV_LOG", str(tmp_path / "mpv.log"))
    return tmp_path


def apri(scheda):
    oct = Octopus(porta=scheda.porta, battito=0.5)
    config.applica(oct, {"corse": CORSE, "inverti": []})
    return oct


def urti(oct):
    """Quante volte i carrelli simulati hanno sbattuto."""
    oct._invia("#SIM fis")
    for _ in range(50):
        riga = oct._ser.readline().decode()
        if "urti=" in riga:
            return sum(int(n) for n in riga.split("urti=")[1].split(",") if n.strip())
    raise AssertionError("il simulatore non risponde")


def test_uno_spettacolo_intero(scheda, cartella):
    s = timeline.carica(cartella / "spettacolo.yaml", CORSE)
    octopus = scheda(SCALA)
    with apri(octopus) as oct, Player(programma=str(FINTO)) as player:
        regia.prepara(oct)
        regia.a_riposo(oct, s)
        eseguita = regia.rappresenta(oct, player, s)
        stato = oct.status()
        assert urti(oct) == 0

    assert stato["pos"] == [0, 0, 2960, 0, 0, 0]
    assert stato["led"] == [150, 0, 0, 0]
    assert set(stato["stato"]) == {"FERMO"}

    # Ogni comando e' partito al suo tempo: una lettura del video ogni 0,02 s
    righe = octopus.righe()
    inizio = next(t for t, r in righe if r.startswith("FADE 1 0 "))
    partenze = {r.split()[1]: t - inizio for t, r in righe
                if t > inizio and r.startswith("GOTO") and t - inizio < 4}
    assert set(partenze) == set("123456")
    assert all(t == pytest.approx(1, abs=0.3) for t in partenze.values()), partenze
    assert eseguita.ritardo_massimo < 0.3
    assert not [r for _, r in octopus.righe(">") if r.startswith("ERR")]


def test_carrello_affondato_nel_finecorsa(scheda):
    octopus = scheda(SCALA, posizioni={1: -300, 4: -390})
    with apri(octopus) as oct:
        regia.prepara(oct)
        stato = oct.status()
        assert stato["homed"] == [1] * 6 and stato["pos"] == [0] * 6
        assert urti(oct) == 0


def test_carrello_spostato_a_mano_a_motori_spenti(scheda):
    """La Octopus crede ancora di sapere dov'e' e cerca il MIN solo li' vicino. Successo alla
    colonna 6 il 23/12/2026."""
    with apri(scheda(SCALA)) as oct:
        regia.prepara(oct)
        oct.abilita(False)
        oct._invia("#SIM sposta 6 12000")
        regia.prepara(oct)
        stato = oct.status()
        assert stato["homed"] == [1] * 6 and stato["pos"] == [0] * 6
        assert urti(oct) == 0


def test_min_che_non_scatta_resta_un_errore(scheda):
    """A motori accesi nessuno sposta i carrelli: se il MIN non c'e' piu' e' un guasto vero."""
    octopus = scheda(SCALA)
    with apri(octopus) as oct:
        regia.prepara(oct)
        oct._invia("#SIM forza 2 min 0")
        with pytest.raises(ErroreColonna, match="colonna 2.*MIN non trovato"):
            regia.prepara(oct)
    assert [r for _, r in octopus.righe()].count("HOME 1,2,3,4,5,6") == 2


def test_filo_del_finecorsa_staccato(scheda):
    octopus = scheda(SCALA, opzioni={2: ":nm"})
    with apri(octopus) as oct:
        with pytest.raises(regia.ErroreRegia, match="colonna 2.*Filo staccato"):
            regia.prepara(oct)
    assert not [r for _, r in octopus.righe() if r.startswith("HOME")]


def test_prepara_solo_alcune_colonne(scheda):
    octopus = scheda(SCALA, opzioni={2: ":nm"})
    with apri(octopus) as oct:
        regia.prepara(oct, [1, 3])
        assert oct.status()["homed"] == [1, 0, 1, 0, 0, 0]


def test_video_che_si_interrompe_riporta_tutto_a_riposo(scheda, cartella):
    (cartella / "atto1.mp4").write_text("si-rovina=2")
    s = timeline.carica(cartella / "spettacolo.yaml", CORSE)
    with apri(scheda(SCALA)) as oct, Player(programma=str(FINTO)) as player:
        regia.prepara(oct)
        with pytest.raises(ErrorePlayer):
            regia.rappresenta(oct, player, s)
        stato = oct.status()
        assert stato["pos"] == [0, 0, 2960, 0, 0, 0]
        assert stato["led"] == [150, 0, 0, 0]


def test_mpv_che_sparisce_riporta_tutto_a_riposo(scheda, cartella):
    (cartella / "atto1.mp4").write_text("crash=2")
    s = timeline.carica(cartella / "spettacolo.yaml", CORSE)
    with apri(scheda(SCALA)) as oct, Player(programma=str(FINTO)) as player:
        regia.prepara(oct)
        with pytest.raises(ErrorePlayer, match="chiuso"):
            regia.rappresenta(oct, player, s)
        assert oct.status()["pos"] == [0, 0, 2960, 0, 0, 0]


def test_mpv_bloccato_non_fa_scattare_il_watchdog(scheda, cartella):
    """La Octopus ferma tutto dopo 5 s di silenzio: mpv va abbandonato prima."""
    (cartella / "atto1.mp4").write_text("blocco=2")
    s = timeline.carica(cartella / "spettacolo.yaml", CORSE)
    octopus = scheda(SCALA)
    with apri(octopus) as oct, Player(programma=str(FINTO), timeout=regia.TIMEOUT_MPV / SCALA) as player:
        regia.prepara(oct)
        with pytest.raises(ErrorePlayer, match="non risponde"):
            regia.rappresenta(oct, player, s)
        assert oct.status()["pos"] == [0, 0, 2960, 0, 0, 0]
    assert not [r for _, r in octopus.righe(">") if "SILENZIO" in r]


# -- da terminale ---------------------------------------------------------------------

@pytest.fixture
def lancia(scheda, cartella, monkeypatch, capsys):
    """Esegue regia.py come da terminale. Restituisce (codice di uscita, testo, scheda)."""
    def _lancia(*argomenti, **opzioni):
        octopus = scheda(SCALA, **opzioni)
        (cartella / "config.yaml").write_text(
            f"porta: {octopus.porta}\ncorse: {CORSE}\ninverti: []\n")
        monkeypatch.setattr(config, "PERCORSO", cartella / "config.yaml")
        monkeypatch.setattr(regia, "Player", partial(Player, programma=str(FINTO)))
        monkeypatch.setattr("builtins.input", print)
        with pytest.raises(SystemExit) as e:
            regia.main([str(cartella / "spettacolo.yaml"), *argomenti])
        return e.value.code, capsys.readouterr().out, octopus
    return _lancia


def test_da_terminale(lancia):
    codice, testo, octopus = lancia()
    assert codice == 0, testo
    assert "Spettacolo finito" in testo and re.search(r"ritardo massimo .* ms", testo)
    assert re.search(r"Arrivi delle colonne: da [+-]\d\.\d\d a [+-]\d\.\d\d s", testo), testo
    comandi = [r for _, r in octopus.righe()]
    assert not any(r.startswith("EN") for r in comandi)     # la colonna 3 riposa in alto: resta tenuta


def test_a_zero_i_motori_si_spengono(lancia, cartella):
    (cartella / "spettacolo.yaml").write_text(FILE.replace("[0, 0, 5, 0, 0, 0]", "[0, 0, 0, 0, 0, 0]"))
    codice, testo, octopus = lancia("--colonne", "1,5")
    assert codice == 0, testo
    comandi = [r for _, r in octopus.righe()]
    assert "EN 1,5 0" in comandi and "HOME 1,5" in comandi
    assert {r.split()[1] for r in comandi if r.startswith("GOTO")} == {"1", "5"}


def test_senza_video(lancia, cartella):
    (cartella / "atto1.mp4").unlink()
    (cartella / "spettacolo.yaml").write_text(
        "spettacolo: {nome: x, video: atto1.mp4}\nriposo: {luci: {1: 100}}\n"
        "eventi:\n  - {t: 0.2, luce: {n: 1, valore: 0, durata: 0.2}}\n")
    codice, testo, octopus = lancia("--senza-video")
    assert codice == 0, testo
    assert not (cartella / "mpv.log").exists()


def test_video_che_manca_non_muove_niente(lancia, cartella):
    (cartella / "atto1.mp4").unlink()
    codice, _, octopus = lancia()
    assert "atto1.mp4" in str(codice) and "--senza-video" in str(codice)
    assert not [r for _, r in octopus.righe() if r.startswith(("HOME", "MOVE", "GOTO"))]


def test_file_sbagliato_non_muove_niente(lancia, cartella):
    (cartella / "spettacolo.yaml").write_text(FILE.replace("n: 5", "n: 7"))
    codice, _, octopus = lancia()
    assert "riga 8" in str(codice)
    assert octopus.righe() == []


def test_con_ctrl_c_le_colonne_si_fermano_prima_di_chiudere_mpv(lancia, monkeypatch, tmp_path):
    fermate = []
    chiudi = Player.close

    def close(self):
        fermate.append("< STOP *" in (tmp_path / "octosim.log").read_text())
        chiudi(self)

    def tempo(self):
        raise KeyboardInterrupt

    monkeypatch.setattr(Player, "close", close)
    monkeypatch.setattr(Player, "tempo", tempo)
    codice, _, _ = lancia("--colonne", "1")
    assert codice == 1 and fermate == [True]


def test_ctrl_c_ferma_le_colonne(lancia, monkeypatch):
    originale = regia.Scaletta.passo

    def passo(self, t):
        originale(self, t)
        if t > 2:
            raise KeyboardInterrupt

    monkeypatch.setattr(regia.Scaletta, "passo", passo)
    codice, testo, octopus = lancia()
    assert codice == 1
    assert "Interrotto" in testo and "restano alimentati" in testo
    comandi = [r for _, r in octopus.righe()]
    dopo = comandi[comandi.index("STOP *"):]
    assert not any(r.startswith(("GOTO", "EN", "HOME")) for r in dopo)
