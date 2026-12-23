"""Prove di prepara_scheda.sh e protezione.sh con sudo, mount e systemctl finti."""

import subprocess
from pathlib import Path

import pytest
from conftest import CORSE

import timeline

PI = Path(timeline.__file__).resolve().parent
FSTAB = """\
proc            /proc           proc    defaults          0       0
PARTUUID=7f9cf06e-01  /boot/firmware  vfat    defaults          0       2
PARTUUID=7f9cf06e-02  /               ext4    defaults,noatime  0       1
"""
CMDLINE = "console=serial0,115200 console=tty3 root=PARTUUID=7f9cf06e-02 rootfstype=ext4 rootwait quiet\n"


@pytest.fixture
def pi(tmp_path):
    """Un Pi finto. pi(script, argomenti) -> (risultato, comandi dati a sudo); pi.d = la sua cartella."""
    for c in ("bin", "etichette", "spettacolo", "log", "casa", "swap"):
        (tmp_path / c).mkdir()
    (tmp_path / "etichette" / "TANNHAUSER").touch()
    (tmp_path / "etichette" / "MUSEO_LOG").touch()
    (tmp_path / "fstab").write_text(FSTAB)
    (tmp_path / "cmdline.txt").write_text(CMDLINE)
    (tmp_path / "casa" / "test_audio_sync.mp4").write_bytes(b"video")
    (tmp_path / "bin" / "sudo").write_text(
        '#!/bin/bash\necho "$@" >> "$D/comandi"\n'
        'case "$1" in systemctl|mount|chown|apt-get|overlayroot-chroot) exit 0 ;; tee) '
        'case "$*" in *"$D"*) "$@" ;; *) cat > "$D/$(basename "${@: -1}")" ;; esac ;; '
        '*) case "$*" in *"$D"*) "$@" ;; esac ;; esac\n')      # il resto solo dentro la cartella di prova
    for nome in ("gpiozero", "lgpio"):
        (tmp_path / "bin" / f"{nome}.py").touch()
    (tmp_path / "bin" / "mpv").write_text("#!/bin/sh\n")
    (tmp_path / "bin" / "dpkg-query").write_text("#!/bin/sh\nexit 1\n")
    for eseguibile in ("sudo", "mpv", "dpkg-query"):
        (tmp_path / "bin" / eseguibile).chmod(0o755)

    def _pi(script, *argomenti, **ambiente):
        d = tmp_path
        r = subprocess.run(["bash", str(PI / script), *argomenti], capture_output=True, text=True, input="n\n",
                           env={"PATH": f"{d}/bin:/usr/bin:/bin:/usr/sbin", "D": str(d), "HOME": f"{d}/casa",
                                "PYTHONPATH": f"{d}/bin", "FSTAB": f"{d}/fstab", "ETICHETTE": f"{d}/etichette",
                                "SPETTACOLO": f"{d}/spettacolo", "LOG_MUSEO": f"{d}/log", "SWAP": f"{d}/swap",
                                "CMDLINE": f"{d}/cmdline.txt", **ambiente})
        comandi = d / "comandi"
        return r, comandi.read_text().splitlines() if comandi.exists() else []

    _pi.d = tmp_path
    return _pi


# -- prepara_scheda.sh -----------------------------------------------------------

def test_prepara_la_cartella_e_il_servizio(pi):
    r, comandi = pi("prepara_scheda.sh")
    assert r.returncode == 0, r.stdout + r.stderr
    righe = (pi.d / "fstab").read_text().splitlines()
    assert righe[:3] == FSTAB.splitlines()
    assert righe[3].startswith(f"LABEL=TANNHAUSER {pi.d}/spettacolo vfat ro,nofail,")
    assert righe[4].startswith(f"LABEL=MUSEO_LOG {pi.d}/log ext4 ")
    assert (pi.d / "fstab.prima_del_museo").read_text() == FSTAB
    servizio = (pi.d / "tannhauser.service").read_text()
    assert f"museo.py --log {pi.d}/log {pi.d}/spettacolo/spettacolo.yaml\n" in servizio
    # si scrive nella cartella solo per il tempo di riempirla
    monta = [c for c in comandi if c.startswith("mount")]
    assert monta == ["mount -a", f"mount -o remount,rw {pi.d}/spettacolo", f"mount -o remount,ro {pi.d}/spettacolo"]


def test_lo_spettacolo_di_prova_funziona_e_windows_legge_le_istruzioni(pi):
    pi("prepara_scheda.sh")
    s = timeline.carica(pi.d / "spettacolo" / "spettacolo.yaml", CORSE)
    assert s.video.is_file() and s.immagine.is_file()
    assert (pi.d / "spettacolo" / "media" / "manutenzione.png").is_file()
    istruzioni = (pi.d / "spettacolo" / "LEGGIMI.txt").read_bytes()
    assert b"FORMATTARE" in istruzioni and istruzioni.count(b"\r\n") == istruzioni.count(b"\n")


def test_rifarlo_non_tocca_la_scenografia_e_non_ripete_le_righe(pi):
    pi("prepara_scheda.sh")
    mia = (pi.d / "spettacolo" / "spettacolo.yaml").read_text().replace("Prova completa", "La mia")
    (pi.d / "spettacolo" / "spettacolo.yaml").write_text(mia)
    r, _ = pi("prepara_scheda.sh")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (pi.d / "spettacolo" / "spettacolo.yaml").read_text() == mia
    assert (pi.d / "fstab").read_text().count("LABEL=") == 2


def test_sulla_scheda_vecchia_non_fa_niente(pi):
    (pi.d / "etichette" / "TANNHAUSER").unlink()
    r, comandi = pi("prepara_scheda.sh")
    assert r.returncode == 1 and "crea_immagine.sh" in r.stdout and comandi == []


# -- protezione.sh ---------------------------------------------------------------

def test_attiva_la_protezione(pi):
    r, comandi = pi("protezione.sh", "attiva", RADICE="ext4")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (pi.d / "cmdline.txt").read_text() == CMDLINE.strip() + " overlayroot=tmpfs:recurse=0\n"
    fstab = (pi.d / "fstab").read_text()
    assert "/boot/firmware  vfat    defaults,ro          0" in fstab and "defaults,noatime" in fstab
    assert "Mechanism=zram" in (pi.d / "swap" / "90-museo.conf").read_text()
    assert "apt-get install -y overlayroot" in comandi
    prima = (pi.d / "cmdline.txt").read_text()
    r, _ = pi("protezione.sh", "attiva", RADICE="ext4")
    assert "gia' attiva" in r.stdout and (pi.d / "cmdline.txt").read_text() == prima


def test_toglie_la_protezione(pi):
    pi("protezione.sh", "attiva", RADICE="ext4")
    r, comandi = pi("protezione.sh", "togli", RADICE="overlay")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (pi.d / "cmdline.txt").read_text() == CMDLINE
    assert f"mount -o remount,rw {pi.d}" in comandi
    assert any(c.startswith("overlayroot-chroot sed") for c in comandi)


def test_una_riga_di_avvio_strana_non_si_tocca(pi):
    (pi.d / "cmdline.txt").write_text("niente\n")
    r, _ = pi("protezione.sh", "attiva", RADICE="ext4")
    assert r.returncode == 1 and (pi.d / "cmdline.txt").read_text() == "niente\n"


@pytest.mark.parametrize("radice, atteso", [("overlay", "Adesso: PROTETTO"), ("ext4", "Adesso: non protetto")])
def test_stato(pi, radice, atteso):
    r, comandi = pi("protezione.sh", RADICE=radice)
    assert atteso in r.stdout and comandi == []
