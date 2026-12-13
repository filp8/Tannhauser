#!/usr/bin/env python3
"""Prova della luce del pulsante su FAN4 (firmware octopus_colonne 2.x).

Il contatto del pulsante va al Pi (GPIO17 e GND), la sua luce alla Octopus
(FAN4, jumper di tensione su 12V: il LED del pulsante funziona da 12 a 24 V).

Uso:
    python3 prova_pulsante.py                  # acceso, spento, dissolvenze, respiro
    python3 prova_pulsante.py --museo          # come in museo: in attesa la luce respira,
                                               # premendo si spegne per --spettacolo secondi
    python3 prova_pulsante.py --museo --spettacolo 20

Le attese usano oct.attendi() e non time.sleep(): il firmware spegne la luce
del pulsante se il Pi tace per piu' di 5 s (watchdog del collegamento).
Ctrl+C spegne la luce e termina.
"""

import argparse

from octopus import Octopus


def prova_base(oct):
    passi = [
        ("Accesa al massimo", lambda: oct.pulsante(1000), 3),
        ("Spenta", lambda: oct.pulsante(0), 2),
        ("Dissolvenza fino al massimo in 2 s", lambda: oct.pulsante(1000, 2000), 3),
        ("Dissolvenza fino a spenta in 2 s", lambda: oct.pulsante(0, 2000), 3),
        ("Respiro lento, periodo 3 s, per 12 s", lambda: oct.pulsante_respiro(3000), 12),
    ]
    for testo, azione, attesa in passi:
        print(testo)
        azione()
        oct.attendi(attesa)


def prova_museo(oct, durata):
    from gpiozero import Button   # gia' installato su Raspberry Pi OS

    pulsante = Button(17, bounce_time=0.05)
    print("In attesa: la luce respira. Premi il pulsante (Ctrl+C per finire).")
    oct.pulsante_respiro(3000)
    spettacoli = 0
    while True:
        while not pulsante.wait_for_press(timeout=0.5):
            oct.attendi(0)   # tiene vivo il collegamento mentre si aspetta
        spettacoli += 1
        print(f"Premuto: spettacolo {spettacoli}, luce spenta per {durata} s "
              "(le pressioni in questo tempo non contano)")
        oct.pulsante(0)
        oct.attendi(durata)
        print("Di nuovo in attesa: la luce respira")
        oct.pulsante_respiro(3000)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--museo", action="store_true",
                        help="usa anche il pulsante vero, collegato a GPIO17")
    parser.add_argument("--spettacolo", type=int, default=10,
                        help="secondi di luce spenta dopo una pressione")
    args = parser.parse_args()

    with Octopus() as oct:
        print(oct.info())
        try:
            if args.museo:
                prova_museo(oct, args.spettacolo)
            else:
                prova_base(oct)
            oct.pulsante(0)
            print("Fatto, luce spenta.")
        except KeyboardInterrupt:
            oct.pulsante(0)
            print("\nInterrotto: luce spenta.")


if __name__ == "__main__":
    main()
