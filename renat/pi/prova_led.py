#!/usr/bin/env python3
"""Prova dei LED eagle eye della scenografia sulla Octopus (firmware octopus_colonne 3.x).

LED 1..4 = uscite FAN0..FAN3, jumper di tensione su 12V.

Uso:
    python3 prova_led.py               # gradini e dissolvenze sul LED 1
    python3 prova_led.py --led 3       # stesso test sul LED 3 (FAN2)
    python3 prova_led.py --calore 60   # 60 minuti al massimo, per il calore

Durante i gradini riprendi il LED con la fotocamera del telefono:
non devono comparire bande o sfarfallii.
Ctrl+C spegne il LED e termina.
"""

import argparse
import time

from octopus import Octopus


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--led", type=int, default=1, choices=range(1, 5),
                        help="1..4 = FAN0..FAN3")
    parser.add_argument("--calore", type=int, default=0,
                        help="minuti al massimo consentito (0 = salta)")
    args = parser.parse_args()
    n = args.led

    with Octopus() as oct:
        print(oct.info())
        try:
            if args.calore:
                print(f"LED {n} al massimo per {args.calore} minuti: "
                      "controlla ogni tanto la temperatura del LED con un dito.")
                oct.fade(n, 1000, 2000)
                fine = time.monotonic() + args.calore * 60
                while time.monotonic() < fine:
                    resto = int((fine - time.monotonic()) / 60)
                    print(f"  ancora {resto} min", end="\r", flush=True)
                    oct.attendi(30)
                print()
            else:
                print("Gradini: 50, 250, 500, 750, 1000 (3 s ciascuno)")
                for v in (50, 250, 500, 750, 1000):
                    print(f"  LED {n} = {v}")
                    oct.led(n, v)
                    oct.attendi(3)
                oct.led(n, 0)
                oct.attendi(1)

                print("Dissolvenza 0 -> 1000 in 4 s, poi 1000 -> 0 in 4 s")
                oct.fade(n, 1000, 4000)
                oct.attendi(4.5)
                oct.fade(n, 0, 4000)
                oct.attendi(4.5)

                print("Respiro lento: 3 volte 0 -> 600 -> 0 (2 s + 2 s)")
                for _ in range(3):
                    oct.fade(n, 600, 2000)
                    oct.attendi(2)
                    oct.fade(n, 0, 2000)
                    oct.attendi(2)

            oct.led(n, 0)
            print("Fatto, LED spento.")

        except KeyboardInterrupt:
            oct.led(n, 0)
            print("\nInterrotto: LED spento.")


if __name__ == "__main__":
    main()
