#!/usr/bin/env python3
"""Il programma del museo: il pulsante avvia lo spettacolo, tutto il resto va da solo.

Uso, sul Pi:
    python3 museo.py                    # spettacolo.yaml accanto a questo file
    python3 museo.py altro.yaml
    python3 museo.py --tastiera         # Invio al posto del pulsante
    python3 museo.py --senza-video      # tempo dato dall'orologio, niente schermo

Stati:
    PREPARAZIONE  homing e posizioni di riposo, all'accensione e dopo un guasto
    ATTESA        immagine di attesa, luce del pulsante accesa: e' l'unico stato
                  in cui il pulsante conta
    SPETTACOLO    video, colonne e luci, poi di nuovo a riposo
    PAUSA         pulsante ignorato; ogni tanto l'homing (homing_ogni)
    ERRORE        colonne ferme, schermata di manutenzione, poi riprova
    FERMO         tre recuperi falliti: aspetta che qualcuno spenga e riaccenda

pausa, homing_ogni e pulsante_gpio si possono scrivere nel config.yaml. La
schermata di manutenzione e' media/manutenzione.png accanto a spettacolo.yaml.
Ctrl+C, o lo spegnimento del servizio, ferma le colonne ed esce.

Per farlo partire all'accensione del Pi: ./installa_servizio.sh
"""

import argparse
import logging
import logging.handlers
import signal
import time
from pathlib import Path

import config
import octopus
import regia
import servizio
import timeline
from octopus import OctopusError
from player import ErrorePlayer, Player, schermo_collegato
from pulsante import ErrorePulsante, Pulsante, Tastiera

GIRO = 0.05                 # s tra due letture del pulsante
CONTROLLO = 5.0             # s tra due controlli della Octopus in attesa
COLLEGAMENTI = 3            # tentativi di aprire la Octopus prima di dichiarare un guasto
RIPROVA = 5                 # s prima di ogni recupero
TENTATIVI = 3               # recuperi di fila, poi serve una persona
ATTESA_AVVIO = 30           # s all'accensione, se il Pi parte prima della Octopus
ASSESTAMENTO = 3            # s: appena acceso, uno schermo ci mette un momento a dire che modi ha
SANO = 600                  # s di attesa senza guasti dopo cui i tentativi ripartono da zero
RESPIRO = 3000              # ms, luce del pulsante in attesa
GIORNI_LOG = 30             # un file al giorno

GUASTI = (regia.ErroreRegia, ErrorePlayer, OctopusError, *regia.COLLEGAMENTO_PERSO)

log = logging.getLogger("museo")


def dormi(secondi):
    """Come time.sleep(), ma dice a systemd che il programma e' vivo."""
    fine = time.monotonic() + secondi
    while (resta := fine - time.monotonic()) > 0:
        servizio.battito()
        time.sleep(min(resta, 1))


def octopus_collegata(porta):
    """True se la porta USB della Octopus esiste."""
    if porta:
        return Path(porta).exists()
    try:
        octopus.trova_porta()
    except OctopusError:
        return False
    return True


def schermata_di_manutenzione(player, immagine):
    player.attesa(immagine if immagine and immagine.is_file() else None)


class Museo:
    def __init__(self, spettacolo, cfg, pulsante, apri_octopus, apri_player, manutenzione=None,
                 schermo_acceso=lambda: True):
        self.spettacolo = spettacolo
        self.cfg = cfg
        self.pulsante = pulsante
        self._apri_octopus = apri_octopus
        self._apri_player = apri_player
        self._manutenzione = manutenzione       # immagine per lo stato ERRORE
        self._schermo_acceso = schermo_acceso
        self.oct = None
        self.player = None
        self.guasti = 0                 # di fila, senza uno spettacolo riuscito in mezzo
        self.spettacoli = 0
        self._da_homing = 0             # spettacoli dall'ultimo homing
        self._uptime = 0
        self._prossimo_controllo = 0.0

    def gira(self):
        """Non torna mai: finisce con Ctrl+C, con SystemExit o con un errore del programma."""
        try:
            while True:
                try:
                    self._prepara()
                    while True:
                        self._attesa()
                        self._rappresenta()
                        self._pausa()
                except GUASTI as e:
                    self._errore(e)
        finally:
            self._spegni()

    def _entra(self, stato):
        servizio.stato(stato)
        log.info(stato)

    # -- funzionamento normale ----------------------------------------------------

    def _prepara(self):
        self._entra("PREPARAZIONE")
        if self.player is None:
            self._accendi_schermo()
        if self.guasti == 0:
            regia.mostra_attesa(self.player, self.spettacolo)
        if self.oct is None:
            for _ in range(ATTESA_AVVIO):
                if octopus_collegata(self.cfg["porta"]):
                    break
                dormi(1)
            else:
                raise OctopusError("Octopus non trovata: e' collegata e accesa?")
            self.oct = self._collega()
            self.oct.quando_aspetta = servizio.battito
        self._homing()
        self._uptime = 0
        regia.mostra_attesa(self.player, self.spettacolo)

    def _accendi_schermo(self):
        """Apre mpv, aspettando lo schermo se e' ancora spento: non e' un guasto."""
        if not self._schermo_acceso():
            log.warning("schermo spento o scollegato: aspetto che si accenda")
            while not self._schermo_acceso():
                if self.oct is not None:
                    self.oct.attendi(0)
                dormi(1)
            log.info("schermo acceso")
            dormi(ASSESTAMENTO)
        self.player = self._apri_player()

    def _chiudi_player(self):
        self.player.close()
        self.player = None

    def _collega(self):
        """Appena riattaccata, la Octopus a volte non risponde al primo colpo: non e' un guasto."""
        for restano in reversed(range(COLLEGAMENTI)):
            try:
                return self._apri_octopus()
            except (OctopusError, *regia.COLLEGAMENTO_PERSO) as e:
                if restano == 0:
                    raise
                log.info("la Octopus non risponde ancora (%s): riprovo", e)
                dormi(2)

    def _homing(self):
        regia.prepara(self.oct)
        regia.a_riposo(self.oct, self.spettacolo)
        self._da_homing = 0

    def _attesa(self):
        self._entra("ATTESA")
        self.oct.pulsante_respiro(RESPIRO)
        self.pulsante.azzera()
        inizio = time.monotonic()
        while not self.pulsante.premuto():
            if self._veglia():
                self.oct.pulsante_respiro(RESPIRO)
                self.pulsante.azzera()
            if self.guasti and time.monotonic() - inizio > SANO:
                self.guasti = 0

    def _veglia(self):
        """Un momento senza fare niente, controllando che ci siano ancora tutti.

        Restituisce True se nel frattempo lo schermo si e' spento ed e' tornato.
        """
        self.oct.attendi(GIRO)
        self.player.tempo()             # ErrorePlayer se mpv si e' chiuso
        if time.monotonic() >= self._prossimo_controllo:
            self._prossimo_controllo = time.monotonic() + CONTROLLO
            stato = self.oct.status()
            if stato["uptime"] < self._uptime or not all(stato["homed"]):
                raise regia.ErroreRegia("la Octopus si e' riavviata "
                                        f"(causa: {stato.get('reset', 'sconosciuta')})")
            self._uptime = stato["uptime"]
            if not self._schermo_acceso():
                self.oct.pulsante(0)
                self._chiudi_player()   # uno nuovo ridara' il segnale allo schermo
                self._accendi_schermo()
                regia.mostra_attesa(self.player, self.spettacolo)
                return True
        return False

    def _rappresenta(self):
        self._entra("SPETTACOLO")
        self.oct.pulsante(0)
        self.spettacoli += 1
        self._da_homing += 1
        inizio = time.monotonic()
        try:
            scaletta = regia.rappresenta(self.oct, self.player, self.spettacolo)
        except ErrorePlayer as e:
            # Colonne e luci sono gia' a riposo: basta un mpv nuovo
            log.error("spettacolo %d interrotto: %s", self.spettacoli, e)
            self._chiudi_player()
            self._accendi_schermo()
            regia.mostra_attesa(self.player, self.spettacolo)
            return
        self.guasti = 0
        log.info("spettacolo %d finito in %.0f s, ritardo massimo dei comandi %.0f ms",
                 self.spettacoli, time.monotonic() - inizio, scaletta.ritardo_massimo * 1000)

    def _pausa(self):
        self._entra("PAUSA")
        fine = time.monotonic() + self.cfg["pausa"]
        if self._da_homing >= self.cfg["homing_ogni"]:
            self._homing()
        while time.monotonic() < fine:
            self._veglia()

    # -- guasti ----------------------------------------------------------------------

    def _errore(self, e):
        """Ferma tutto e torna quando si puo' riprovare."""
        self._lascia_octopus()          # prima di tutto i motori
        self.guasti += 1
        self._entra("ERRORE")
        log.error("guasto %d: %s", self.guasti, e)
        self._mostra_manutenzione()
        if self.guasti > TENTATIVI:
            self._entra("FERMO")
            log.critical("%d recuperi falliti: spegnere, aspettare 10 secondi e riaccendere", TENTATIVI)
            while True:
                dormi(RIPROVA)
                if self.player is None:         # lo schermo era spento, o mpv si era chiuso
                    self._mostra_manutenzione()
        dormi(RIPROVA)
        if not octopus_collegata(self.cfg["porta"]):
            log.error("Octopus scollegata o spenta: aspetto che torni")
            while not octopus_collegata(self.cfg["porta"]):
                dormi(RIPROVA)

    def _lascia_octopus(self):
        """Ferma le colonne e chiude il collegamento. I motori restano alimentati."""
        if self.oct is None:
            return
        try:
            self.oct.stop()
            self.oct.pulsante(0)
        except GUASTI as e:
            log.warning("la Octopus non risponde allo STOP: %s", e)
        self.oct.close()
        self.oct = None

    def _mostra_manutenzione(self):
        if self.player is None and not self._schermo_acceso():
            return
        try:
            if self.player is None:
                self.player = self._apri_player()
            schermata_di_manutenzione(self.player, self._manutenzione)
        except ErrorePlayer as e:
            log.warning("schermata di manutenzione: %s", e)
            if self.player is not None:
                self._chiudi_player()

    def _spegni(self):
        if self.oct is not None:
            try:
                self.oct.stop()
                self.oct.pulsante(0)
                for n in self.spettacolo.riposo_luci:
                    self.oct.led(n, 0)
            except GUASTI as e:
                log.warning("non sono riuscito a spegnere tutto: %s", e)
            self.oct.close()
        if self.player is not None:
            self.player.close()
        self.pulsante.close()


def resta_fermo(errore, apri_player):
    """Per il servizio, quando i file sono sbagliati: scrive sullo schermo cosa correggere.

    Al museo non c'e' rete, e se uscisse systemd lo rilancerebbe con lo stesso errore.
    """
    log.critical("FERMO: %s", errore)
    servizio.stato("FERMO")
    while True:
        if schermo_collegato():
            try:
                with apri_player() as player:
                    player.attesa(None)
                    player.scrivi(f"IL PLASTICO NON PUO' PARTIRE\n\n{errore}\n\nSpegnere, correggere i file "
                                  "sulla microSD e riaccendere.")
                    while schermo_collegato():
                        dormi(RIPROVA)
            except ErrorePlayer as e:
                log.warning("schermata di manutenzione: %s", e)
        dormi(RIPROVA)


def prepara_log(cartella):
    """Messaggi sul terminale (o nel journal) e, con cartella, in un file al giorno."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if cartella is None:
        return
    try:
        Path(cartella).mkdir(parents=True, exist_ok=True)
        su_file = logging.handlers.TimedRotatingFileHandler(
            Path(cartella) / "museo.log", when="midnight", backupCount=GIORNI_LOG, encoding="utf-8")
    except OSError as e:
        log.warning("non riesco a scrivere il log in %s: %s", cartella, e.strerror)
        return
    su_file.setFormatter(logging.getLogger().handlers[0].formatter)
    logging.getLogger().addHandler(su_file)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("spettacolo", nargs="?", default=str(timeline.PERCORSO))
    parser.add_argument("--tastiera", action="store_true", help="Invio al posto del pulsante")
    parser.add_argument("--senza-video", action="store_true",
                        help="niente schermo: il tempo lo da' l'orologio")
    parser.add_argument("--log", metavar="CARTELLA", help="scrive anche un file di log al giorno qui")
    args = parser.parse_args(argv)
    prepara_log(args.log)
    manutenzione = Path(args.spettacolo).resolve().parent / "media" / "manutenzione.png"

    def ferma(*_):
        raise SystemExit(0)

    def apri_player():
        return Player(timeout=regia.TIMEOUT_MPV)

    signal.signal(signal.SIGTERM, ferma)        # systemctl stop
    servizio.pronto()
    try:
        cfg = config.carica()
        s = timeline.carica(args.spettacolo, cfg["corse"])
        if not args.senza_video and not s.video.is_file():
            raise timeline.ErroreSpettacolo(args.spettacolo, [
                (riga, f"non trovo il video {testo.removeprefix('non trovo ')}") for riga, testo in s.avvisi
                if testo.endswith(s.video.name)] or [(None, f"non trovo il video {s.video}")])
        pulsante = Tastiera() if args.tastiera else Pulsante(cfg["pulsante_gpio"])
    except (timeline.ErroreSpettacolo, config.ErroreConfig, ErrorePulsante) as e:
        if servizio.attivo():
            resta_fermo(e, apri_player)
        raise SystemExit(f"ERRORE: {e}")
    log.info("%s: %d eventi, l'ultimo finisce a %g s", s.nome, len(s.eventi), s.fine)
    for riga, testo in s.avvisi:
        log.warning("%s%s", "" if riga is None else f"riga {riga}: ", testo)

    museo = Museo(s, cfg, pulsante, lambda: config.collega()[0],
                  (lambda: regia.Orologio(s.fine + 1)) if args.senza_video else apri_player,
                  manutenzione,
                  (lambda: True) if args.senza_video else schermo_collegato)
    try:
        museo.gira()
    except KeyboardInterrupt:
        log.info("interrotto")


if __name__ == "__main__":
    main()
