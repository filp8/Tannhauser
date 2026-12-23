"""Prove di servizio.py, del blocco della porta e dello script di installazione."""

import shutil
import socket
import subprocess
from pathlib import Path

import pytest
from conftest import CORSE  # noqa: F401  (mette renat/pi nel percorso)

import servizio
from octopus import Octopus, OctopusError

PI = Path(servizio.__file__).resolve().parent


@pytest.fixture
def systemd(tmp_path, monkeypatch):
    """Quello che systemd riceve: una funzione che restituisce i messaggi arrivati."""
    presa = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    presa.bind(str(tmp_path / "notify"))
    presa.setblocking(False)
    monkeypatch.setenv("NOTIFY_SOCKET", str(tmp_path / "notify"))
    monkeypatch.setattr(servizio, "_ultimo_battito", 0.0)

    def ricevuti():
        messaggi = []
        while True:
            try:
                messaggi.append(presa.recv(4096).decode())
            except BlockingIOError:
                return messaggi

    yield ricevuti
    presa.close()


def test_pronto_e_stato(systemd):
    assert servizio.attivo()
    servizio.pronto()
    servizio.stato("ATTESA")
    assert systemd() == ["READY=1", "STATUS=ATTESA"]


def test_battito_al_massimo_uno_al_secondo(systemd, monkeypatch):
    orologio = [100.0]
    monkeypatch.setattr(servizio.time, "monotonic", lambda: orologio[0])
    for passo in (0, 0.1, 0.5, 0.5, 0.1):
        orologio[0] += passo
        servizio.battito()
    assert systemd() == ["WATCHDOG=1"] * 2


def test_da_terminale_non_fa_niente(monkeypatch):
    monkeypatch.delenv("NOTIFY_SOCKET", raising=False)
    assert not servizio.attivo()
    servizio.pronto()
    servizio.battito()
    servizio.stato("ATTESA")


def test_systemd_che_non_risponde_non_ferma_il_programma(monkeypatch, tmp_path):
    monkeypatch.setenv("NOTIFY_SOCKET", str(tmp_path / "non-esiste"))
    servizio.stato("ATTESA")


def test_porta_usata_da_un_programma_alla_volta(scheda):
    octopus = scheda()
    with Octopus(porta=octopus.porta):
        with pytest.raises(OctopusError, match="systemctl stop tannhauser"):
            Octopus(porta=octopus.porta)
    with Octopus(porta=octopus.porta) as oct:
        assert oct.ping()


def test_octopus_avvisa_mentre_aspetta(scheda):
    volte = []
    with Octopus(porta=scheda().porta) as oct:
        oct.quando_aspetta = lambda: volte.append(1)
        oct.attendi(0.2)
    assert len(volte) > 2


# -- installa_servizio.sh ------------------------------------------------------------

@pytest.fixture
def mostra():
    """Il file del servizio, come lo scriverebbe lo script."""
    def _mostra(*argomenti):
        r = subprocess.run(["bash", str(PI / "installa_servizio.sh"), "--mostra", *argomenti],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return r.stdout
    return _mostra


def test_file_del_servizio(mostra):
    testo = mostra("prima_prova.yaml", "--senza-video")
    assert f"ExecStart=/usr/bin/python3 -B {PI}/museo.py --log {PI}/log prima_prova.yaml --senza-video\n" in testo
    assert f"WorkingDirectory={PI}\n" in testo
    assert "@" not in testo.replace("getty@tty1", "")       # nessun segnaposto rimasto


@pytest.mark.skipif(not shutil.which("systemd-analyze"), reason="serve systemd")
def test_systemd_accetta_il_file(mostra, tmp_path):
    (tmp_path / "tannhauser.service").write_text(mostra())
    r = subprocess.run(["systemd-analyze", "verify", "--man=no", str(tmp_path / "tannhauser.service")],
                       capture_output=True, text=True)
    nostri = [riga for riga in r.stderr.splitlines() if "tannhauser" in riga]
    assert r.returncode == 0 and not nostri, r.stderr


# Quella del Pi del museo, senza a capo finale
CMDLINE = ("console=serial0,115200 console=tty1 root=PARTUUID=7f9cf06e-02 rootfstype=ext4 fsck.repair=yes "
           "rootwait ds=nocloud;i=rpi-imager-1793240683249 cfg80211.ieee80211_regdom=IT")
SILENZIOSA = (CMDLINE.replace("console=tty1", "console=tty3")
              + " quiet loglevel=3 vt.global_cursor_default=0 logo.nologo\n")


@pytest.fixture
def installa(tmp_path):
    """Lo script con sudo, gpiozero e lgpio finti: niente tocca il sistema."""
    finti = tmp_path / "finti"
    finti.mkdir()
    (finti / "sudo").write_text('#!/bin/bash\necho "$@" >> "$FINTI/comandi"\n'
                                'case "$1" in\n'
                                '  tee) cat > "$FINTI/$(basename "$2")" ;;\n'
                                '  cp|mv) [[ "$*" == *"$FINTI"* ]] && "$@" ;;\n'
                                'esac\nexit 0\n')
    (finti / "sudo").chmod(0o755)
    (finti / "gpiozero.py").touch()
    (finti / "lgpio.py").touch()

    (finti / "cmdline.txt").write_text(CMDLINE)

    def _installa(*argomenti, risposta="n", **ambiente):
        r = subprocess.run(["bash", str(PI / "installa_servizio.sh"), *argomenti],
                           capture_output=True, text=True, input=risposta + "\n",
                           env={"PATH": f"{finti}:/usr/bin:/bin", "FINTI": str(finti),
                                "CMDLINE": str(finti / "cmdline.txt"),
                                "PYTHONPATH": str(finti), **ambiente})
        comandi = finti / "comandi"
        return r, comandi.read_text().splitlines() if comandi.exists() else [], finti
    return _installa


def test_installazione(installa, mostra):
    r, comandi, finti = installa("prima_prova.yaml", "--senza-video")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (finti / "tannhauser.service").read_text() == mostra("prima_prova.yaml", "--senza-video")
    assert "RuntimeWatchdogSec=15" in (finti / "tannhauser.conf").read_text()
    assert comandi[-2:] == ["systemctl daemon-reload", "systemctl enable tannhauser"]
    assert not any("start" in c or "--now" in c for c in comandi)       # niente si muove


def test_non_installa_con_uno_spettacolo_sbagliato(installa, tmp_path):
    (tmp_path / "s.yaml").write_text("eventi: []\n")
    r, comandi, _ = installa(str(tmp_path / "s.yaml"), "--senza-video")
    assert r.returncode == 1 and comandi == [] and "manca video" in r.stderr


def test_non_installa_se_manca_qualcosa(installa):
    r, comandi, _ = installa("prima_prova.yaml", "--senza-video", PYTHONPATH="")
    if r.returncode == 0:
        pytest.skip("qui gpiozero c'e' davvero")
    assert "apt install -y python3-gpiozero python3-lgpio" in r.stdout and comandi == []


def test_togliere_il_servizio(installa):
    r, comandi, _ = installa("--togli")
    assert r.returncode == 0
    assert comandi[0] == "systemctl disable --now tannhauser"
    assert comandi[1].startswith("rm -f /etc/systemd/system/tannhauser.service ")


def test_nasconde_il_testo_di_avvio(installa):
    r, _, finti = installa("prima_prova.yaml", "--senza-video", risposta="s")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (finti / "cmdline.txt").read_text() == SILENZIOSA
    assert (finti / "cmdline.txt.prima_del_museo").read_text() == CMDLINE


def test_installare_due_volte_non_cambia_niente(installa):
    installa("prima_prova.yaml", "--senza-video", risposta="s")
    r, _, finti = installa("prima_prova.yaml", "--senza-video", risposta="s")
    assert r.returncode == 0 and (finti / "cmdline.txt").read_text() == SILENZIOSA
    assert (finti / "cmdline.txt.prima_del_museo").read_text() == CMDLINE


def test_senza_conferma_il_testo_di_avvio_resta(installa):
    r, _, finti = installa("prima_prova.yaml", "--senza-video")
    assert r.returncode == 0 and (finti / "cmdline.txt").read_text() == CMDLINE


@pytest.mark.parametrize("strana", ["", "riga uno\nriga due\n", "console=tty1 quiet\n"])
def test_un_file_di_avvio_strano_non_si_tocca(installa, tmp_path, strana):
    (tmp_path / "finti" / "cmdline.txt").write_text(strana)
    r, _, finti = installa("prima_prova.yaml", "--senza-video", risposta="s")
    assert r.returncode == 0 and "non lo tocco" in r.stdout
    assert (finti / "cmdline.txt").read_text() == strana


def test_togliere_rimette_il_testo_di_avvio(installa):
    installa("prima_prova.yaml", "--senza-video", risposta="s")
    _, _, finti = installa("--togli")
    assert (finti / "cmdline.txt").read_text() == CMDLINE
    assert not (finti / "cmdline.txt.prima_del_museo").exists()
