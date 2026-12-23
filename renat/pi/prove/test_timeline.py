"""Prove di timeline.py, senza hardware.

Dalla cartella del repository:  python3 -m pytest renat/pi/prove
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PI = Path(__file__).resolve().parents[1]
FIRMWARE = PI.parent / "firmware" / "octopus_colonne" / "octopus_colonne.ino"
EDITOR = PI.parents[1] / "editor" / "editor_coreografia.html"
sys.path.insert(0, str(PI))

import timeline  # noqa: E402

CORSE = {1: 58800, 2: 58400, 3: 59200, 4: 59200, 5: 79200, 6: 78800}

TESTA = """\
spettacolo:
  nome: "Prova"
  video: media/atto1.mp4
riposo:
  immagine: media/attesa.png
  colonne: [0, 0, 0, 0, 0, 0]
  luci: {1: 150, 2: 0}
eventi:
"""
PRIMA_RIGA = TESTA.count("\n") + 1      # riga del primo evento


@pytest.fixture
def cartella(tmp_path):
    (tmp_path / "media").mkdir()
    (tmp_path / "media" / "atto1.mp4").touch()
    (tmp_path / "media" / "attesa.png").touch()
    return tmp_path


@pytest.fixture
def carica(cartella):
    def _carica(testo, corse=CORSE):
        dati = testo if isinstance(testo, bytes) else testo.encode("utf-8")
        (cartella / "spettacolo.yaml").write_bytes(dati)
        return timeline.carica(cartella / "spettacolo.yaml", corse)
    return _carica


@pytest.fixture
def errori(carica):
    """Carica un file sbagliato e restituisce i suoi problemi come [(riga, testo)]."""
    def _errori(testo, **opzioni):
        with pytest.raises(timeline.ErroreSpettacolo) as e:
            carica(testo, **opzioni)
        return e.value.problemi
    return _errori


def evento(testo):
    return TESTA + f"  - {testo}\n"


# -- file giusti ---------------------------------------------------------------

def test_legge_intestazione_e_riposo(carica, cartella):
    s = carica(TESTA + "  []\n")
    assert s.nome == "Prova"
    assert s.video == cartella / "media" / "atto1.mp4"
    assert s.immagine == cartella / "media" / "attesa.png"
    assert s.riposo_colonne == {c: 0 for c in range(1, 7)}
    assert s.riposo_luci == {1: 150, 2: 0, 3: 0, 4: 0}


def test_riposo_delle_colonne_in_passi(carica):
    s = carica(TESTA.replace("[0, 0, 0, 0, 0, 0]", "[50, 0, 0, 0, 0, 100]") + "  []\n")
    assert s.riposo_colonne == {1: 29400, 2: 0, 3: 0, 4: 0, 5: 0, 6: 78800}


def test_movimento_di_una_colonna_in_passi(carica):
    s = carica(evento("{t: 5, colonna: {n: 1, a: 60, durata: 12.5}}"))
    m, = s.eventi
    assert isinstance(m, timeline.Movimento)
    assert (m.t, m.colonna, m.percento, m.passi, m.durata, m.riga) == (
        5, 1, 60, 35280, 12.5, PRIMA_RIGA)


def test_colonne_diventa_un_movimento_per_colonna(carica):
    s = carica(evento("{t: 30, colonne: {a: [20, 40, null, 60, 40, 20], durata: 12}}"))
    assert [(m.colonna, m.passi) for m in s.eventi] == [
        (1, 11760), (2, 23360), (4, 35520), (5, 31680), (6, 15760)]
    assert {m.t for m in s.eventi} == {30}


def test_luce(carica):
    s = carica(evento("{t: 12.5, luce: {n: 2, valore: 800, durata: 4}}"))
    assert s.eventi == (timeline.Luce(t=12.5, n=2, valore=800, durata=4, riga=PRIMA_RIGA),)


def test_eventi_in_ordine_di_tempo(carica):
    s = carica(TESTA + "  - {t: 40, luce: {n: 1, valore: 0, durata: 0}}\n"
                       "  - {t: 10, luce: {n: 1, valore: 500, durata: 0}}\n"
                       "  - {t: 10, luce: {n: 2, valore: 600, durata: 0}}\n")
    assert [(e.t, e.n) for e in s.eventi] == [(10, 1), (10, 2), (40, 1)]


def test_fine_dell_ultimo_evento(carica):
    s = carica(TESTA + "  - {t: 5, colonna: {n: 1, a: 60, durata: 20}}\n"
                       "  - {t: 12, luce: {n: 1, valore: 0, durata: 2}}\n")
    assert s.fine == 25


def test_file_salvato_da_windows(carica):
    s = carica(b"\xef\xbb\xbf" + evento("{t: 1, luce: {n: 1, valore: 0, durata: 1}}")
               .replace("\n", "\r\n").encode())
    assert len(s.eventi) == 1


def test_file_salvato_dall_editor():
    """esempio_editor.yaml e' l'esempio dell'editor, salvato con 'Salva file'."""
    s = timeline.carica(Path(__file__).with_name("esempio_editor.yaml"), CORSE)
    assert (s.nome, len(s.eventi), s.fine) == ("Tannhauser - Atto I", 10, 175)
    assert s.eventi[1] == timeline.Movimento(5, 1, 60, 35280, 10, 33)
    assert not [testo for _, testo in s.avvisi if "teatro" in testo]      # serve solo all'editor


# -- limiti della meccanica ----------------------------------------------------

def test_limiti_uguali_al_firmware():
    testo = FIRMWARE.read_text(encoding="utf-8")

    def costante(nome):
        return float(re.search(rf"\b{nome}\s*=\s*([\d.]+)", testo).group(1))

    assert timeline.VEL_MASSIMA == costante("VEL_MAX_DURATA")
    assert timeline.ACC == costante("ACC_DEFAULT")
    assert timeline.DURATA_MASSIMA * 1000 == costante("MS_MAX_DURATA")


def test_limiti_uguali_all_editor():
    testo = EDITOR.read_text(encoding="utf-8")

    def costante(nome):
        return float(re.search(rf"const {nome} = ([\d.]+)", testo).group(1))

    assert timeline.VEL_MASSIMA == costante("VEL_OCTOPUS") * timeline.config.PASSI_MM
    assert timeline.ACC == costante("ACC_OCTOPUS") * timeline.config.PASSI_MM
    assert timeline.DURATA_MASSIMA == costante("DURATA_MASSIMA")


@pytest.mark.parametrize("passi, secondi", [
    (4000, 2.0),                 # 10 mm: accelera e frena, non arriva alla massima
    (52000, 11.3),               # 130 mm: 10 s a 13 mm/s + 1,3 s di rampe
])
def test_durata_minima_conta_accelerazione_e_frenata(passi, secondi):
    assert timeline.durata_minima(passi) == pytest.approx(secondi)


PROGRAMMA = """
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
using namespace std;
%s
int main() {
  long passi; unsigned ms; float vel; uint32_t minimi;
  while (scanf("%%ld %%u", &passi, &ms) == 2)
    puts(velocitaPerDurata(passi, ms, %d, vel, minimi) ? "si" : "no");
}
"""


@pytest.mark.skipif(not shutil.which("g++"), reason="serve g++")
def test_il_firmware_accetta_ogni_durata_accettata_qui(tmp_path):
    """Compila la formula vera del firmware e la prova con le durate minime."""
    testo = FIRMWARE.read_text(encoding="utf-8")
    costanti = re.findall(r"^const float VEL_(?:MAX|MIN)_DURATA.*$", testo, re.M)
    formula = testo[testo.index("double tempoMinimo("):testo.index("bool leggiNumero(")]
    (tmp_path / "v.cpp").write_text(PROGRAMMA % ("\n".join(costanti) + "\n" + formula, timeline.ACC))
    subprocess.run(["g++", "-o", tmp_path / "v", tmp_path / "v.cpp"], check=True)
    casi = [(passi, timeline.durata_accettata(passi)) for passi in range(1, 80001, 7)]
    r = subprocess.run([tmp_path / "v"], capture_output=True, text=True, check=True,
                       input="\n".join(f"{p} {round(d * 1000)}" for p, d in casi))
    esiti = r.stdout.split()
    assert len(esiti) == len(casi)
    assert [c for c, esito in zip(casi, esiti) if esito != "si"] == []


def test_durata_esattamente_al_limite_del_firmware(errori):
    # 78520 passi in 16,4 s: per un arrotondamento il firmware la rifiuta
    (_, testo), = errori(evento("{t: 0, colonna: {n: 1, a: 100, durata: 16.4}}"),
                         corse={**CORSE, 1: 78520})
    assert "almeno 16.5 s" in testo


def test_durata_troppo_corta(errori):
    (riga, testo), = errori(evento("{t: 5, colonna: {n: 1, a: 100, durata: 12}}"))
    assert riga == PRIMA_RIGA
    assert "colonna 1" in testo and "147 mm" in testo and "almeno 12.7 s" in testo


def test_durata_minima_accettata(carica):
    assert carica(evento("{t: 5, colonna: {n: 1, a: 100, durata: 12.7}}")).eventi


def test_la_distanza_parte_dalla_posizione_precedente(carica):
    s = carica(TESTA + "  - {t: 0, colonna: {n: 1, a: 100, durata: 15}}\n"
                       "  - {t: 20, colonna: {n: 1, a: 95, durata: 2}}\n")
    assert len(s.eventi) == 2


def test_la_distanza_parte_dal_riposo(errori):
    testa = TESTA.replace("[0, 0, 0, 0, 0, 0]", "[100, 0, 0, 0, 0, 0]")
    (_, testo), = errori(testa + "  - {t: 0, colonna: {n: 1, a: 0, durata: 5}}\n")
    assert "147 mm" in testo


def test_velocita_massima_del_file(errori):
    testo = "plastico: {velocita_max: 5}\n" + evento("{t: 0, colonna: {n: 1, a: 100, durata: 20}}")
    (riga, messaggio), = errori(testo)
    assert riga == PRIMA_RIGA + 1
    assert "almeno 30 s" in messaggio and "5 mm/s" in messaggio


def test_velocita_massima_oltre_la_octopus(errori):
    (riga, testo), = errori("plastico: {velocita_max: 20}\n" + TESTA + "  []\n")
    assert riga == 1 and "13 mm/s" in testo


def test_movimento_oltre_dieci_minuti(errori):
    (_, testo), = errori(evento("{t: 0, colonna: {n: 1, a: 50, durata: 601}}"))
    assert "600 s" in testo


def test_colonna_ancora_in_movimento(errori):
    (riga, testo), = errori(TESTA + "  - {t: 5, colonna: {n: 2, a: 50, durata: 10}}\n"
                                    "  - {t: 14.9, colonna: {n: 2, a: 0, durata: 10}}\n")
    assert riga == PRIMA_RIGA + 1
    assert "colonna 2" in testo and "15 s" in testo and f"riga {PRIMA_RIGA}" in testo


def test_movimenti_uno_di_seguito_all_altro(carica):
    s = carica(TESTA + "  - {t: 0.1, colonna: {n: 2, a: 50, durata: 10.2}}\n"
                       "  - {t: 10.3, colonna: {n: 2, a: 0, durata: 10}}\n")
    assert len(s.eventi) == 2


def test_colonna_non_misurata(errori):
    (_, testo), = errori(evento("{t: 0, colonna: {n: 3, a: 50, durata: 10}}"),
                         corse={**CORSE, 3: None})
    assert "misura_corsa.py --colonna 3" in testo


def test_riposo_di_una_colonna_non_misurata(errori):
    testa = TESTA.replace("[0, 0, 0, 0, 0, 0]", "[0, 0, 10, 0, 0, 0]")
    (riga, testo), = errori(testa + "  []\n", corse={**CORSE, 3: None})
    assert riga == 6 and "misura_corsa.py --colonna 3" in testo


# -- file sbagliati: un messaggio chiaro con la riga ---------------------------

@pytest.mark.parametrize("sbagliato, atteso", [
    ("{t: 5, colonna: {n: 7, a: 60, durata: 9}}", "da 1 a 6"),
    ("{t: 5, colonna: {n: 1.5, a: 60, durata: 9}}", "da 1 a 6"),
    ("{t: 5, colonna: {n: 1, a: 101, durata: 20}}", "da 0 a 100"),
    ("{t: 5, colonna: {n: 1, a: 60, durata: 0}}", "maggiore di 0"),
    ("{t: 5, colonna: {n: 1, a: 60}}", "manca durata"),
    ("{t: 5, colonna: 1}", "colonna"),
    ("{t: 5, luce: {n: 5, valore: 100, durata: 1}}", "da 1 a 4"),
    ("{t: 5, luce: {n: 1, valore: 1200, durata: 1}}", "da 0 a 1000"),
    ("{t: 5, luce: {n: 1, valore: 100, durata: -1}}", "negativ"),
    ("{t: 5, luce: {n: 1, valore: si, durata: 1}}", "numero"),
    ("{t: 5, luce: {n: 1, valore: yes, durata: 1}}", "numero"),
    ("{t: 5, luce: {n: 1, valore: .nan, durata: 1}}", "numero"),
    ("{t: -1, luce: {n: 1, valore: 0, durata: 1}}", "t"),
    ("{luce: {n: 1, valore: 0, durata: 1}}", "manca t"),
    ("{t: 5}", "colonna, colonne o luce"),
    ("{t: 5, luce: {n: 1, valore: 0, durata: 1}, colonna: {n: 1, a: 1, durata: 5}}", "una sola"),
    ("{t: 5, colonne: {a: [1, 2, 3], durata: 9}}", "6 valori"),
    ("ciao", "evento"),
])
def test_evento_sbagliato(errori, sbagliato, atteso):
    problemi = errori(evento(sbagliato))
    assert len(problemi) == 1, problemi
    riga, testo = problemi[0]
    assert riga == PRIMA_RIGA
    assert atteso in testo


@pytest.mark.parametrize("sbagliato", [
    '{t: "12,5", luce: {n: 1, valore: 0, durata: 1}}',
    "{t: 5, luce: {n: 1, valore: 0, durata: 1,5}}",
])
def test_virgola_al_posto_del_punto(errori, sbagliato):
    (riga, testo), = errori(evento(sbagliato))
    assert riga == PRIMA_RIGA and "usa il punto" in testo


def test_voce_scritta_due_volte(errori):
    (riga, testo), = errori(TESTA + "  - t: 5\n"
                                    "    luce: {n: 1, valore: 0, durata: 1}\n"
                                    "    luce: {n: 2, valore: 0, durata: 1}\n")
    assert riga == PRIMA_RIGA + 2 and "luce" in testo and "due volte" in testo


def test_elenca_tutti_gli_errori(errori):
    problemi = errori(TESTA + "  - {t: 1, luce: {n: 9, valore: 0, durata: 1}}\n"
                              "  - {t: 2, luce: {n: 1, valore: 0, durata: 1}}\n"
                              "  - {t: 3, luce: {n: 1, valore: 2000, durata: 1}}\n")
    assert [r for r, _ in problemi] == [PRIMA_RIGA, PRIMA_RIGA + 2]


def test_il_messaggio_contiene_file_e_righe(carica):
    with pytest.raises(timeline.ErroreSpettacolo) as e:
        carica(evento("{t: 1, luce: {n: 9, valore: 0, durata: 1}}"))
    assert "spettacolo.yaml" in str(e.value) and f"riga {PRIMA_RIGA}:" in str(e.value)


def test_rientro_sbagliato(errori):
    (riga, _), = errori(TESTA + "  - t: 5\n   luce: {n: 1, valore: 0, durata: 1}\n")
    assert riga == PRIMA_RIGA + 1


def test_tabulatore(errori):
    (riga, testo), = errori(TESTA + "  - t: 5\n\tluce: {n: 1, valore: 0, durata: 1}\n")
    assert riga == PRIMA_RIGA + 1 and "spazi" in testo


@pytest.mark.parametrize("testo, atteso", [
    ("", "vuoto"),
    ("ciao\n", "sezioni"),
    (TESTA.replace("eventi:\n", ""), "eventi"),
    (TESTA + "  t: 5\n", "eventi"),
    (TESTA.replace("  video: media/atto1.mp4\n", "") + "  []\n", "video"),
    (TESTA.replace("[0, 0, 0, 0, 0, 0]", "[0, 0]") + "  []\n", "6 valori"),
    (TESTA.replace("[0, 0, 0, 0, 0, 0]", "[0, 0, 0, 0, 0, 120]") + "  []\n", "da 0 a 100"),
    (TESTA.replace("{1: 150, 2: 0}", "{5: 150}") + "  []\n", "da 1 a 4"),
    (TESTA.replace("{1: 150, 2: 0}", "{1: 1500}") + "  []\n", "da 0 a 1000"),
    (TESTA.replace("{1: 150, 2: 0}", "[150, 0]") + "  []\n", "luci"),
])
def test_file_sbagliato(errori, testo, atteso):
    problemi = errori(testo)
    assert len(problemi) == 1, problemi
    assert atteso in problemi[0][1]


def test_file_che_non_esiste(tmp_path):
    with pytest.raises(timeline.ErroreSpettacolo, match="non esiste"):
        timeline.carica(tmp_path / "spettacolo.yaml", CORSE)


def test_file_non_utf8(errori):
    (_, testo), = errori(TESTA.replace("Prova", "Tannhäuser").encode("latin-1"))
    assert "UTF-8" in testo


# -- avvisi: il file va bene, ma c'e' qualcosa di strano -----------------------

def avvisi(s):
    return " | ".join(testo for _, testo in s.avvisi)


BUONO = evento("{t: 1, luce: {n: 1, valore: 0, durata: 1}}")


def test_nessun_avviso_su_un_file_buono(carica):
    assert carica(BUONO).avvisi == ()


def test_avviso_voce_sconosciuta(carica):
    s = carica(BUONO + "luci: 3\n")
    assert s.avvisi[0][0] == PRIMA_RIGA + 1 and "luci" in avvisi(s)


def test_avviso_video_che_manca(carica, cartella):
    (cartella / "media" / "atto1.mp4").unlink()
    assert "atto1.mp4" in avvisi(carica(BUONO))


def test_avviso_senza_immagine_di_attesa(carica):
    s = carica(BUONO.replace("  immagine: media/attesa.png\n", ""))
    assert s.immagine is None and "nero" in avvisi(s)


def test_avviso_corse_diverse_da_quelle_misurate(carica):
    s = carica("plastico: {corse_mm: [150, 150, 200, 200, 150, 150]}\n" + BUONO)
    assert s.avvisi[0][0] == 1
    assert "colonna 5: 150 mm invece di 198" in avvisi(s)


def test_corse_uguali_a_quelle_misurate(carica):
    s = carica("plastico: {corse_mm: [147, 146, 148, 148, 198, 197]}\n" + BUONO)
    assert s.avvisi == ()


def test_avviso_colonna_gia_in_posizione(carica):
    s = carica(evento("{t: 1, colonna: {n: 1, a: 0, durata: 5}}"))
    assert "colonna 1" in avvisi(s) and "non si muove" in avvisi(s)


def test_avviso_nessun_evento(carica):
    assert "nessun evento" in avvisi(carica(TESTA + "  []\n"))


# -- da terminale ----------------------------------------------------------------

def lancia(percorso):
    return subprocess.run([sys.executable, "-B", str(PI / "timeline.py"), str(percorso)],
                          capture_output=True, text=True)


def test_da_terminale_file_buono(cartella):
    (cartella / "s.yaml").write_text(BUONO, encoding="utf-8")
    r = lancia(cartella / "s.yaml")
    assert r.returncode == 0, r.stderr
    assert "OK" in r.stdout and "Prova" in r.stdout


def test_da_terminale_file_sbagliato(cartella):
    (cartella / "s.yaml").write_text(evento("{t: 1}"), encoding="utf-8")
    r = lancia(cartella / "s.yaml")
    assert r.returncode == 1
    assert f"riga {PRIMA_RIGA}" in r.stderr and "Traceback" not in r.stderr
