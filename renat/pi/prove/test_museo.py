"""Prove di museo.py: gli stati con pezzi finti, poi giri interi con il
firmware vero nel simulatore."""

import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from conftest import CORSE

import config
import museo
import regia
import timeline
from octopus import Octopus, OctopusError
from player import ErrorePlayer, Player

FINTO = Path(__file__).with_name("finto_mpv.py")
SCALA = 4


class Basta(Exception):
    """La prova e' finita: nessuno la gestisce, quindi esce da gira()."""


class Registrato(museo.Museo):
    """Un Museo che ricorda gli stati attraversati."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.storia = []

    def _entra(self, stato):
        super()._entra(stato)
        self.storia.append(stato)


class FintoPulsante:
    """Preme tante volte, poi finisce tutto. vuote: letture a vuoto prima di premere."""

    def __init__(self, volte, vuote=0):
        self.volte = volte
        self.vuote = vuote
        self.dimenticate = 0

    in_sospeso = False

    def azzera(self):
        self.dimenticate += self.in_sospeso

    def premuto(self):
        if self.vuote:
            self.vuote -= 1
            return False
        if self.volte == 0:
            raise Basta
        self.volte -= 1
        return True

    def close(self):
        pass


class Finti:
    """Octopus, player e funzioni della regia che segnano tutto in un diario."""

    def __init__(self, monkeypatch):
        self.diario = []
        self.guasti = {}            # {"prepara": [errore o None, ...]} una voce per chiamata
        self.uptime = 100
        self.vivo = True
        self.cavo = [True]          # la porta c'e'? l'ultimo valore resta
        self.schermo = [True]       # lo schermo e' acceso? l'ultimo valore resta
        for nome in ("prepara", "a_riposo", "rappresenta"):
            monkeypatch.setattr(regia, nome, lambda *a, _n=nome, **k: self.fai(_n))
        monkeypatch.setattr(regia, "mostra_attesa", lambda *a: self.fai("immagine"))
        monkeypatch.setattr(museo, "dormi", lambda s: self.fai(f"dormi {s:g}"))
        monkeypatch.setattr(museo, "octopus_collegata", self.collegata)
        monkeypatch.setattr(museo, "CONTROLLO", 0)

    def fai(self, nome):
        self.diario.append(nome)
        if len(self.diario) > 500:
            raise Basta
        attesi = self.guasti.get(nome)
        errore = attesi.pop(0) if attesi else None
        if errore:
            raise errore
        return regia.Scaletta(None, SPETTACOLO)

    def collegata(self, porta):
        return self.cavo.pop(0) if len(self.cavo) > 1 else self.cavo[0]

    def schermo_acceso(self):
        return self.schermo.pop(0) if len(self.schermo) > 1 else self.schermo[0]

    # Octopus
    def pulsante(self, valore, ms=0):
        self.fai(f"luce {valore}")

    def pulsante_respiro(self, periodo_ms):
        self.fai("luce respira")

    def attendi(self, secondi):
        pass

    def status(self):
        self.fai("status")
        return {"uptime": self.uptime, "homed": [1] * 6}

    def stop(self):
        self.fai("stop")

    def led(self, n, valore):
        self.fai(f"led {n} {valore}")

    # Player
    def tempo(self):
        return self.fai("tempo") and None

    def attesa(self, immagine=None):
        self.fai("manutenzione" if immagine is None else str(immagine))

    def close(self):
        self.fai("chiudi")

    def indici(self, nome):
        return [i for i, v in enumerate(self.diario) if v == nome]


SPETTACOLO = timeline.Spettacolo("prova", Path("v.mp4"), None, {c: 0 for c in range(1, 7)},
                                 {1: 150, 2: 0, 3: 0, 4: 0}, (), ())


@pytest.fixture
def finti(monkeypatch):
    return Finti(monkeypatch)


@pytest.fixture
def gira(finti):
    """Fa girare il museo per tante pressioni. Restituisce il museo, con la sua storia."""
    def _gira(pressioni, vuote=0, manutenzione=None, **voci):
        cfg = config.controlla({"pausa": 0, "homing_ogni": 100, **voci})
        m = Registrato(SPETTACOLO, cfg, FintoPulsante(pressioni, vuote),
                        apri_octopus=lambda: finti.fai("apri octopus") and finti,
                        apri_player=lambda: finti.fai("apri player") and finti,
                        manutenzione=manutenzione, schermo_acceso=finti.schermo_acceso)
        with pytest.raises(Basta):
            m.gira()
        return m
    return _gira


GIRO = ["ATTESA", "SPETTACOLO", "PAUSA"]


def test_giro_normale(gira, finti):
    m = gira(2)
    assert m.storia == ["PREPARAZIONE", *GIRO, *GIRO, "ATTESA"]
    assert finti.diario.count("prepara") == 1 and finti.diario.count("rappresenta") == 2


def test_la_luce_del_pulsante_e_accesa_solo_in_attesa(gira, finti):
    gira(1)
    luci = [v for v in finti.diario if v.startswith("luce") or v == "rappresenta"]
    assert luci[:4] == ["luce respira", "luce 0", "rappresenta", "luce respira"]


def test_le_pressioni_durante_lo_spettacolo_non_contano(gira, monkeypatch):
    def premi_durante(oct, player, spettacolo):
        FintoPulsante.in_sospeso = True         # come l'Event di Pulsante: resta segnata
        return regia.Scaletta(None, SPETTACOLO)

    monkeypatch.setattr(FintoPulsante, "in_sospeso", False, raising=False)
    monkeypatch.setattr(regia, "rappresenta", premi_durante)
    m = gira(1)
    assert m.pulsante.dimenticate == 1
    assert m.storia.count("SPETTACOLO") == 1


def test_homing_ogni_n_spettacoli_durante_la_pausa(gira, finti):
    m = gira(4, homing_ogni=2)
    assert m.storia.count("SPETTACOLO") == 4
    mosse = [v for v in finti.diario if v in ("prepara", "rappresenta")]
    assert mosse == ["prepara", "rappresenta", "rappresenta", "prepara",
                     "rappresenta", "rappresenta", "prepara"]


def test_video_che_si_interrompe_non_e_un_guasto_del_plastico(gira, finti):
    finti.guasti["rappresenta"] = [ErrorePlayer("mpv si e' chiuso")]
    m = gira(2)
    assert m.storia == ["PREPARAZIONE", *GIRO, *GIRO, "ATTESA"]
    assert finti.diario.count("apri player") == 2


def test_guasto_durante_lo_spettacolo(gira, finti):
    finti.guasti["rappresenta"] = [OctopusError("colonna 2: FC_MIN raggiunto")]
    m = gira(1)
    assert m.storia == ["PREPARAZIONE", "ATTESA", "SPETTACOLO", "ERRORE", "PREPARAZIONE", "ATTESA"]
    guasto = finti.indici("rappresenta")[0]
    assert finti.diario[guasto + 1] == "stop"               # prima di tutto i motori
    assert "manutenzione" in finti.diario[guasto:]
    assert finti.diario.count("apri octopus") == 2 and finti.diario.count("prepara") == 2


def test_schermata_di_manutenzione(gira, finti):
    """Quella del progetto, che va copiata in media/ accanto a spettacolo.yaml."""
    immagine = Path(museo.__file__).parent / "media" / "manutenzione.png"
    finti.guasti["rappresenta"] = [OctopusError("disturbo")]
    gira(1, manutenzione=immagine)
    assert str(immagine) in finti.diario
    assert immagine.read_bytes()[16:24] == bytes([0, 0, 1920 >> 8, 1920 & 255, 0, 0, 1080 >> 8, 1080 & 255])


def test_dopo_tre_recuperi_falliti_resta_fermo(gira, finti):
    finti.guasti["prepara"] = [regia.ErroreRegia("filo staccato")] * 10
    m = gira(1)
    assert m.storia == ["PREPARAZIONE", "ERRORE"] * 4 + ["FERMO"]
    assert finti.diario.count("prepara") == 4               # il primo avvio e tre recuperi


def test_uno_spettacolo_riuscito_azzera_i_guasti(gira, finti):
    guasto = OctopusError("disturbo")
    finti.guasti["rappresenta"] = [guasto, None] * 6
    m = gira(12)
    assert "FERMO" not in m.storia and m.storia.count("ERRORE") == 6


def test_guasti_a_ripetizione_anche_se_l_homing_riesce(gira, finti):
    finti.guasti["rappresenta"] = [OctopusError("disturbo")] * 10
    m = gira(10)
    assert m.storia[-1] == "FERMO" and finti.diario.count("rappresenta") == 4


def test_octopus_scollegata_aspetta_senza_contare_i_tentativi(gira, finti):
    finti.guasti["prepara"] = [OctopusError("cavo staccato")]
    finti.cavo = [True] + [False] * 20 + [True]
    m = gira(0)
    assert m.storia == ["PREPARAZIONE", "ERRORE", "PREPARAZIONE", "ATTESA"]
    assert finti.diario.count("dormi 5") >= 20


def test_all_accensione_aspetta_la_octopus(gira, finti):
    """Il Pi puo' partire prima della Octopus: non e' un guasto."""
    finti.cavo = [False] * 3 + [True]
    m = gira(0)
    assert m.storia == ["PREPARAZIONE", "ATTESA"]
    assert finti.diario.count("dormi 1") == 3 and finti.diario.index("immagine") < finti.diario.index("dormi 1")


def test_schermo_che_si_accende_dopo_il_pi(gira, finti):
    """Al museo tutto si accende insieme e un televisore puo' essere piu' lento del Pi."""
    finti.schermo = [False] * 40 + [True]
    m = gira(1)
    assert m.storia == ["PREPARAZIONE", *GIRO, "ATTESA"]
    assert finti.diario.count("dormi 1") >= 39
    assert finti.diario.index("dormi 1") < finti.diario.index("apri player")


def test_schermo_spento_e_riacceso_in_attesa(gira, finti):
    finti.schermo = [True, True, True, False, False, False, True]
    m = gira(1, vuote=6)
    assert m.storia == ["PREPARAZIONE", *GIRO, "ATTESA"]        # non e' un guasto
    assert finti.diario.count("apri player") == 2               # mpv nuovo, per ridare il segnale
    riaperto = finti.indici("apri player")[1]
    assert "luce 0" in finti.diario[:riaperto]                  # intanto il pulsante non invita a premere
    assert finti.diario[riaperto + 1] == "immagine" and "luce respira" in finti.diario[riaperto:]


def test_schermo_spento_durante_un_guasto(gira, finti):
    """Senza schermo non si puo' mostrare la manutenzione, ma il recupero va avanti."""
    finti.guasti["rappresenta"] = [OctopusError("disturbo")]
    m = gira(1)
    assert "ERRORE" in m.storia and m.storia[-1] == "ATTESA"


def test_fermo_mostra_la_manutenzione_quando_lo_schermo_torna(gira, finti):
    finti.guasti["prepara"] = [regia.ErroreRegia("filo staccato")] * 10
    finti.guasti["manutenzione"] = [None, None, None, ErrorePlayer("mpv si e' chiuso")]
    m = gira(0)
    assert m.storia[-1] == "FERMO"
    assert finti.diario.count("manutenzione") == 5


def test_octopus_appena_riattaccata_che_non_risponde_subito(gira, finti):
    """Successo il 23/12/2026: porta aperta 0,7 s dopo il riattacco, nessuna risposta, poi tutto bene."""
    finti.guasti["apri octopus"] = [OctopusError("nessuna risposta entro 2 s"),
                                    PermissionError(13, "Permission denied")]
    m = gira(0)
    assert m.storia == ["PREPARAZIONE", "ATTESA"]
    assert finti.diario.count("apri octopus") == 3


def test_octopus_che_non_risponde_mai(gira, finti):
    finti.guasti["apri octopus"] = [OctopusError("nessuna risposta entro 2 s")] * 3
    m = gira(0)
    assert m.storia == ["PREPARAZIONE", "ERRORE", "PREPARAZIONE", "ATTESA"]


def test_octopus_che_non_arriva_all_accensione(gira, finti):
    finti.cavo = [False] * 60 + [True]
    m = gira(0)
    assert m.storia == ["PREPARAZIONE", "ERRORE", "PREPARAZIONE", "ATTESA"]


def test_octopus_che_si_riavvia_in_attesa(gira, finti):
    uptime = iter([100, 105, 3])
    finti.status = lambda: {"uptime": next(uptime, 200), "homed": [1] * 6, "reset": "IWDG"}
    m = gira(1, vuote=4)
    assert m.storia == ["PREPARAZIONE", "ATTESA", "ERRORE", "PREPARAZIONE", *GIRO, "ATTESA"]


def test_mpv_che_si_chiude_in_attesa(gira, finti):
    finti.guasti["tempo"] = [None, ErrorePlayer("mpv si e' chiuso")]
    m = gira(1, vuote=4)
    assert m.storia == ["PREPARAZIONE", "ATTESA", "ERRORE", "PREPARAZIONE", *GIRO, "ATTESA"]


def test_all_uscita_ferma_e_spegne(gira, finti):
    gira(0)
    coda = finti.diario[finti.indici("luce respira")[-1]:]
    assert coda.index("stop") < coda.index("led 1 0")
    assert "luce 0" in coda and coda.count("chiudi") == 2


# -- con il firmware vero ------------------------------------------------------------

@pytest.fixture
def vero(scheda, tmp_path, monkeypatch):
    """Museo con octopus.py, player.py e regia.py veri. vero(pulsante) -> (museo, scheda)."""
    (tmp_path / "s.yaml").write_text("""\
spettacolo: {nome: "Prova", video: atto1.mp4}
riposo: {immagine: attesa.png, colonne: [0, 0, 0, 0, 0, 0], luci: {1: 150}}
eventi:
  - {t: 0.5, colonne: {a: [5, 5, 5, 5, 5, 5], durata: 3}}
  - {t: 1, luce: {n: 2, valore: 800, durata: 1}}
""")
    (tmp_path / "atto1.mp4").write_text("durata=4")
    (tmp_path / "attesa.png").touch()
    monkeypatch.setenv("FINTO_MPV_SCALA", str(SCALA))
    monkeypatch.setattr(museo, "RIPROVA", 0.3)

    def _vero(pulsante):
        octopus = scheda(SCALA)
        cfg = config.controlla({"porta": octopus.porta, "corse": CORSE, "pausa": 0.2})

        def apri_octopus():
            oct = Octopus(porta=octopus.porta, battito=0.4)
            config.applica(oct, cfg)
            return oct

        s = timeline.carica(tmp_path / "s.yaml", CORSE)
        return Registrato(s, cfg, pulsante, apri_octopus,
                          lambda: Player(programma=str(FINTO), timeout=1)), octopus
    return _vero


def test_due_spettacoli_veri(vero):
    m, octopus = vero(FintoPulsante(2))
    with pytest.raises(Basta):
        m.gira()
    assert m.storia == ["PREPARAZIONE", *GIRO, *GIRO, "ATTESA"]
    comandi = [r for _, r in octopus.righe()]
    assert comandi.count("HOME 1,2,3,4,5,6") == 1
    assert sum(r.startswith("GOTO") for r in comandi) == 2 * 12
    assert not [r for _, r in octopus.righe(">") if "ERR" in r]


def test_cavo_usb_staccato_e_riattaccato(vero, scheda):
    class Staccato(FintoPulsante):
        def premuto(self):
            self.volte -= 1
            if self.volte == 1:
                octopus[0].spegni()
                scheda(SCALA)           # si riaccende: posizioni perse, da rifare l'homing
                return False
            if self.volte == 0:
                return True
            if self.volte < 0:
                raise Basta
            return False

    octopus = []
    m, prima = vero(Staccato(3))
    octopus.append(prima)
    with pytest.raises(Basta):
        m.gira()
    assert m.storia == ["PREPARAZIONE", "ATTESA", "ERRORE", "PREPARAZIONE", *GIRO, "ATTESA"]
    assert "HOME 1,2,3,4,5,6" in [r for _, r in prima.righe()]


def lancia(tmp_path, porta, *argomenti):
    """museo.py come lo lancia systemd. Restituisce (processo, messaggi arrivati a systemd)."""
    (tmp_path / "config.yaml").write_text(f"porta: {porta}\ncorse: {CORSE}\npausa: 30\n")
    codice = (f"import sys, pathlib; sys.path.insert(0, {str(Path(museo.__file__).parent)!r}); "
              f"import config, museo; config.PERCORSO = pathlib.Path({str(tmp_path / 'config.yaml')!r}); "
              f"museo.main({[str(a) for a in argomenti]!r})")
    presa = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    presa.bind(str(tmp_path / "notify"))
    presa.settimeout(0.5)
    processo = subprocess.Popen([sys.executable, "-B", "-c", codice], text=True,
                                stdin=subprocess.PIPE, stderr=subprocess.PIPE,
                                env={**os.environ, "NOTIFY_SOCKET": str(tmp_path / "notify")})

    def messaggi():
        try:
            while True:
                yield presa.recv(4096).decode()
        except TimeoutError:
            pass

    return processo, messaggi


def test_come_servizio(vero, tmp_path):
    _, octopus = vero(None)
    p, messaggi = lancia(tmp_path, octopus.porta, tmp_path / "s.yaml", "--tastiera", "--senza-video",
                         "--log", tmp_path / "log")
    limite = threading.Timer(40, p.kill)
    limite.start()
    visto = []
    try:
        for riga in p.stderr:
            visto.append(riga)
            if riga.endswith("ATTESA\n"):
                while not any(r.startswith("PULS RESPIRO") for _, r in octopus.righe()):
                    time.sleep(0.05)
                time.sleep(0.2)                 # prima che si accenda la luce non conta
                p.stdin.write("\n")             # Invio = pulsante
                p.stdin.flush()
            elif riga.endswith("PAUSA\n"):
                p.send_signal(signal.SIGTERM)   # come systemctl stop
        assert p.wait(5) == 0
    finally:
        limite.cancel()
        p.kill()
    testo = "".join(visto)
    assert "spettacolo 1 finito" in testo and "Traceback" not in testo
    comandi = [r for _, r in octopus.righe()]
    assert comandi[-6:] == ["STOP *", "PULS 0", "LED 1 0", "LED 2 0", "LED 3 0", "LED 4 0"]

    arrivati = list(messaggi())
    assert arrivati[0] == "READY=1"
    assert [m for m in arrivati if m.startswith("STATUS")] == [
        "STATUS=PREPARAZIONE", "STATUS=ATTESA", "STATUS=SPETTACOLO", "STATUS=PAUSA"]
    assert arrivati.count("WATCHDOG=1") >= 4
    assert "spettacolo 1 finito" in (tmp_path / "log" / "museo.log").read_text()


def test_servizio_con_un_file_sbagliato_resta_fermo(tmp_path):
    """Se uscisse, systemd lo rilancerebbe e lo schermo resterebbe nero."""
    (tmp_path / "s.yaml").write_text("eventi: []\n")
    p, messaggi = lancia(tmp_path, "/non/esiste", tmp_path / "s.yaml", "--tastiera")
    try:
        time.sleep(2)
        assert p.poll() is None
        p.send_signal(signal.SIGTERM)
        assert p.wait(5) == 0
    finally:
        p.kill()
    arrivati = list(messaggi())
    assert "STATUS=FERMO" in arrivati and arrivati.count("WATCHDOG=1") >= 2
    assert "manca video" in p.stderr.read()


def test_file_sbagliato_l_errore_si_legge_sullo_schermo(monkeypatch):
    """Al museo non c'e' rete: chi cambia la scenografia deve capire dallo schermo cosa correggere."""
    scritto = []

    class Schermo:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def attesa(self, immagine=None):
            scritto.append(immagine)

        def scrivi(self, testo):
            scritto.append(testo)

    def basta(secondi):
        raise Basta

    monkeypatch.setattr(museo, "dormi", basta)
    monkeypatch.setattr(museo, "schermo_collegato", lambda: True)
    errore = timeline.ErroreSpettacolo("spettacolo.yaml", [(26, "colonna: n deve essere da 1 a 6, non 7")])
    with pytest.raises(Basta):
        museo.resta_fermo(errore, Schermo)
    assert scritto[0] is None
    assert "riga 26: colonna: n deve essere da 1 a 6, non 7" in scritto[1]


def test_video_che_manca_e_un_errore_da_correggere(tmp_path, monkeypatch):
    monkeypatch.delenv("NOTIFY_SOCKET", raising=False)
    (tmp_path / "s.yaml").write_text("spettacolo: {nome: x, video: media/atto1.mp4}\neventi: []\n")
    with pytest.raises(SystemExit, match="non trovo il video media/atto1.mp4"):
        museo.main([str(tmp_path / "s.yaml"), "--tastiera"])


def test_da_terminale_con_un_file_sbagliato_esce(tmp_path, monkeypatch):
    monkeypatch.delenv("NOTIFY_SOCKET", raising=False)
    (tmp_path / "s.yaml").write_text("eventi: []\n")
    with pytest.raises(SystemExit, match="manca video"):
        museo.main([str(tmp_path / "s.yaml"), "--tastiera"])
