#!/usr/bin/env python3
"""Collaudo di uno slot driver con il motore della colonna 1 (firmware octopus_colonne 3.x).

Fase 5 del tutorial dei driver: il motore della colonna 1 resta montato sulla
sua meccanica, si sposta solo il suo connettore nello slot da provare.
Il comando PROVA muove il motore SENZA guardare i finecorsa (quelli dello
slot non sono collegati): per questo il carrello della colonna 1 deve stare
lontano dalle estremita' prima di spostare il connettore.

Uso:
    python3 prova_slot.py --colonna 2          # slot MOTOR1
    python3 prova_slot.py --colonna 3          # slot MOTOR2 (connettore MOTOR2_1)
    python3 prova_slot.py --colonna 4 --giri 2 # due giri avanti e due indietro

Prima, con il motore ancora su MOTOR0 (la corsa della colonna 1 viene dal config.yaml):
    python3 -c "import config; o, _ = config.collega(); o.home(1); o.goto(1, 19000)"
Poi 24 V spenti, connettore nello slot da provare, 24 V accesi, questo script.
"""

import argparse

from octopus import Octopus, OctopusError

SLOT = {1: "MOTOR0", 2: "MOTOR1", 3: "MOTOR2 (connettore MOTOR2_1)", 4: "MOTOR3",
        5: "MOTOR4", 6: "MOTOR5"}
PASSI_GIRO = 1600


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--colonna", type=int, required=True, choices=range(1, 7),
                        help="colonna dello slot da provare (2..6)")
    parser.add_argument("--giri", type=int, default=1, choices=(1, 2))
    parser.add_argument("--vel", type=int, default=800, help="passi/s (max 1600)")
    args = parser.parse_args()
    c = args.colonna
    passi = args.giri * PASSI_GIRO

    with Octopus() as oct:
        print(oct.info())
        print(f"Slot {SLOT[c]} (colonna {c}): {args.giri} giro/i avanti e indietro "
              f"a {args.vel} passi/s, senza finecorsa.")
        input("Il carrello della colonna 1 e' lontano dalle estremita'? Invio per partire, "
              "Ctrl+C per annullare. ")
        vel0, acc0 = oct.velocita()[c]
        try:
            oct.velocita(args.vel, colonne=c)
            oct.abilita(True, c)
            print("  avanti...")
            oct.prova(c, passi)
            oct.attendi(0.5)
            print("  indietro...")
            pos = oct.prova(c, -passi)
            print(f"  fatto, posizione {pos} (deve essere 0)")
        except KeyboardInterrupt:
            print("\nInterrotto.")
            oct.stop(c)
        except OctopusError as e:
            print(f"ERRORE dalla Octopus: {e}")
            oct.stop(c)
        finally:
            oct.abilita(False, c)
            oct.velocita(vel0, acc0, colonne=c)

    print("\nControlla: il motore ha girato fluido, senza vibrare e senza rumori nuovi?")
    print("Dopo qualche minuto il dissipatore del driver deve essere solo tiepido.")


if __name__ == "__main__":
    main()
