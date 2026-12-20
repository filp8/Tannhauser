#!/usr/bin/env python3
"""Prova di velocita' di una colonna (firmware octopus_colonne 3.x).

Uso:
    python3 prova_velocita.py                          # colonna 1, 1600 ... 8000 passi/s
    python3 prova_velocita.py --colonna 2              # un'altra colonna
    python3 prova_velocita.py --velocita 3200,4800     # solo queste velocita'
    python3 prova_velocita.py --vite 4                 # passo vite in mm: mostra anche mm e mm/s

Per ogni velocita' la colonna fa la corsa intera avanti e indietro
(cronometrata; la corsa viene dal config.yaml, vedi misura_corsa.py), poi si
controlla dove scatta il finecorsa MIN: se lo scarto
cresce di decine di passi, a quella velocita' il motore perde passi.
L'accelerazione e' scelta per arrivare a velocita' piena in --rampa secondi.
La prova si ferma alla prima velocita' che perde passi.

Ascolta e guarda il motore: fischi forti, vibrazioni o colpi sono un
segnale d'allarme anche se lo scarto e' buono.
Ctrl+C ferma il motore e termina.
"""

import argparse
import time

import config
from octopus import OctopusError

PASSI_GIRO = 1600     # 1/8 di micropasso
SOGLIA_PERSI = 40     # scarto (passi) oltre il quale consideriamo passi persi;
                      # a 800 passi/s lo scarto stava tra -17 e +2


def descrivi(v, vite, allinea=True):
    a, b, c = (5, 3, 5) if allinea else (0, 0, 0)
    testo = f"{v:>{a}} passi/s = {v * 60 / PASSI_GIRO:>{b}.0f} giri/min"
    if vite:
        testo += f" = {v / PASSI_GIRO * vite:>{c}.1f} mm/s"
    return testo


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--colonna", type=int, default=1, choices=range(1, 7))
    parser.add_argument("--velocita", default="1600,3200,4800,6400,8000",
                        help="passi/s separati da virgole (max 10000)")
    parser.add_argument("--rampa", type=float, default=0.5,
                        help="secondi per arrivare a velocita' piena")
    parser.add_argument("--ripeti", type=int, default=2,
                        help="andate e ritorni per ogni velocita'")
    parser.add_argument("--vite", type=float, default=0,
                        help="passo della vite in mm, se lo conosci")
    parser.add_argument("--log", action="store_true")
    args = parser.parse_args()
    velocita = [int(v) for v in args.velocita.split(",")]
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
        vel0, acc0 = oct.velocita()[c]

        superate = []
        try:
            print(f"Colonna {c}: homing...")
            oct.home(c)
            giri = utile / PASSI_GIRO
            testo = f"  corsa utile {utile} passi = {giri:.1f} giri di vite"
            if args.vite:
                testo += f" = {giri * args.vite:.0f} mm"
            print(testo + "\n")

            for v in velocita:
                oct.velocita(v, max(10, round(v / args.rampa)), colonne=c)
                print(descrivi(v, args.vite), end="", flush=True)
                try:
                    tempi = []
                    for _ in range(args.ripeti):
                        t0 = time.monotonic()
                        oct.goto(c, utile)
                        tempi.append(time.monotonic() - t0)
                        oct.goto(c, 0)
                    scarto = oct.verifica_zero(c) + oct.margine
                except OctopusError as e:
                    print(f"\n  -> ERRORE: {e}")
                    print("     Probabili passi persi: questa velocita' e' troppo alta.")
                    oct.home(c)
                    break
                oct.home(c)
                t = sum(tempi) / len(tempi)
                print(f"   corsa intera {t:5.1f} s   scarto MIN {scarto:+d}")
                if abs(scarto) > SOGLIA_PERSI:
                    print("  -> Scarto troppo grande: passi persi. Mi fermo qui.")
                    break
                superate.append((v, t))

            print()
            if superate:
                v, t = superate[-1]
                print(f"Massima senza passi persi: {descrivi(v, args.vite, False)}, "
                      f"corsa intera in {t:.1f} s")
                print(f"Per il museo tieni un margine: circa {int(v * 0.65)} passi/s.")
            else:
                print("Nessuna velocita' superata.")

        except KeyboardInterrupt:
            print("\nInterrotto: fermo il motore.")
            oct.stop(c)
        finally:
            try:
                oct.velocita(vel0, acc0, colonne=c)
                oct.abilita(False, c)
            except OctopusError:
                pass


if __name__ == "__main__":
    main()
