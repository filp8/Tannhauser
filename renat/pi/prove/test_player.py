"""Prove di player.py con un mpv simulato (finto_mpv.py), senza schermo.

Dalla cartella del repository:  python3 -m pytest renat/pi/prove
"""

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

PI = Path(__file__).resolve().parents[1]
FINTO = Path(__file__).with_name("finto_mpv.py")
sys.path.insert(0, str(PI))

from player import ErrorePlayer, Player, scegli_modo, schermo_collegato  # noqa: E402


@pytest.fixture
def registro(tmp_path, monkeypatch):
    """Quello che il finto mpv ha ricevuto."""
    log = tmp_path / "comandi.log"
    monkeypatch.setenv("FINTO_MPV_LOG", str(log))
    return lambda: [json.loads(r) for r in log.read_text().splitlines()]


@pytest.fixture
def player(registro):
    with Player(programma=str(FINTO), timeout=1.0) as p:
        yield p


@pytest.fixture
def video(tmp_path):
    def _video(contenuto):
        percorso = tmp_path / f"{contenuto}.mp4"
        percorso.write_text(contenuto)
        return percorso
    return _video


@pytest.fixture
def immagine(tmp_path):
    percorso = tmp_path / "attesa.png"
    percorso.touch()
    return percorso


def aspetta_la_fine(player, limite=3.0):
    scadenza = time.monotonic() + limite
    while player.tempo() is not None:
        assert time.monotonic() < scadenza, "il video non finisce"
        time.sleep(0.01)


def test_il_tempo_segue_il_video(player, video):
    player.avvia(video("durata=5"))
    prima = player.tempo()
    time.sleep(0.3)
    assert player.tempo() - prima == pytest.approx(0.3, abs=0.05)


def test_avvia_restituisce_la_durata(player, video):
    assert player.avvia(video("durata=5")) == 5


def test_a_fine_video_il_tempo_e_none(player, video):
    player.avvia(video("durata=0.2"))
    assert player.tempo() is not None
    aspetta_la_fine(player)
    assert player.tempo() is None


def test_tempo_non_ancora_disponibile(player, video):
    player.avvia(video("in-ritardo=5"))
    assert player.tempo() == pytest.approx(0.1, abs=0.05)


def test_senza_video_il_tempo_e_none(player, immagine):
    assert player.tempo() is None
    player.attesa(immagine)
    assert player.tempo() is None


def test_il_video_prende_il_posto_dell_immagine(player, video, immagine):
    player.attesa(immagine)
    player.avvia(video("durata=5"))
    time.sleep(0.05)
    assert player.tempo() > 0           # la fine dell'immagine non e' la fine del video


def test_piu_spettacoli_di_seguito(player, video, immagine):
    for _ in range(3):
        player.attesa(immagine)
        player.avvia(video("durata=0.1"))
        aspetta_la_fine(player)


def test_attesa_interrompe_il_video(player, video, immagine, registro):
    player.avvia(video("durata=5"))
    player.attesa(immagine)
    assert player.tempo() is None
    assert registro()[-1] == ["loadfile", str(immagine), "replace"]


def test_attesa_senza_immagine_e_nero(player, video, registro):
    player.avvia(video("durata=5"))
    player.attesa(None)
    assert player.tempo() is None
    assert registro()[-1] == ["stop"]
    player.avvia(video("durata=5"))
    assert player.tempo() is not None


def test_video_che_manca(player, tmp_path):
    with pytest.raises(ErrorePlayer, match="non trovo .*manca.mp4"):
        player.avvia(tmp_path / "manca.mp4")


def test_video_che_non_si_apre(player, video):
    with pytest.raises(ErrorePlayer, match="rotto.mp4.*unrecognized file format"):
        player.avvia(video("rotto"))


def test_dopo_un_video_rotto_si_puo_continuare(player, video, immagine):
    with pytest.raises(ErrorePlayer):
        player.avvia(video("rotto"))
    player.attesa(immagine)
    player.avvia(video("durata=5"))
    assert player.tempo() is not None


def test_uscita_video_che_non_funziona(player, video):
    with pytest.raises(ErrorePlayer, match="schermo"):
        player.avvia(video("senza-schermo"))


def test_errore_a_meta_video(player, video):
    player.avvia(video("si-rovina"))
    with pytest.raises(ErrorePlayer, match="loading failed"):
        aspetta_la_fine(player)


def test_mpv_che_si_chiude(player, video):
    player.avvia(video("crash"))
    with pytest.raises(ErrorePlayer, match="si e' chiuso"):
        aspetta_la_fine(player)
    assert not player.vivo


def test_mpv_che_non_risponde(player, video):
    player.avvia(video("blocco"))
    t0 = time.monotonic()
    with pytest.raises(ErrorePlayer, match="non risponde"):
        aspetta_la_fine(player)
    assert time.monotonic() - t0 < 2


def test_mpv_lento_a_partire(registro, monkeypatch):
    monkeypatch.setenv("FINTO_MPV_AVVIO", "0.6")
    with Player(programma=str(FINTO), timeout=0.2) as p:
        assert p.vivo


def test_mpv_non_installato():
    with pytest.raises(ErrorePlayer, match="apt install mpv"):
        Player(programma="mpv-che-non-esiste")


def test_close_chiude_mpv(registro):
    p = Player(programma=str(FINTO))
    assert p.vivo
    p.close()
    assert not p.vivo
    assert registro()[-1] == "chiuso"
    p.close()                           # due volte non fa danni


def test_close_anche_se_mpv_e_bloccato(registro, video):
    p = Player(programma=str(FINTO), timeout=0.3)
    p.avvia(video("blocco"))
    time.sleep(0.4)
    p.close()
    assert not p.vivo


def test_se_il_programma_muore_mpv_si_chiude(registro):
    codice = (f"import sys, os; sys.path.insert(0, {str(PI)!r}); from player import Player; "
              f"p = Player(programma={str(FINTO)!r}); p.attesa(None); os._exit(9)")
    subprocess.run([sys.executable, "-B", "-c", codice], check=False)
    time.sleep(0.3)
    assert registro()[-1] == "chiuso"


def test_opzioni_in_piu(registro):
    with Player(programma=str(FINTO), opzioni=["--vo=null"]) as p:
        p.attesa(None)
    argomenti = registro()[0]["argomenti"]
    assert argomenti[-1] == "--vo=null"         # per ultime: vincono sulle altre
    assert "--idle=yes" in argomenti


# Lo schermo 4K collegato al Pi il 23/12/2026 (alcune righe)
MODI_4K = """\
Available modes for drm-connector=0.HDMI-A-1
  Mode 0: 3840x2160 (3840x2160@30.00Hz)
  Mode 2: 2560x1440 (2560x1440@59.95Hz)
  Mode 3: 1920x1080 (1920x1080@60.00Hz)
  Mode 4: 1920x1080 (1920x1080@59.94Hz)
  Mode 5: 1920x1080 (1920x1080@50.00Hz)
  Mode 15: 1280x720 (1280x720@50.00Hz)
Cannot retrieve DRM resources: Operation not supported
"""


@pytest.mark.parametrize("modi, atteso", [
    (MODI_4K, "1920x1080@50.00"),
    (MODI_4K.replace("1920x1080@50.00Hz", "1920x1080@25.00Hz"), "1920x1080@60.00"),
    ("  Mode 0: 1920x1080 (1920x1080@59.94Hz)\n", "1920x1080@59.94"),
    ("  Mode 0: 1280x800 (1280x800@59.91Hz)\n", None),
    ("Cannot retrieve DRM resources: Operation not supported\n", None),
])
def test_sceglie_il_full_hd_a_50_hz(modi, atteso):
    assert scegli_modo(modi) == atteso


def test_uno_schermo_4k_si_usa_in_full_hd(registro, monkeypatch):
    monkeypatch.setenv("FINTO_MPV_MODI", MODI_4K)
    with Player(programma=str(FINTO)):
        pass
    assert "--drm-mode=1920x1080@50.00" in registro()[0]["argomenti"]


def test_scrive_un_testo_sullo_schermo(player, registro):
    player.scrivi("riga 3: costa 5$ {davvero}")
    comandi = [c for c in registro()[1:] if isinstance(c, list) and c[0] == "set_property"]
    assert ["set_property", "osd-level", 1] in comandi
    assert comandi[-1] == ["set_property", "osd-msg1", "riga 3: costa 5$$ {davvero}"]  # $ e' speciale


@pytest.mark.parametrize("prese, atteso", [
    ({"card1-HDMI-A-1": "connected", "card1-HDMI-A-2": "disconnected", "card1-Writeback-1": "unknown"}, True),
    ({"card1-HDMI-A-1": "disconnected", "card1-HDMI-A-2": "connected"}, True),
    ({"card1-HDMI-A-1": "disconnected", "card1-HDMI-A-2": "disconnected", "card1-Writeback-1": "unknown"}, False),
    ({}, True),                         # non si sa: si prova lo stesso
])
def test_schermo_collegato(tmp_path, prese, atteso):
    for nome, stato in prese.items():
        (tmp_path / nome).mkdir()
        (tmp_path / nome / "status").write_text(stato + "\n")
    assert schermo_collegato(tmp_path) is atteso


def test_un_immagine_sola_non_resta_in_coda(player, registro):
    """Con la coda di base (3) mpv non mostra un'immagine che ne sostituisce un'altra: aspetta
    altri fotogrammi, che non arrivano. Visto sul Pi il 23/12/2026, schermata di manutenzione."""
    player.attesa(None)
    assert "--swapchain-depth=1" in registro()[0]["argomenti"]


def test_senza_full_hd_decide_mpv(player, registro):
    player.attesa(None)
    assert not any(a.startswith("--drm-mode") for a in registro()[0]["argomenti"])


def test_leggere_il_tempo_e_veloce(player, video):
    player.avvia(video("durata=5"))
    t0 = time.monotonic()
    for _ in range(100):
        player.tempo()
    assert (time.monotonic() - t0) / 100 < 0.005


# -- prova_player.py, lo script per il Pi ----------------------------------------

def test_prova_player(player, video, immagine, capsys):
    from prova_player import prova

    assert prova(player, video("durata=0.5"), immagine, pausa=0.05)
    testo = capsys.readouterr().out
    assert "PROVA SUPERATA" in testo and "durata 0.5 s" in testo


def test_prova_player_solo_un_pezzo(player, video, capsys):
    from prova_player import prova

    t0 = time.monotonic()
    assert prova(player, video("durata=60"), secondi=0.3, pausa=0.05)
    assert time.monotonic() - t0 < 2
    assert player.tempo() is None


def test_prova_player_video_che_finisce_prima(player, video, capsys):
    from prova_player import prova

    player.proprieta_vera = player.proprieta
    player.proprieta = lambda nome: 9.0 if nome == "duration" else player.proprieta_vera(nome)
    assert not prova(player, video("durata=0.3"), pausa=0.05)
    assert "finito a" in capsys.readouterr().out
