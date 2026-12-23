#!/usr/bin/env python3
"""Fa andare avanti e indietro una colonna in un tratto della corsa, per cercare un punto che
fa attrito: scrive in che verso si muove e alla fine controlla se ha perso passi.

Uso, sul Pi (con il servizio del museo fermo):
    python3 prova_zona.py --colonna 6 --da 130 --a 190
    python3 prova_zona.py --colonna 6 --da 130 --a 190 --cicli 10 --mms 5

Le posizioni sono in mm dallo zero. Avanti = dal finecorsa MIN verso il fondo.
Ctrl+C ferma la colonna; il motore resta alimentato.
"""

import argparse
import math

import config
import regia
import timeline
from octopus import OctopusError

SCARTO_MASSIMO = 30         # passi, come prova_insieme.py
LUNGHEZZA_MINIMA = 5        # mm
PAUSA = 0.7                 # s tra un verso e l'altro, per distinguere i rumori


class ZonaSbagliata(Exception):
    pass


def controlla_zona(colonna, da, a, corse):
    corsa = corse.get(colonna)
    if not corsa:
        raise ZonaSbagliata(f"la corsa della colonna {colonna} non e' nel config.yaml")
    massimo = corsa / config.PASSI_MM
    if da < 0 or a > massimo:
        raise ZonaSbagliata(f"la colonna {colonna} va da 0 a {massimo:g} mm")
    if a <= da:
        raise ZonaSbagliata("--da deve venire prima di --a")
    if a - da < LUNGHEZZA_MINIMA:
        raise ZonaSbagliata(f"il tratto deve essere di almeno {LUNGHEZZA_MINIMA} mm")


def _durata(passi, mms):
    """Quanto dura il movimento perche' la velocita' di punta sia mms."""
    d, v = abs(passi), mms * config.PASSI_MM
    if timeline.ACC * d >= v * v:
        return d / v + v / timeline.ACC + timeline.MARGINE
    return 2 * math.sqrt(d / timeline.ACC) + timeline.MARGINE


def prova(oct, colonna, da, a, cicli=8, mms=10.0):
    """Restituisce True se non si sono persi passi."""
    inizio, fine = round(da * config.PASSI_MM), round(a * config.PASSI_MM)
    print("Homing...")
    regia.prepara(oct, [colonna])
    if inizio:
        print(f"Vado a {da:g} mm")
        oct.goto(colonna, inizio, durata=_durata(inizio, mms))
    for n in range(1, cicli + 1):
        for verso, arrivo in (("avanti  ", fine), ("indietro", inizio)):
            print(f"  {n}/{cicli}  {verso}  fino a {arrivo / config.PASSI_MM:g} mm", flush=True)
            oct.goto(colonna, arrivo, durata=_durata(fine - inizio, mms))
            oct.attendi(PAUSA)
    print("Torno a zero e controllo il finecorsa")
    if inizio:
        oct.goto(colonna, 0, durata=_durata(inizio, mms))
    scarto = oct.verifica_zero(colonna) + oct.margine
    oct.home(colonna)
    persi = abs(scarto) >= SCARTO_MASSIMO
    print(f"\nColonna {colonna}: scarto {scarto:+d} passi, "
          + (f"PASSI PERSI (il limite e' {SCARTO_MASSIMO})" if persi else "nessun passo perso"))
    return not persi


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--colonna", type=int, required=True, choices=range(1, config.N_COLONNE + 1))
    parser.add_argument("--da", type=float, required=True, help="mm")
    parser.add_argument("--a", type=float, required=True, help="mm")
    parser.add_argument("--cicli", type=int, default=8)
    parser.add_argument("--mms", type=float, default=10.0, help="velocita' in mm/s, da 1 a 12")
    args = parser.parse_args()
    if not 1 <= args.mms <= 12 or args.cicli < 1:
        parser.error("--mms va da 1 a 12 e serve almeno 1 ciclo")
    try:
        controlla_zona(args.colonna, args.da, args.a, config.carica()["corse"])
        oct, _ = config.collega()
    except (ZonaSbagliata, config.ErroreConfig, OctopusError, *regia.COLLEGAMENTO_PERSO) as e:
        raise SystemExit(f"ERRORE: {e}")
    with oct:
        print(oct.info())
        buona = False
        try:
            input(f"\nSi muove la colonna {args.colonna}, {args.cicli} volte tra {args.da:g} e {args.a:g} mm "
                  f"a {args.mms:g} mm/s.\nIl carrello e' libero e puoi staccare i 24 V in fretta? "
                  "Invio per partire, Ctrl+C per uscire. ")
            buona = prova(oct, args.colonna, args.da, args.a, args.cicli, args.mms)
        except (KeyboardInterrupt, EOFError):
            print("\nInterrotto.")
            oct.stop()
        except (OctopusError, regia.ErroreRegia) as e:
            print(f"\nERRORE: {e}")
            oct.stop()
        print("Il motore resta alimentato.")
    raise SystemExit(0 if buona else 1)


if __name__ == "__main__":
    main()
