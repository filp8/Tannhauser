#!/usr/bin/env python3
"""Regia: uno spettacolo intero, con colonne e luci al tempo del video.

Uso, sul Pi:
    python3 regia.py                          # spettacolo.yaml accanto a questo file
    python3 regia.py altro.yaml
    python3 regia.py altro.yaml --colonne 1   # muove solo la colonna 1 (o 1,2,3)
    python3 regia.py altro.yaml --senza-video # tempo dato dall'orologio, niente schermo

Homing, posizioni di riposo, video con gli eventi del file, poi di nuovo a
riposo. Colonne e luci seguono il tempo letto da mpv, non l'orologio del Pi:
se il video rallenta, rallentano anche loro.

Ctrl+C ferma tutte le colonne. Dopo Ctrl+C o un errore i motori restano
alimentati, cosi' i carrelli non si spostano da soli.
"""

import argparse
import termios
import time
from collections import deque

import serial

import config
import timeline
from octopus import ErroreColonna, OctopusError
from player import ErrorePlayer, Player
from timeline import Luce, Movimento

GIRO = 0.02                 # s tra una lettura del tempo e l'altra
VEL_RIPOSO = 4000           # passi/s (10 mm/s) per tornare a riposo
VEL_STACCO = 800            # passi/s per staccare un carrello dal finecorsa
LUCI_RIPOSO = 2.0           # s di dissolvenza verso le luci di riposo
TIMEOUT_MPV = 2.0           # s: meno dei 5 di silenzio dopo cui la Octopus ferma le colonne

# Cavo USB staccato o Octopus spenta (pyserial non traduce termios.error)
COLLEGAMENTO_PERSO = (serial.SerialException, OSError, termios.error)


class ErroreRegia(Exception):
    """Il plastico non e' pronto per lo spettacolo."""


class Scaletta:
    """Manda alla Octopus gli eventi dello spettacolo quando arriva il loro tempo.

    Se un comando parte in ritardo la sua durata si accorcia, cosi' arriva
    comunque all'ora scritta nel file. Una colonna ancora in moto aspetta la
    fine del movimento e poi parte con quello dopo: la Octopus rifiuterebbe il
    comando.
    """

    def __init__(self, oct, spettacolo, colonne=None, annuncia=None):
        """colonne: muove solo queste. annuncia(t, testo): chiamata a ogni comando."""
        self.oct = oct
        self.in_moto = {}               # {colonna: secondo in cui deve arrivare}
        self.arrivi = []                # s di ritardo di ogni arrivo (negativo = in anticipo)
        self.ritardo_massimo = 0.0      # s, tra il tempo dell'evento e il suo comando
        self.attese = []                # [(riga del file, colonna, s)] partite dopo perche' in moto
        self._annuncia = annuncia or (lambda t, testo: None)
        self._posizione = dict(spettacolo.riposo_colonne)
        self._in_coda = {c: deque() for c in self._posizione if colonne is None or c in colonne}
        self._eventi = deque(e for e in spettacolo.eventi
                             if isinstance(e, Luce) or e.colonna in self._in_coda)

    def passo(self, t):
        """Da chiamare di continuo con il tempo del video."""
        for evento in self.oct.eventi():
            if evento["tipo"] in ("ERR", "STOP"):
                raise ErroreColonna(evento)
            c = evento.get("c")
            if c in self.in_moto:
                self.arrivi.append(t - self.in_moto.pop(c))
                self._annuncia(t, f"colonna {c} arrivata ({self.arrivi[-1]:+.2f} s)")
        while self._eventi and self._eventi[0].t <= t:
            e = self._eventi.popleft()
            self.ritardo_massimo = max(self.ritardo_massimo, t - e.t)
            if isinstance(e, Movimento):
                self._in_coda[e.colonna].append(e)
            else:
                self.oct.fade(e.n, e.valore, max(0, round((e.t + e.durata - t) * 1000)))
                self._annuncia(t, f"luce {e.n} -> {e.valore}")
        for c, coda in self._in_coda.items():
            while coda and c not in self.in_moto:
                self._muovi(coda.popleft(), t)

    def _muovi(self, m, t):
        distanza = abs(m.passi - self._posizione[m.colonna])
        if distanza == 0:
            return
        if t - m.t > 5 * GIRO:
            self.attese.append((m.riga, m.colonna, t - m.t))
        minima = timeline.durata_minima(distanza) + timeline.MARGINE
        self.oct.goto(m.colonna, m.passi, durata=max(m.t + m.durata - t, minima), attendi=False)
        self._posizione[m.colonna] = m.passi
        self.in_moto[m.colonna] = m.t + m.durata
        self._annuncia(t, f"colonna {m.colonna} -> {m.percento:g} %")

    def aspetta(self):
        """Aspetta che finiscano i movimenti gia' partiti; gli altri eventi si perdono."""
        if self.in_moto:
            self.oct.attendi_fine(sorted(self.in_moto))
            self.in_moto.clear()


class Orologio:
    """Al posto del Player quando non c'e' il video: il tempo lo da' l'orologio."""

    vivo = True

    def __init__(self, durata):
        self._durata = durata
        self._inizio = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def close(self):
        pass

    def attesa(self, immagine=None):
        self._inizio = None

    def avvia(self, video):
        self._inizio = time.monotonic()
        return self._durata

    def tempo(self):
        if self._inizio is None:
            return None
        t = time.monotonic() - self._inizio
        return t if t < self._durata else None


def _tutte(colonne):
    return list(range(1, config.N_COLONNE + 1)) if colonne is None else list(colonne)


def prepara(oct, colonne=None):
    """Homing, anche se a motori spenti un carrello si e' spostato sul finecorsa."""
    colonne = _tutte(colonne)
    # A motori spenti un carrello si puo' spostare a mano, ma la Octopus lo crede ancora al suo posto
    stato = oct.status()
    incerte = [c for c in colonne if stato["homed"][c - 1] and not stato["en"][c - 1]]
    oct.velocita(VEL_STACCO, timeline.ACC, colonne)
    # Da solo HOME si stacca di 0,5 mm: se il carrello e' piu' avanti va in errore
    for _ in range(4):
        premuti = _min_premuti(oct, colonne)
        if not premuti:
            break
        for c in premuti:
            oct.move(c, 400, attendi=False)
        oct.attendi_fine(premuti)
    premuti = _min_premuti(oct, colonne)
    if premuti:
        raise ErroreRegia(f"colonna {', '.join(map(str, premuti))}: il finecorsa MIN resta premuto anche "
                          "dopo aver allontanato il carrello di 4 mm. Filo staccato o finecorsa bloccato?")
    try:
        oct.home(colonne)
    except ErroreColonna as e:
        if e.colonna not in incerte or "MIN non trovato" not in e.evento["testo"]:
            raise
        oct.stop(colonne)
        oct.home(colonne)               # ora cerca il MIN su tutta la corsa


def _min_premuti(oct, colonne):
    stato = oct.finecorsa()
    return [c for c in colonne if stato[f"{c}min"]]


def a_riposo(oct, spettacolo, colonne=None):
    """Colonne e luci alle posizioni di riposo; le colonne arrivano insieme."""
    for n, valore in spettacolo.riposo_luci.items():
        oct.fade(n, valore, round(LUCI_RIPOSO * 1000))
    adesso = oct.status()["pos"]
    distanze = {c: abs(spettacolo.riposo_colonne[c] - adesso[c - 1]) for c in _tutte(colonne)}
    da_muovere = [c for c, d in distanze.items() if d]
    if da_muovere:
        durata = max(timeline.durata_accettata(distanze[c], VEL_RIPOSO) for c in da_muovere)
        for c in da_muovere:
            oct.goto(c, spettacolo.riposo_colonne[c], durata=durata, attendi=False)
        oct.attendi_fine(da_muovere)


def mostra_attesa(player, spettacolo):
    immagine = spettacolo.immagine
    player.attesa(immagine if immagine and immagine.is_file() else None)


def rappresenta(oct, player, spettacolo, colonne=None, annuncia=None):
    """Uno spettacolo, poi tutto a riposo. Le colonne devono essere gia' a riposo.

    Se il video si interrompe le colonne tornano comunque a riposo, poi solleva
    ErrorePlayer. Restituisce la Scaletta, con i ritardi misurati.
    """
    scaletta = Scaletta(oct, spettacolo, colonne, annuncia)
    errore = None
    try:
        player.avvia(spettacolo.video)
        while (t := player.tempo()) is not None:
            scaletta.passo(t)
            time.sleep(GIRO)
        mostra_attesa(player, spettacolo)
    except ErrorePlayer as e:
        errore = e
    scaletta.aspetta()
    a_riposo(oct, spettacolo, colonne)
    if errore:
        raise errore
    return scaletta


# -- da terminale -----------------------------------------------------------------

def leggi_colonne(testo):
    try:
        colonne = sorted({int(p) for p in testo.split(",")})
    except ValueError:
        colonne = []
    if not colonne or colonne[0] < 1 or colonne[-1] > config.N_COLONNE:
        raise argparse.ArgumentTypeError("scrivi le colonne cosi': 1,2,3 (da 1 a 6)")
    return colonne


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("spettacolo", nargs="?", default=str(timeline.PERCORSO))
    parser.add_argument("--colonne", type=leggi_colonne, default=_tutte(None),
                        help="es. 1,2,3 (di base tutte e sei)")
    parser.add_argument("--senza-video", action="store_true",
                        help="niente schermo: il tempo lo da' l'orologio")
    parser.add_argument("--log", action="store_true", help="mostra i comandi scambiati con la Octopus")
    args = parser.parse_args(argv)

    try:
        s = timeline.carica(args.spettacolo)
    except (timeline.ErroreSpettacolo, config.ErroreConfig) as e:
        raise SystemExit(f"ERRORE: {e}")
    if not args.senza_video and not s.video.is_file():
        raise SystemExit(f"ERRORE: non trovo il video {s.video}\n"
                         "Per provare solo colonne e luci aggiungi --senza-video")
    print(f"{s.nome}: {len(s.eventi)} eventi, l'ultimo finisce a {s.fine:g} s")
    for riga, testo in s.avvisi:
        print(f"  attenzione, {testo}" if riga is None else f"  attenzione, riga {riga}: {testo}")

    try:
        oct, _ = config.collega(log=args.log)
    except (config.ErroreConfig, OctopusError, *COLLEGAMENTO_PERSO) as e:
        raise SystemExit(f"ERRORE: {e}")
    with oct:
        print(oct.info())
        try:
            input(f"\nSi muovono le colonne {', '.join(map(str, args.colonne))}. L'homing va a 10 mm/s.\n"
                  "I carrelli sono liberi e puoi staccare i 24 V in fretta? "
                  "Invio per partire, Ctrl+C per uscire. ")
        except (KeyboardInterrupt, EOFError):
            print("\nNon parto.")
            raise SystemExit(1) from None
        raise SystemExit(0 if _esegui(oct, s, args) else 1)


def _esegui(oct, s, args):
    """Prepara, spettacolo e riposo. Restituisce True se e' andato tutto bene."""
    finito_bene = False
    try:
        with Orologio(s.fine + 1) if args.senza_video else Player(timeout=TIMEOUT_MPV) as player:
            try:
                mostra_attesa(player, s)
                print("Homing...")
                prepara(oct, args.colonne)
                a_riposo(oct, s, args.colonne)
                print("Spettacolo")
                scaletta = rappresenta(oct, player, s, args.colonne,
                                       lambda t, testo: print(f"  {t:6.2f} s  {testo}"))
            except BaseException:
                oct.stop()              # prima di chiudere mpv, che puo' metterci qualche secondo
                raise
        print(f"Spettacolo finito, tutto a riposo. Comandi: ritardo massimo "
              f"{scaletta.ritardo_massimo * 1000:.0f} ms")
        if scaletta.arrivi:
            print(f"Arrivi delle colonne: da {min(scaletta.arrivi):+.2f} a {max(scaletta.arrivi):+.2f} s "
                  "rispetto al file")
        for riga, colonna, secondi in scaletta.attese:
            print(f"  riga {riga}: la colonna {colonna} e' partita {secondi:.2f} s dopo, "
                  "era ancora in moto. Lascia piu' tempo tra i due movimenti")
        finito_bene = True
    except KeyboardInterrupt:
        print("\nInterrotto.")
    except (ErroreRegia, ErrorePlayer, OctopusError) as e:
        print(f"\nERRORE: {e}")
    except COLLEGAMENTO_PERSO as e:
        print(f"\nERRORE: collegamento con la Octopus perso ({e}).\n"
              "Se si e' spenta o riavviata, controlla l'alimentatore.")
    _chiudi(oct, s, args.colonne, finito_bene)
    return finito_bene


def _chiudi(oct, s, colonne, finito_bene):
    """Ferma tutto e spegne le luci. I motori si spengono solo con i carrelli a zero."""
    try:
        if not finito_bene:
            oct.stop()
        for n in s.riposo_luci:
            oct.led(n, 0)
        if finito_bene and not any(s.riposo_colonne[c] for c in colonne):
            oct.abilita(False, colonne)
        else:
            print("I motori restano alimentati e tengono fermi i carrelli: "
                  "rilancia lo script, oppure spegni i 24 V.")
    except (OctopusError, *COLLEGAMENTO_PERSO) as e:
        print(f"Non sono riuscito a fermare tutto ({e}): stacca i 24 V.")


if __name__ == "__main__":
    main()
