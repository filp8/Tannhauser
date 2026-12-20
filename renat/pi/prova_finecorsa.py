#!/usr/bin/env python3
"""Prova dei 6 finecorsa MIN (firmware octopus_colonne 3.x, un finecorsa per colonna).

Uso:
    python3 prova_finecorsa.py                 # prova guidata: premi i finecorsa uno alla volta
    python3 prova_finecorsa.py --colonne 1,2   # solo le colonne gia' cablate
    python3 prova_finecorsa.py --monitor       # mostra ogni cambiamento, finche' premi Ctrl+C

Con il cablaggio NC un finecorsa non collegato, o con un filo staccato,
risulta PREMUTO: e' voluto, cosi' un guasto ferma il motore.
Il monitor serve anche a scoprire i disturbi: lascialo andare qualche minuto
senza toccare niente; se compaiono cambiamenti da soli, c'e' un disturbo sui fili.
"""

import argparse
import time

from octopus import PORTE_MIN, Octopus

PORTE = {f"{c}min": porta for c, porta in PORTE_MIN.items()}


def nome(chiave):
    return f"colonna {chiave[0]} {chiave[1:].upper()} ({PORTE[chiave]})"


def stampa_stato(stato, chiavi):
    for k in chiavi:
        testo = "PREMUTO o non collegato" if stato[k] else "libero"
        print(f"  {nome(k):28s} {testo}")


def attendi(oct, condizione, timeout):
    """Interroga i finecorsa finche' condizione(stato) e' vera; None se scade il tempo."""
    fine = time.monotonic() + timeout
    while time.monotonic() < fine:
        stato = oct.finecorsa()
        if condizione(stato):
            return stato
        time.sleep(0.03)
    return None


def prova_guidata(oct, chiavi, timeout):
    base = oct.finecorsa()
    print("Stato iniziale (nessun finecorsa deve essere premuto):")
    stampa_stato(base, chiavi)
    print()
    esiti = {}
    collegati = [c for c in chiavi if not base[c]]
    premuti = lambda s: [c for c in collegati if s[c]]
    for k in chiavi:
        if base[k]:
            print(f"- {nome(k)}: risulta gia' premuto o non collegato, lo salto.")
            esiti[k] = "non collegato"
            continue
        print(f"> Premi e tieni premuto: {nome(k)}")
        stato = attendi(oct, lambda s: bool(premuti(s)), timeout)
        if stato is None:
            print(f"  Nessuna risposta in {timeout} s: controlla i fili di questo finecorsa.")
            esiti[k] = "nessuna risposta"
            continue
        time.sleep(0.1)                      # lascia scattare anche un eventuale secondo contatto
        cambiati = premuti(oct.finecorsa()) or premuti(stato)
        if cambiati == [k]:
            print("  OK")
            esiti[k] = "ok"
        elif k in cambiati:
            altri = ", ".join(nome(c) for c in cambiati if c != k)
            print(f"  OK, ma insieme e' cambiato anche: {altri}. Fili in comune o in corto?")
            esiti[k] = "anche altri"
        else:
            altri = ", ".join(nome(c) for c in cambiati)
            print(f"  ATTENZIONE: ha risposto {altri} invece di questo: fili scambiati.")
            esiti[k] = "scambiato"
        print("  Rilascia...")
        attendi(oct, lambda s: not premuti(s), timeout)

    print("\nRiepilogo:")
    for k in chiavi:
        print(f"  {nome(k):28s} {esiti[k]}")
    buoni = sum(1 for v in esiti.values() if v == "ok")
    print(f"\n{buoni} su {len(chiavi)} finecorsa a posto.")


def monitor(oct, chiavi):
    stato = oct.finecorsa()
    print("Stato attuale:")
    stampa_stato(stato, chiavi)
    print("\nOgni cambiamento compare qui sotto (Ctrl+C per finire).")
    t0 = time.monotonic()
    while True:
        nuovo = oct.finecorsa()
        for k in chiavi:
            if nuovo[k] != stato[k]:
                testo = "PREMUTO" if nuovo[k] else "libero"
                print(f"  {time.monotonic() - t0:8.2f} s  {nome(k):28s} {testo}")
        stato = nuovo
        time.sleep(0.02)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--colonne", default="1,2,3,4,5,6",
                        help="colonne da provare, separate da virgole")
    parser.add_argument("--monitor", action="store_true")
    parser.add_argument("--timeout", type=int, default=60,
                        help="secondi di attesa per ogni finecorsa")
    args = parser.parse_args()
    colonne = [int(c) for c in args.colonne.split(",")]
    chiavi = [f"{c}min" for c in colonne]

    with Octopus() as oct:
        print(oct.info())
        try:
            if args.monitor:
                monitor(oct, chiavi)
            else:
                prova_guidata(oct, chiavi, args.timeout)
        except KeyboardInterrupt:
            print("\nInterrotto.")


if __name__ == "__main__":
    main()
