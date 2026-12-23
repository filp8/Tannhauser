#!/usr/bin/env python3
"""Prova del video sullo schermo del Pi (player.py). Non serve la Octopus.

Uso:
    python3 prova_player.py VIDEO                          # tutto il video
    python3 prova_player.py VIDEO --immagine attesa.png    # con l'immagine prima e dopo
    python3 prova_player.py VIDEO --secondi 60             # solo il primo minuto

Misura quanto ci mette il video a partire e quanto e' preciso il tempo letto
da mpv: colonne e luci seguiranno quel tempo. Guarda anche lo schermo: tra
immagine e video non deve comparire il terminale. Ctrl+C ferma tutto.
"""

import argparse
import time

from player import ErrorePlayer, Player

PARTENZA_MASSIMA = 1.0      # s, dalla specifica (RNF-02)
SALTO_MASSIMO = 0.1         # s, dalla specifica (RNF-01)
GIRO = 0.02                 # s tra due letture, come fara' la regia


def prova(player, video, immagine=None, secondi=None, pausa=3.0):
    """Restituisce True se la prova e' superata."""
    print("Attesa: " + (f"immagine {immagine}" if immagine else "schermo nero"))
    player.attesa(immagine)
    time.sleep(pausa)

    t0 = time.monotonic()
    durata = player.avvia(video)
    partenza = time.monotonic() - t0
    print(f"Video partito in {partenza:.2f} s, durata {durata or 0:.1f} s, "
          f"decodifica {player.proprieta('hwdec-current') or 'software'}")
    print(f"Schermo: {player.proprieta('osd-width')}x{player.proprieta('osd-height')}, "
          f"{player.proprieta('display-fps') or 0:.0f} Hz")

    ultimo = primo = player.tempo() or 0.0
    orologio = time.monotonic()
    salto = lettura = scarto = 0.0
    persi = 0
    finito = False
    prossima_riga = 0.0
    while secondi is None or ultimo < secondi:
        prima = time.monotonic()
        t = player.tempo()
        ora = time.monotonic()
        if t is None:
            finito = True
            break
        lettura = max(lettura, ora - prima)
        salto = max(salto, t - ultimo)
        scarto = (t - primo) - (ora - orologio)
        ultimo = t
        if t >= prossima_riga:
            persi = (player.proprieta("frame-drop-count") or 0) + (
                player.proprieta("decoder-frame-drop-count") or 0)
            print(f"  {t:6.1f} s   fotogrammi persi {persi}", end="\r", flush=True)
            prossima_riga = t + 1
        time.sleep(GIRO)
    print()
    player.attesa(immagine)
    time.sleep(pausa)

    problemi = []
    if partenza > PARTENZA_MASSIMA:
        problemi.append(f"il video parte in {partenza:.2f} s, il massimo e' {PARTENZA_MASSIMA:g}")
    if salto > SALTO_MASSIMO:
        problemi.append(f"il tempo del video fa salti di {salto * 1000:.0f} ms, "
                        f"il massimo e' {SALTO_MASSIMO * 1000:.0f}")
    if finito and durata and ultimo < durata - 0.5:
        problemi.append(f"il video e' finito a {ultimo:.1f} s invece di {durata:.1f}")
    print(f"Il tempo avanza a passi di al massimo {salto * 1000:.0f} ms")
    print(f"Lettura piu' lenta: {lettura * 1000:.1f} ms")
    print(f"Differenza con l'orologio del Pi alla fine: {scarto * 1000:+.0f} ms")
    print(f"Fotogrammi persi: {persi}")
    for testo in problemi:
        print(f"PROBLEMA: {testo}")
    print("PROVA NON SUPERATA" if problemi else "PROVA SUPERATA")
    return not problemi


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("video")
    parser.add_argument("--immagine", help="immagine di attesa (senza: schermo nero)")
    parser.add_argument("--secondi", type=float, help="si ferma a questo punto del video")
    args = parser.parse_args()
    try:
        with Player() as player:
            superata = prova(player, args.video, args.immagine, args.secondi)
    except ErrorePlayer as e:
        raise SystemExit(f"\nERRORE: {e}")
    except KeyboardInterrupt:
        raise SystemExit("\nInterrotto.")
    raise SystemExit(0 if superata else 1)


if __name__ == "__main__":
    main()
