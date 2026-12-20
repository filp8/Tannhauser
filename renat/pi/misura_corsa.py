#!/usr/bin/env python3
"""Misura guidata della corsa di una colonna (firmware octopus_colonne 3.x, solo MIN).

Senza finecorsa MAX la corsa si misura una volta, a vista: lo script porta su
il carrello a piccoli passi e tu ti fermi poco prima della battuta in alto.
La corsa va nel config.yaml, da cui la leggono gli altri script (e poi
l'orchestratore) per mandarla alla Octopus a ogni avvio.
E' anche il primo script da usare con una colonna nuova: prima del primo HOME
controlla il finecorsa MIN e il verso del motore.

Uso:
    python3 misura_corsa.py --colonna 2
    python3 misura_corsa.py --colonna 2 --nominale 94   # lunghezza circa in mm:
                                                        # sale veloce fino a 15 mm prima

Fasi:
  1. finecorsa MIN: lo premi a mano e lo script controlla che risponda sulla
     porta di questa colonna
  2. verso del motore: 2 mm verso il MIN, tu dici se il carrello si e'
     avvicinato al finecorsa (se gira al contrario lo script lo inverte e lo
     scrive nel config.yaml). Se il carrello e' appoggiato al finecorsa, lo
     solleva di 0.5 mm alla volta finche' il finecorsa si libera
  3. HOME
  4. salita: veloce fino a 15 mm prima della lunghezza indicata, poi a mano,
     al massimo 4 mm per volta (Invio ripete l'ultimo passo). Scrivi f quando
     il carrello e' a 2-3 mm dalla battuta, o alla posizione piu' alta che vuoi
     usare
  5. la corsa va nel config.yaml; poi, se vuoi, una prova 0 -> corsa -> 0

Alla fine il carrello torna a 0 e il motore si spegne. Ctrl+C in qualunque
momento ferma il motore e lo lascia alimentato, cosi' il carrello resta dov'e'
(con la vite da 4 mm, a motore spento potrebbe scendere da solo).
"""

import argparse
import time

import config
from octopus import PORTE_MIN, ErroreColonna, OctopusError

PASSI_MM = config.PASSI_MM
PASSO_MAX_MM = 4          # MOVE verso MAX senza corsa nota: il firmware non va oltre 4 mm
VEL_VERSO = 400           # passi/s (1 mm/s) per il controllo del verso
VEL_MANO = 800            # passi/s (2 mm/s) per i passi a mano
VEL_SALITA = 2000         # passi/s (5 mm/s) per la salita veloce e la prova finale
ACC = 4000                # passi/s^2
MARGINE_NOMINALE_MM = 15  # la salita veloce si ferma tanto prima della lunghezza indicata


class Annulla(Exception):
    """Misura interrotta: il messaggio dice perche' e cosa fare."""


def mm(passi):
    return passi / PASSI_MM


def domanda(testo, ammesse):
    """Ripete la domanda finche' la prima lettera della risposta e' tra quelle ammesse."""
    while True:
        r = input(testo).strip().lower()
        if r[:1] and r[:1] in ammesse:
            return r[:1]


def si_no(testo):
    return domanda(testo + " [s/n] ", "sn") == "s"


def prova_finecorsa(oct, c, timeout=60):
    """Fase 1. Restituisce "libero" oppure "appoggiato" (carrello sul finecorsa)."""
    chiave = f"{c}min"
    base = oct.finecorsa()
    if base[chiave]:
        print(f"Il MIN della colonna {c} risulta PREMUTO: o il carrello e' appoggiato "
              "al finecorsa, o il filo e' staccato.")
        if not si_no("Il carrello e' appoggiato al finecorsa MIN?"):
            raise Annulla("controlla il cablaggio con prova_finecorsa.py --monitor")
        return "appoggiato"

    print(f"\nFase 1: premi a mano la leva del finecorsa MIN della colonna {c} "
          f"({PORTE_MIN[c]})...")
    scadenza = time.monotonic() + timeout
    while True:
        stato = oct.finecorsa()
        if stato[chiave]:
            break
        altri = [k for k, v in stato.items() if v and not base[k]]
        if altri:
            altro = int(altri[0][0])
            raise Annulla(f"ha risposto il MIN della colonna {altro} ({PORTE_MIN[altro]}) "
                          f"invece di quello della colonna {c}: il finecorsa e' collegato "
                          "alla porta sbagliata")
        if time.monotonic() > scadenza:
            raise Annulla(f"nessun finecorsa ha risposto in {timeout} s: controlla i fili")
        oct.attendi(0.05)
    print("  premuto. Ora rilascialo...")
    scadenza = time.monotonic() + timeout
    while oct.finecorsa()[chiave]:
        if time.monotonic() > scadenza:
            raise Annulla("il finecorsa resta premuto: leva bloccata o contatto guasto?")
        oct.attendi(0.05)
    print("  ok: risponde sulla porta giusta.")
    if not si_no("Il finecorsa e' montato sulla colonna, dove il carrello lo preme scendendo?"):
        raise Annulla("monta prima il finecorsa: senza, HOME porta il carrello contro la battuta")
    return "libero"


def prova_verso(oct, c, cfg):
    """Fase 2: 2 mm verso il MIN, l'utente conferma il verso; corregge "inverti"."""
    print("\nFase 2: verso del motore. Il carrello deve essere ad almeno 1 cm dalle due "
          "estremita'.")
    while True:
        input("Guarda il carrello e premi Invio: lo muovo di 2 mm verso il finecorsa MIN, piano. ")
        oct.velocita(VEL_VERSO, ACC, colonne=c)
        try:
            oct.move(c, -2 * PASSI_MM)
        except ErroreColonna as e:
            if "FC_MIN raggiunto" in e.evento.get("testo", ""):
                print("  Il finecorsa MIN e' scattato: il verso e' giusto.")
                return
            raise
        r = domanda("Il carrello si e' AVVICINATO al finecorsa MIN? "
                    "[s = si / n = no, si e' allontanato / f = non si e' mosso] ", "snf")
        if r == "s":
            print("  Verso giusto.")
            return
        if r == "f":
            raise Annulla(f"il motore non si muove: 24 V accesi? motore nello slot della colonna "
                          f"{c}? (prova_slot.py)")
        correggi_verso(oct, c, cfg)
        print("  Rifacciamo la prova.")


def correggi_verso(oct, c, cfg):
    """Inverte il verso della colonna e lo scrive nel config.yaml."""
    nuovo = oct.inverti(c)[c]
    inverti = set(cfg["inverti"])
    if nuovo:
        inverti.add(c)
    else:
        inverti.discard(c)
    cfg.update(config.salva_inverti(inverti))
    print(f"  Il motore gira al contrario: l'ho invertito e l'ho scritto nel config.yaml "
          f"(inverti: {sorted(inverti)}).")


def stacca_dal_finecorsa(oct, c, cfg):
    """Fase 2 con il carrello sul finecorsa: lo solleva 0.5 mm alla volta (al massimo 4 mm).

    Se il finecorsa si libera il verso e' giusto: spingendo il carrello verso il
    finecorsa non si libera mai.
    """
    chiave = f"{c}min"
    print("\nFase 2: verso del motore. Sollevo il carrello dal finecorsa, 0.5 mm alla volta, piano.")
    input("Guarda il carrello e premi Invio. ")
    oct.velocita(VEL_VERSO, ACC, colonne=c)
    for n in range(2 * PASSO_MAX_MM):
        oct.move(c, PASSI_MM // 2)
        if not oct.finecorsa()[chiave]:
            print("  Il finecorsa si e' liberato: il verso e' giusto.")
            return
        if n == 0:
            r = domanda("Il finecorsa e' ancora premuto. Il carrello si e' SOLLEVATO? "
                        "[s = si / n = no, e' sceso sul finecorsa / f = non si e' mosso] ", "snf")
            if r == "f":
                raise Annulla(f"il motore non si muove: 24 V accesi? motore nello slot della "
                              f"colonna {c}? (prova_slot.py)")
            if r == "n":
                correggi_verso(oct, c, cfg)
                print("  Ora lo sollevo davvero.")
    raise Annulla(f"dopo {PASSO_MAX_MM} mm il finecorsa e' ancora premuto: filo staccato o "
                  "finecorsa bloccato? (prova_finecorsa.py --monitor)")


def chiedi_nominale(cfg, c):
    altre = [f"colonna {k}: {mm(v):.1f} mm" for k, v in cfg["corse"].items()
             if v is not None and k != c]
    aiuto = f" ({', '.join(altre)})" if altre else ""
    massimo = config.CORSA_MASSIMA // PASSI_MM
    while True:
        r = input(f"\nLunghezza della corsa all'incirca, in mm{aiuto}.\n"
                  "Invio se non la sai: ").strip().replace(",", ".")
        if not r:
            return None
        try:
            v = float(r)
        except ValueError:
            continue
        if 0 < v <= massimo:
            return v
        print(f"  da 0 a {massimo} mm")


def salita(oct, c, nominale_mm):
    """Fase 4. Restituisce la posizione in cui l'utente scrive f."""
    if nominale_mm:
        obiettivo = round((nominale_mm - MARGINE_NOMINALE_MM) * PASSI_MM)
        if obiettivo > PASSO_MAX_MM * PASSI_MM:
            print(f"\nSalgo a {mm(obiettivo):.1f} mm a {VEL_SALITA // PASSI_MM} mm/s. "
                  "Guarda il carrello: Ctrl+C lo ferma.")
            oct.velocita(VEL_SALITA, ACC, colonne=c)
            oct.corsa(c, obiettivo)        # il firmware non va oltre questo punto
            oct.goto(c, obiettivo)
            oct.corsa(c, -1)               # di nuovo: verso MAX al massimo 4 mm per comando
    oct.velocita(VEL_MANO, ACC, colonne=c)

    print(f"\nFase 4: ora a mano. Scrivi di quanti mm muovere (+ su, - giu', al massimo "
          f"{PASSO_MAX_MM} per volta);\nInvio ripete l'ultimo passo. f = fine (carrello a "
          "2-3 mm dalla battuta), q = esci senza salvare.")
    passo = 2.0
    while True:
        pos = oct.status()["pos"][c - 1]
        r = input(f"  pos {mm(pos):6.1f} mm   [Invio = {passo:+g} mm] > ")
        r = r.strip().lower().replace(",", ".")
        if r == "q":
            raise Annulla("uscito senza salvare")
        if r == "f":
            if pos < PASSI_MM:
                print("    la corsa deve essere almeno 1 mm: sali ancora")
                continue
            return pos
        if r:
            try:
                valore = float(r)
            except ValueError:
                print("    un numero di mm, oppure f o q")
                continue
            if valore == 0 or abs(valore) > PASSO_MAX_MM:
                print(f"    da -{PASSO_MAX_MM} a +{PASSO_MAX_MM} mm, diverso da 0")
                continue
            passo = valore
        try:
            oct.move(c, round(passo * PASSI_MM))
        except ErroreColonna as e:
            print(f"    fermato: {e}")
        except OctopusError as e:
            print(f"    rifiutato: {e}")


def torna_a_zero(oct, c):
    """Se la colonna ha fatto HOME e sta sopra lo zero, la riporta a 0 (verso MIN non serve la corsa)."""
    st = oct.status()
    pos = st["pos"][c - 1]
    if st["homed"][c - 1] and pos > 0:
        print(f"Torno a 0 a {VEL_SALITA // PASSI_MM} mm/s...")
        oct.velocita(VEL_SALITA, ACC, colonne=c)
        oct.move(c, -pos)


def main():
    parser = argparse.ArgumentParser(description="Misura guidata della corsa di una colonna")
    parser.add_argument("--colonna", type=int, required=True, choices=range(1, 7))
    parser.add_argument("--nominale", type=float,
                        help="lunghezza approssimativa della corsa in mm")
    parser.add_argument("--log", action="store_true", help="mostra i comandi scambiati")
    args = parser.parse_args()
    c = args.colonna

    try:
        oct, cfg = config.collega(log=args.log)
    except (config.ErroreConfig, OctopusError) as e:
        raise SystemExit(f"ERRORE: {e}")

    with oct:
        print(oct.info())
        vecchia = cfg["corse"][c]
        print(f"Colonna {c}: corsa nel config.yaml " +
              (f"{vecchia} passi ({mm(vecchia):.1f} mm)" if vecchia is not None
               else "non ancora misurata"))
        vel0, acc0 = oct.velocita()[c]
        salvata = False
        tieni = False         # dopo Ctrl+C o un errore il motore resta alimentato
        try:
            oct.corsa(c, -1)          # durante la misura: verso MAX al massimo 4 mm per comando
            if prova_finecorsa(oct, c) == "libero":
                prova_verso(oct, c, cfg)
            else:
                stacca_dal_finecorsa(oct, c, cfg)
            print("\nFase 3: HOME...")
            oct.home(c)
            print("  zero trovato.")

            nominale = args.nominale if args.nominale is not None else chiedi_nominale(cfg, c)
            corsa = salita(oct, c, nominale)

            print(f"\nCorsa della colonna {c}: {corsa} passi = {mm(corsa):.1f} mm")
            if not si_no("La salvo nel config.yaml?"):
                raise Annulla("corsa non salvata")
            cfg.update(config.salva_corsa(c, corsa))
            oct.corsa(c, corsa)
            salvata = True
            print("  salvata.")

            if si_no(f"\nProva: scendo a 0 e risalgo fino alla corsa a {VEL_SALITA // PASSI_MM} "
                     "mm/s?"):
                oct.velocita(VEL_SALITA, ACC, colonne=c)
                oct.goto(c, 0)
                oct.goto(c, corsa)
                input("  Il carrello e' dove ti eri fermato? Invio per tornare a 0. ")
            print(f"\nFatto. Ora la colonna {c} puo' fare GOTO da 0 a {corsa}.")

        except Annulla as e:
            print(f"\nFermo qui: {e}.")
        except KeyboardInterrupt:
            print("\nInterrotto: fermo il motore.")
            tieni = True
            try:
                oct.stop(c)
            except OctopusError:
                pass
        except (ErroreColonna, OctopusError, config.ErroreConfig) as e:
            print(f"\nERRORE: {e}")
            tieni = True
        finally:
            try:
                if not salvata:
                    oct.corsa(c, -1 if vecchia is None else vecchia)
                if tieni:
                    print("Il motore resta alimentato e tiene fermo il carrello: rilancia lo script, "
                          "oppure spegni i 24 V.")
                else:
                    torna_a_zero(oct, c)
                    oct.abilita(False, c)
                oct.velocita(vel0, acc0, colonne=c)
            except (OctopusError, KeyboardInterrupt):
                pass


if __name__ == "__main__":
    main()
