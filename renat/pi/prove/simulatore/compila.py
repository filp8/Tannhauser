#!/usr/bin/env python3
"""Compila il simulatore della Octopus: il firmware vero (octopus_colonne.ino)
con sei carrelli finti, da usare al posto della scheda.

    python3 compila.py /tmp/octosim
    /tmp/octosim --link /tmp/octopus --scala 1      # poi porta="/tmp/octopus"

Servono g++ e la libreria AccelStepper dell'Arduino IDE (~/Arduino/libraries).
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

QUI = Path(__file__).resolve().parent
FIRMWARE = QUI.parents[2] / "firmware" / "octopus_colonne" / "octopus_colonne.ino"
ACCELSTEPPER = Path.home() / "Arduino" / "libraries" / "AccelStepper" / "src"

# Al posto della parte di sketch che tocca i registri (DFU e clock)
SENZA_REGISTRI = """\
const uint32_t DFU_MAGIC = 0xB007DF00UL;
static volatile uint32_t sim_flag_dfu;
static volatile uint32_t *flagDFU() { return &sim_flag_dfu; }"""


def manca():
    """Quello che manca per compilare, None se c'e' tutto."""
    if not shutil.which("g++"):
        return "g++"
    if not (ACCELSTEPPER / "AccelStepper.cpp").is_file():
        return f"la libreria AccelStepper in {ACCELSTEPPER}"
    return None


def _sketch():
    righe = FIRMWARE.read_text(encoding="utf-8").splitlines()
    inizio = next(i for i, r in enumerate(righe) if "Bootloader DFU senza jumper" in r) - 1
    fine = next(i for i, r in enumerate(righe) if "Uscita seriale non bloccante" in r) - 1
    return "\n".join(['#include "Arduino.h"', f'#line 1 "{FIRMWARE}"', *righe[:inizio],
                      SENZA_REGISTRI, f"#line {fine + 1}", *righe[fine:], ""])


def compila(destinazione):
    with tempfile.TemporaryDirectory() as cartella:
        sketch = Path(cartella) / "sketch.cpp"
        sketch.write_text(_sketch(), encoding="utf-8")
        subprocess.run(["g++", "-std=gnu++17", "-O2", "-w", "-DARDUINO=10607", f"-I{QUI}",
                        f"-I{ACCELSTEPPER}", "-o", str(destinazione), str(QUI / "sim.cpp"),
                        str(sketch), str(ACCELSTEPPER / "AccelStepper.cpp"), "-lutil"], check=True)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    if manca():
        raise SystemExit(f"Per compilare il simulatore manca {manca()}")
    compila(sys.argv[1])
