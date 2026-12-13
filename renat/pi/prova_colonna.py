#!/usr/bin/env python3
"""Prova automatica di una colonna: homing, misura e cicli di movimento.

Uso:
    python3 prova_colonna.py                   # colonna 1, 1 ciclo
    python3 prova_colonna.py --colonna 3       # un'altra colonna
    python3 prova_colonna.py --cicli 20        # prova di durata
    python3 prova_colonna.py --log             # mostra anche i comandi scambiati
    python3 prova_colonna.py --cicli 20 --vel 4000 --acc 8000
                                               # a un'altra velocita'

Ogni ciclo: va a 25%, 75%, 50% della corsa e torna a 0, poi controlla
dove scatta il finecorsa MIN (deve essere intorno a -800, il margine dello
zero dalla 2.1: se si sposta,
il motore ha perso passi) e rifa' l'homing.
Ctrl+C ferma il motore e termina. Serve il firmware octopus_colonne 2.x.
"""

import argparse
import time

from octopus import Octopus, OctopusError


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--colonna", type=int, default=1, choices=range(1, 7))
    parser.add_argument("--cicli", type=int, default=1)
    parser.add_argument("--log", action="store_true")
    parser.add_argument("--vel", type=int, help="passi/s di GOTO")
    parser.add_argument("--acc", type=int, help="passi/s^2 di GOTO")
    args = parser.parse_args()
    c = args.colonna

    with Octopus(log=args.log) as oct:
        print(oct.info())
        try:
            if args.vel or args.acc:
                vel, acc = oct.velocita(args.vel, args.acc, colonne=c)[c]
                print(f"Velocita' {vel} passi/s, accelerazione {acc} passi/s^2")
            print(f"Colonna {c}: homing...")
            oct.home(c)
            print("Misura della corsa...")
            max_trigger, utile = oct.misura(c)
            print(f"  corsa utile = {utile} passi (MAX scatta a {max_trigger})")
            oct.home(c)

            derive = []
            for n in range(1, args.cicli + 1):
                t0 = time.monotonic()
                for frazione in (0.25, 0.75, 0.5, 0.0):
                    oct.goto(c, round(utile * frazione))
                scatto = oct.verifica_zero(c)
                derive.append(scatto + oct.margine)
                oct.home(c)
                print(f"Ciclo {n}/{args.cicli}: {time.monotonic() - t0:.0f} s, "
                      f"MIN scattato a {scatto} (scarto {scatto + oct.margine:+d} passi)")

            print(f"\nCicli completati: {len(derive)}. "
                  f"Scarto MIN: min {min(derive):+d}, max {max(derive):+d} passi")
            oct.abilita(False, c)

        except KeyboardInterrupt:
            print("\nInterrotto: fermo il motore.")
            oct.stop(c)
            oct.abilita(False, c)
        except OctopusError as e:
            print(f"\nERRORE dalla Octopus: {e}")
            try:
                oct.stop(c)
                oct.abilita(False, c)
            except OctopusError:
                pass
            raise SystemExit(1)


if __name__ == "__main__":
    main()
