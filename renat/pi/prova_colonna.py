#!/usr/bin/env python3
"""Prova automatica di una colonna: homing e cicli di movimento.

Uso:
    python3 prova_colonna.py                   # colonna 1, 1 ciclo
    python3 prova_colonna.py --colonna 3       # un'altra colonna
    python3 prova_colonna.py --cicli 20        # prova di durata
    python3 prova_colonna.py --log             # mostra anche i comandi scambiati
    python3 prova_colonna.py --cicli 20 --vel 4000 --acc 8000
                                               # a un'altra velocita'

La corsa viene dal config.yaml (si misura con misura_corsa.py); --corsa la
sostituisce per questa prova, ma solo con un valore minore.
Ogni ciclo: va a 25%, 75%, 50% della corsa e torna a 0, poi controlla
dove scatta il finecorsa MIN (deve essere intorno a -800, il margine dello
zero: se si sposta, il motore ha perso passi) e rifa' l'homing.
Ctrl+C ferma il motore e termina. Serve il firmware octopus_colonne 3.x.
"""

import argparse
import time

import config
from octopus import OctopusError


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--colonna", type=int, default=1, choices=range(1, 7))
    parser.add_argument("--cicli", type=int, default=1)
    parser.add_argument("--log", action="store_true")
    parser.add_argument("--vel", type=int, help="passi/s di GOTO")
    parser.add_argument("--acc", type=int, help="passi/s^2 di GOTO")
    parser.add_argument("--corsa", type=int, help="passi, minore di quella del config.yaml")
    args = parser.parse_args()
    c = args.colonna

    try:
        oct, cfg = config.collega(log=args.log)
    except (config.ErroreConfig, OctopusError) as e:
        raise SystemExit(f"ERRORE: {e}")
    with oct:
        print(oct.info())
        utile = cfg["corse"][c]
        if utile is None:
            print(f"La corsa della colonna {c} non e' nel config.yaml: misurala prima con\n"
                  f"    python3 misura_corsa.py --colonna {c}")
            raise SystemExit(1)
        if args.corsa is not None:
            if not 0 < args.corsa <= utile:
                raise SystemExit(f"--corsa deve stare tra 1 e {utile} (config.yaml)")
            utile = args.corsa
        try:
            if args.vel or args.acc:
                vel, acc = oct.velocita(args.vel, args.acc, colonne=c)[c]
                print(f"Velocita' {vel} passi/s, accelerazione {acc} passi/s^2")
            print(f"Colonna {c}: corsa {utile} passi ({utile / config.PASSI_MM:.1f} mm), homing...")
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
