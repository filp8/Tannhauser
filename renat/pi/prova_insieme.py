#!/usr/bin/env python3
"""Prova delle sei colonne insieme, con i 4 LED accesi (firmware octopus_colonne 3.x).

Uso:
    python3 prova_insieme.py                  # 6 colonne, 3 cicli a 10 mm/s
    python3 prova_insieme.py --mms 5          # piu' piano, per la prima volta
    python3 prova_insieme.py --cicli 20       # prova di durata
    python3 prova_insieme.py --colonne 1,2,3  # solo alcune colonne
    python3 prova_insieme.py --senza-led      # senza i LED

Le corse vengono dal config.yaml: prima ogni colonna va misurata da sola con
misura_corsa.py. Non supera mai il 90% della corsa.

Ogni ciclo: homing di tutte insieme, poi cinque movimenti in cui le colonne
partono e arrivano insieme. Alla fine controlla, una colonna alla volta, dove
scatta il MIN: se si e' spostato di 30 passi o piu' il motore ha perso passi.
Controlla anche che la Octopus non si sia riavviata (alimentazione che cede)
e che il suo programma stia dietro ai sei motori.

Ctrl+C ferma tutte le colonne. Dopo Ctrl+C o un errore i motori restano
alimentati, cosi' i carrelli non scendono da soli.
"""

import argparse
import termios
import time

import serial

import config
from octopus import OctopusError

ACC = 4000              # passi/s^2
VEL_VERIFICA = 1600     # passi/s, avvicinamento al MIN nel controllo finale
SCARTO_MASSIMO = 30     # un motore perde passi a gruppi di 32 (4 passi interi)
LOOP_MASSIMO_US = 250   # tempo tra due passi a 4000 passi/s
N_LED = 4

# Cavo USB staccato o Octopus spenta (pyserial non traduce termios.error)
COLLEGAMENTO_PERSO = (serial.SerialException, OSError, termios.error)

# (nome, % della corsa delle colonne 1..6, luminosita' dei LED 1..4)
MOVIMENTI = (
    ("tutte su",        (90, 90, 90, 90, 90, 90), (1000, 1000, 1000, 1000)),
    ("alternate",       (20, 80, 20, 80, 20, 80), (1000, 200, 1000, 200)),
    ("alternate, al contrario", (80, 20, 80, 20, 80, 20), (200, 1000, 200, 1000)),
    ("scala",           (15, 30, 45, 60, 75, 90), (250, 500, 750, 1000)),
    ("tutte a zero",    (0, 0, 0, 0, 0, 0),       (1000, 1000, 1000, 1000)),
)


class ProvaFallita(Exception):
    pass


def leggi_colonne(testo):
    try:
        colonne = sorted({int(p) for p in testo.split(",")})
    except ValueError:
        colonne = []
    if not colonne or colonne[0] < 1 or colonne[-1] > config.N_COLONNE:
        raise argparse.ArgumentTypeError("scrivi le colonne cosi': 1,2,3 (da 1 a 6)")
    return colonne


def velocita_mms(testo):
    try:
        v = float(testo)
    except ValueError:
        v = 0
    if not 1 <= v <= 12:
        raise argparse.ArgumentTypeError("velocita' da 1 a 12 mm/s")
    return v


def cicli_positivi(testo):
    if not testo.isdigit() or int(testo) < 1:
        raise argparse.ArgumentTypeError("almeno 1 ciclo")
    return int(testo)


def controlla_riavvio(oct, uptime_prima):
    """La Octopus non deve essersi riavviata dall'ultimo controllo. Restituisce uptime."""
    stato = oct.status()
    if stato["uptime"] < uptime_prima:
        raise ProvaFallita(f"la Octopus si e' riavviata durante la prova (causa: {stato['reset']}). "
                           "Controlla l'alimentatore e i cavi dei 24 V")
    return stato["uptime"]


def muovi(oct, corse, posizioni, percentuali, vel):
    """Porta le colonne alle percentuali della corsa, tutte nello stesso tempo.

    Aggiorna posizioni. Restituisce (durata chiesta, durata misurata) in secondi.
    """
    arrivi = {c: round(corsa * percentuali[c - 1] / 100) for c, corsa in corse.items()}
    da_muovere = [c for c in corse if arrivi[c] != posizioni[c]]
    piu_lunga = max(abs(arrivi[c] - posizioni[c]) for c in da_muovere)
    durata = piu_lunga / vel + vel / ACC + 0.05
    t0 = time.monotonic()
    for c in da_muovere:
        oct.goto(c, arrivi[c], durata=durata, attendi=False)
    fine = oct.attendi_fine(da_muovere, timeout=durata * 1.5 + 10)
    misurata = time.monotonic() - t0
    for c in da_muovere:
        posizioni[c] = fine[c]["pos"]
        if posizioni[c] != arrivi[c]:
            raise ProvaFallita(f"colonna {c}: arrivata a {posizioni[c]} invece di {arrivi[c]}")
    return durata, misurata


def ciclo(oct, corse, vel, con_led, uptime):
    """Un ciclo completo. Restituisce ({colonna: scarto}, loop_max_us, uptime)."""
    colonne = list(corse)
    print("  homing di tutte insieme...")
    oct.home(colonne)
    uptime = controlla_riavvio(oct, uptime)
    posizioni = {c: 0 for c in colonne}
    oct.diagnostica()                    # azzera i valori di prima
    for nome, percentuali, luci in MOVIMENTI:
        if con_led:
            for n, valore in enumerate(luci, start=1):
                oct.fade(n, valore, 2000)
        chiesta, misurata = muovi(oct, corse, posizioni, percentuali, vel)
        print(f"  {nome}: {misurata:.1f} s (previsti {chiesta:.1f})")
        uptime = controlla_riavvio(oct, uptime)
    loop_us = oct.diagnostica()["loop_max_us"]

    scarti = {}
    for c in colonne:
        try:
            scarti[c] = oct.verifica_zero(c) + oct.margine
        except OctopusError as e:
            if "non e' scattato" not in str(e):
                raise
            raise ProvaFallita(f"colonna {c}: a -{oct.margine} passi il MIN non e' scattato. "
                               "Il motore ha perso piu' di 100 passi, oppure il finecorsa "
                               "si e' spostato") from None
    print("  scarto sul MIN: " + "  ".join(f"C{c} {s:+d}" for c, s in scarti.items()))
    uptime = controlla_riavvio(oct, uptime)
    return scarti, loop_us, uptime


def riepilogo(storia, loop_us):
    """Stampa il risultato. Restituisce True se la prova e' superata."""
    print(f"\nCicli completati: {len(storia)}")
    perse = []
    for c in storia[0]:
        valori = [s[c] for s in storia]
        male = max(abs(v) for v in valori) >= SCARTO_MASSIMO
        if male:
            perse.append(c)
        print(f"  colonna {c}: scarto da {min(valori):+d} a {max(valori):+d} passi  "
              + ("PASSI PERSI" if male else "ok"))
    lento = loop_us > LOOP_MASSIMO_US
    print(f"  giro piu' lungo del firmware: {loop_us} us "
          + (f"(ATTENZIONE: oltre {LOOP_MASSIMO_US})" if lento else "ok"))
    if perse:
        print(f"\nPROVA NON SUPERATA: colonne {', '.join(map(str, perse))} con passi persi.")
        print("Riprova quelle colonne da sole con --colonne, oppure piu' piano con --mms 5.")
    elif lento:
        print("\nNessun passo perso, ma il firmware e' al limite: mandami questo risultato.")
    else:
        print("\nPROVA SUPERATA.")
    return not perse


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--colonne", type=leggi_colonne, default=list(range(1, 7)),
                        help="es. 1,2,3 (di base tutte e sei)")
    parser.add_argument("--cicli", type=cicli_positivi, default=3)
    parser.add_argument("--mms", type=velocita_mms, default=10.0,
                        help="velocita' massima in mm/s, da 1 a 12 (di base 10)")
    parser.add_argument("--senza-led", action="store_true")
    parser.add_argument("--log", action="store_true", help="mostra i comandi scambiati")
    args = parser.parse_args()
    con_led = not args.senza_led

    try:
        oct, cfg = config.collega(log=args.log)
    except (config.ErroreConfig, OctopusError, *COLLEGAMENTO_PERSO) as e:
        raise SystemExit(f"ERRORE: {e}")

    with oct:
        print(oct.info())
        corse = {c: cfg["corse"][c] for c in args.colonne}
        for c, corsa in corse.items():
            if not corsa:
                raise SystemExit(f"La corsa della colonna {c} non e' nel config.yaml: misurala con\n"
                                 f"    python3 misura_corsa.py --colonna {c}")
        for c, corsa in corse.items():
            print(f"  colonna {c}: corsa {corsa / config.PASSI_MM:.1f} mm")
        try:
            input(f"\nSi muovono insieme le colonne {', '.join(map(str, corse))}, a {args.mms:g} mm/s. "
                  "L'homing va sempre a 10 mm/s.\n"
                  "I carrelli sono liberi e puoi staccare i 24 V in fretta? "
                  "Invio per partire, Ctrl+C per uscire. ")
        except (KeyboardInterrupt, EOFError):
            print("\nNon parto.")
            return

        superata = False
        in_ordine = False       # True = finito bene: si possono spegnere i motori
        try:
            uptime = oct.status()["uptime"]
            oct.velocita(VEL_VERIFICA, ACC, colonne=args.colonne)
            storia, loop_us = [], 0
            for n in range(1, args.cicli + 1):
                print(f"\nCiclo {n}/{args.cicli}")
                scarti, us, uptime = ciclo(oct, corse, args.mms * config.PASSI_MM, con_led, uptime)
                storia.append(scarti)
                loop_us = max(loop_us, us)
            oct.home(args.colonne)      # il controllo del MIN lascia i carrelli sul finecorsa
            superata = riepilogo(storia, loop_us)
            in_ordine = True
        except KeyboardInterrupt:
            print("\nInterrotto.")
        except (OctopusError, ProvaFallita) as e:
            print(f"\nERRORE: {e}")
        except COLLEGAMENTO_PERSO as e:
            print(f"\nERRORE: collegamento con la Octopus perso ({e}).\n"
                  "Se si e' spenta o riavviata, controlla l'alimentatore. Se i carrelli si "
                  "muovono ancora, stacca i 24 V.")
            raise SystemExit(1)
        finally:
            chiudi(oct, con_led, args.colonne, in_ordine)
        if not superata:
            raise SystemExit(1)


def chiudi(oct, con_led, colonne, in_ordine):
    """Ferma tutto e spegne i LED; i motori si spengono solo se e' finita bene."""
    try:
        oct.stop()              # prima di tutto i motori
        if con_led:
            for n in range(1, N_LED + 1):
                oct.led(n, 0)
        if in_ordine:
            oct.abilita(False, colonne)
        else:
            print("Colonne ferme. I motori restano alimentati e tengono su i carrelli: "
                  "rilancia lo script, oppure spegni i 24 V.")
    except (OctopusError, *COLLEGAMENTO_PERSO) as e:
        print(f"Non sono riuscito a fermare tutto ({e}): stacca i 24 V.")


if __name__ == "__main__":
    main()
