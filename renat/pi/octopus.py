"""Comunicazione con la BTT Octopus (firmware octopus_colonne 3.x) via USB seriale.

Il firmware 3.x ha un solo finecorsa per colonna (MIN): il lato MAX e' protetto
dalla corsa di ogni colonna, che sta nel config.yaml e va mandata alla Octopus
con imposta_corse(). config.collega() apre la Octopus e lo fa da solo.

Esempio:
    import config

    oct, cfg = config.collega()             # apre la Octopus e manda le corse
    with oct:
        print(oct.info())
        oct.home()                          # tutte le colonne insieme
        corsa = cfg["corse"][1]
        oct.goto(1, corsa // 2, durata=8)   # colonna 1 a meta' corsa in 8 secondi
        print(oct.status()["pos"])          # posizioni delle 6 colonne

Colonne: numeri da 1 a 6. Dove un metodo accetta "colonne" si puo' passare
un numero, una lista (es. [1, 3]) oppure None per tutte.

Protocollo del firmware: righe di testo terminate da '\\n'.
  - a ogni comando corrisponde una riga di risposta: "OK ...", "ACK ..."
    (movimento partito), "ERR ..." (comando rifiutato) o il dato chiesto
  - quando un movimento finisce arriva un evento "EV ...":
    EV FINE / EV HOME (riuscito), EV STOP / EV ERR (interrotto)
Gli eventi sono raccolti da questa classe e restituiti da attendi_fine()
ed eventi().

Watchdog del collegamento: il firmware ferma le colonne e spegne la luce del
pulsante se non riceve niente per 5 s. Mentre aspetta (attendi_fine(),
attendi()) questa classe manda da sola un PING ogni secondo. Nei propri
script, invece di time.sleep() usare oct.attendi(secondi).
"""

import errno
import glob
import time

import serial

PREFISSO_PORTA = "/dev/serial/by-id/usb-STMicroelectronics*"
FIRMWARE = "octopus_colonne 3."

# Chiavi di STATUS con un valore per colonna
CHIAVI_COLONNA = ("stato", "pos", "homed", "corsa", "fcmin", "en", "dirinv", "vel", "acc")

# Porta della Octopus dove va il finecorsa MIN di ogni colonna (l'unico, dalla 3.0)
PORTE_MIN = {1: "STOP_0", 2: "STOP_1", 3: "STOP_2", 4: "STOP_3", 5: "STOP_4", 6: "STOP_5"}


class OctopusError(Exception):
    """Errore riportato dal firmware (riga "ERR ...") o di comunicazione."""


class ErroreColonna(OctopusError):
    """Un movimento si e' interrotto (evento EV ERR o EV STOP).

    Attributi: colonna (1..6) ed evento (dizionario, vedi Octopus.eventi()).
    """

    def __init__(self, evento):
        self.colonna = evento["c"]
        self.evento = evento
        testo = evento.get("testo") or evento["tipo"]
        super().__init__(f"colonna {self.colonna}: {testo} (pos={evento.get('pos')})")


def trova_porta():
    porte = sorted(glob.glob(PREFISSO_PORTA))
    if not porte:
        raise OctopusError(
            "Octopus non trovata in /dev/serial/by-id/: e' collegata e accesa?")
    return porte[0]


def leggi_evento(riga):
    """'EV ERR c=3 pos=12 FC_MIN raggiunto' -> {'tipo': 'ERR', 'c': 3, 'pos': 12,
    'testo': 'FC_MIN raggiunto'}"""
    parti = riga.split()
    evento = {"tipo": parti[1], "riga": riga}
    resto = []
    for i, p in enumerate(parti[2:], start=2):
        chiave, uguale, valore = p.partition("=")
        if not uguale:
            resto = parti[i:]
            break
        try:
            evento[chiave] = int(valore)
        except ValueError:
            evento[chiave] = valore
    evento["testo"] = " ".join(resto)
    return evento


class Octopus:
    def __init__(self, porta=None, timeout_risposta=2.0, log=False,
                 controlla_versione=True, battito=1.0):
        """battito: secondi tra un PING e l'altro mentre si aspetta (None = mai)."""
        self.porta = porta or trova_porta()
        self.timeout_risposta = timeout_risposta
        self.log = log
        self.battito = battito
        self.n_colonne = 6
        self.margine = 800          # passi tra il punto di scatto del MIN e lo zero
        self._corse = {}            # corse mandate con imposta_corse(), rimandate da home()
        self._eventi = []            # eventi arrivati e non ancora consegnati
        self._pong_attesi = 0        # PING mandati dal battito
        self._ultimo_invio = 0.0
        self.quando_aspetta = None   # funzione chiamata di continuo durante le attese
        try:
            self._ser = serial.Serial(self.porta, 115200, timeout=0.05, exclusive=True)
        except serial.SerialException as e:
            if e.errno not in (errno.EAGAIN, errno.EWOULDBLOCK):
                raise
            raise OctopusError(
                "la Octopus e' gia' usata da un altro programma. Se e' il servizio del museo, "
                "fermalo con: sudo systemctl stop tannhauser") from None
        time.sleep(0.3)
        self._ser.reset_input_buffer()
        self._sincronizza()
        if controlla_versione:
            versione = self.info()
            if not versione.startswith(FIRMWARE):
                self.close()
                raise OctopusError(
                    f"Serve il firmware octopus_colonne 3.x, sulla scheda c'e': {versione!r}. "
                    "Per le versioni precedenti usa la loro octopus.py (git: 2.1 per la "
                    "octopus_colonne con MIN e MAX).")
            for parte in versione.split():
                if parte.startswith("colonne="):
                    self.n_colonne = int(parte[8:])
                if parte.startswith("margine="):
                    self.margine = int(parte[8:])

    # -- gestione connessione ------------------------------------------------
    def close(self):
        if self._ser and self._ser.is_open:
            self._ser.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- livello basso --------------------------------------------------------
    def _invia(self, testo):
        if self.log:
            print(">>", testo)
        self._ser.write((testo + "\n").encode())
        self._ser.flush()
        self._ultimo_invio = time.monotonic()

    def _sincronizza(self, timeout=2.0):
        """Butta via le righe vecchie rimaste nel canale: PING e attesa del PONG."""
        self._invia("PING")
        scadenza = time.monotonic() + timeout
        while time.monotonic() < scadenza:
            riga = self._ser.readline().decode(errors="replace").strip()
            if riga == "PONG":
                return
        raise OctopusError(f"nessuna risposta entro {timeout:.0f} s")

    def _battito(self):
        if self.quando_aspetta:
            self.quando_aspetta()
        if self.battito and time.monotonic() - self._ultimo_invio > self.battito:
            self._invia("PING")
            self._pong_attesi += 1

    def _leggi_riga(self, scadenza):
        """Prossima riga che non sia un evento o il PONG di un battito (None a scadenza).

        Gli eventi vanno in self._eventi. Intanto manda i PING del battito.
        """
        while True:
            self._battito()
            if self._ser.in_waiting == 0:
                resta = scadenza - time.monotonic()
                if resta <= 0:
                    return None
                if resta < self._ser.timeout:    # non bloccare oltre la scadenza
                    time.sleep(min(resta, 0.005))
                    continue
            riga = self._ser.readline().decode(errors="replace").strip()
            if riga:
                if self.log:
                    print("<<", riga)
                if riga.startswith("EV "):
                    self._eventi.append(leggi_evento(riga))
                elif riga == "PONG" and self._pong_attesi > 0:
                    self._pong_attesi -= 1
                elif not riga.startswith("#SIM"):
                    return riga
            if time.monotonic() >= scadenza:
                return None

    def comando(self, testo, accetta, timeout=None):
        """Manda una riga e restituisce la risposta per cui accetta(riga) e' vera.

        Una risposta "ERR ..." solleva OctopusError.
        """
        timeout = timeout or self.timeout_risposta
        self._invia(testo)
        scadenza = time.monotonic() + timeout
        while True:
            riga = self._leggi_riga(scadenza)
            if riga is None:
                raise OctopusError(f"nessuna risposta a {testo!r} entro {timeout:.0f} s")
            if riga.startswith("ERR "):
                raise OctopusError(riga[4:])
            if accetta(riga):
                return riga
            if self.log:
                print("   (riga ignorata)", riga)

    def _colonne(self, colonne):
        """None -> [1..6], 3 -> [3], [1, 3] -> [1, 3]"""
        if colonne is None:
            return list(range(1, self.n_colonne + 1))
        if isinstance(colonne, int):
            return [colonne]
        return sorted(set(colonne))

    def _spec(self, colonne):
        """None -> '*', 3 -> '3', [1, 3] -> '1,3' (come le vuole il firmware)"""
        if colonne is None:
            return "*"
        return ",".join(str(c) for c in self._colonne(colonne))

    def _per_colonna(self, riga):
        """'OK VEL 800,800,...' -> {1: 800, 2: 800, ...}"""
        valori = riga.split()[2].split(",")
        return {i + 1: int(v) for i, v in enumerate(valori)}

    # -- attese ed eventi -----------------------------------------------------
    def attendi(self, secondi=0.0):
        """Come time.sleep(), ma tiene vivo il collegamento e raccoglie gli eventi.

        Con 0 legge solo quello che e' gia' arrivato.
        """
        scadenza = time.monotonic() + secondi
        while True:
            riga = self._leggi_riga(scadenza)
            if riga is not None and self.log:
                print("   (riga ignorata)", riga)
            if riga is None and time.monotonic() >= scadenza and not self._ser.in_waiting:
                return

    def eventi(self):
        """Eventi arrivati e non ancora consegnati da attendi_fine(); li toglie dalla lista.

        Ogni evento e' un dizionario: {'tipo': 'FINE'|'HOME'|'STOP'|'ERR',
        'c': colonna, 'pos': ..., 'testo': ..., 'riga': riga originale}.
        """
        self.attendi(0)
        arrivati, self._eventi = self._eventi, []
        return arrivati

    def attendi_fine(self, colonne=None, timeout=120.0):
        """Aspetta che le colonne finiscano il movimento in corso.

        Restituisce {colonna: evento}. Se una colonna si interrompe (EV ERR o
        EV STOP) solleva ErroreColonna subito, senza aspettare le altre.
        Allo scadere del timeout ferma quelle colonne e solleva OctopusError.
        """
        attese = set(self._colonne(colonne))
        finite = {}
        scadenza = time.monotonic() + timeout
        while True:
            for evento in list(self._eventi):
                c = evento.get("c")
                if c not in attese or c in finite:
                    continue
                self._eventi.remove(evento)
                if evento["tipo"] in ("ERR", "STOP"):
                    raise ErroreColonna(evento)
                finite[c] = evento
            if len(finite) == len(attese):
                return finite
            if time.monotonic() >= scadenza:
                mancanti = sorted(attese - set(finite))
                self.stop(mancanti)
                raise OctopusError(f"colonne {mancanti}: movimento non finito entro "
                                   f"{timeout:.0f} s, fermate")
            riga = self._leggi_riga(min(scadenza, time.monotonic() + 0.1))
            if riga is not None and self.log:
                print("   (riga ignorata)", riga)

    def _movimento(self, testo, colonne, attendi, timeout):
        self.comando(testo, lambda r: r.startswith("ACK"))
        # Tutto quello che e' arrivato prima dell'ACK riguarda movimenti
        # precedenti di queste colonne: non va confuso con la fine di questo.
        lista = self._colonne(colonne)
        self._eventi = [e for e in self._eventi if e.get("c") not in lista]
        if not attendi:
            return None
        return self.attendi_fine(lista, timeout)

    # -- comandi immediati ----------------------------------------------------
    def ping(self):
        return self.comando("PING", lambda r: r == "PONG") == "PONG"

    def info(self):
        return self.comando("INFO", lambda r: r.startswith("octopus_"))

    def status(self):
        """Stato di tutto in un dizionario.

        Chiavi per colonna (liste di 6 valori, indice 0 = colonna 1): stato, pos,
        homed, corsa, fcmin, en, dirinv, vel, acc.
        Altre: led (lista dei 4 LED), puls, respiro, wd, uptime (s), reset.
        """
        riga = self.comando("STATUS", lambda r: r.startswith("STATUS "))
        stato = {}
        for coppia in riga.split()[1:]:
            chiave, _, valore = coppia.partition("=")
            if chiave in CHIAVI_COLONNA or chiave == "led":
                valori = valore.split(",")
                stato[chiave] = valori if chiave == "stato" else [int(v) for v in valori]
            else:
                try:
                    stato[chiave] = int(valore)
                except ValueError:
                    stato[chiave] = valore
        return stato

    def finecorsa(self):
        """Stato dei 6 finecorsa MIN: {'1min': 0, '2min': 0, ..., '6min': 0}.

        1 = premuto o filo staccato (cablaggio NC).
        """
        riga = self.comando("FC", lambda r: r.startswith("FC "))
        stato = {}
        for coppia in riga.split()[1:]:
            chiave, _, valore = coppia.partition("=")
            stato[chiave] = int(valore)
        return stato

    def abilita(self, on=True, colonne=None):
        """Abilita (on=True) o disabilita i driver. Restituisce {colonna: 0|1}."""
        riga = self.comando(f"EN {self._spec(colonne)} {1 if on else 0}",
                            lambda r: r.startswith("OK EN"))
        return self._per_colonna(riga)

    def stop(self, colonne=None):
        """Ferma subito le colonne (None = tutte)."""
        self.comando(f"STOP {self._spec(colonne)}", lambda r: r.startswith("OK STOP"))

    def velocita(self, vel=None, acc=None, colonne=None):
        """Imposta velocita' (passi/s) e/o accelerazione (passi/s^2) di MOVE e GOTO.

        Senza vel e acc legge soltanto. Restituisce {colonna: (vel, acc)}.
        Valgono dal prossimo movimento; al riavvio della Octopus tornano 800 e 4000.
        L'accelerazione vale anche per goto() con la durata.
        """
        spec = self._spec(colonne)
        if vel is not None:
            self.comando(f"VEL {spec} {int(vel)}", lambda r: r.startswith("OK VEL"))
        if acc is not None:
            self.comando(f"ACC {spec} {int(acc)}", lambda r: r.startswith("OK ACC"))
        v = self._per_colonna(self.comando("VEL", lambda r: r.startswith("OK VEL")))
        a = self._per_colonna(self.comando("ACC", lambda r: r.startswith("OK ACC")))
        return {c: (v[c], a[c]) for c in v}

    def corsa(self, colonna=None, passi=None):
        """Imposta la corsa utile di una colonna, o le legge tutte.

        Il firmware rifiuta GOTO e MOVE oltre la corsa; senza corsa (-1) rifiuta
        GOTO e limita MOVE verso MAX a 4 mm. Restituisce {colonna: corsa}.
        """
        if colonna is not None and passi is not None:
            riga = self.comando(f"CORSA {int(colonna)} {int(passi)}",
                                lambda r: r.startswith("OK CORSA"))
            self._corse[int(colonna)] = None if int(passi) < 0 else int(passi)
        else:
            riga = self.comando("CORSA", lambda r: r.startswith("OK CORSA"))
        return self._per_colonna(riga)

    def imposta_corse(self, corse):
        """Manda alla Octopus le corse del config.yaml: {colonna: passi o None}.

        None = non misurata (la colonna puo' fare home() ma non goto()).
        Le corse mandate (anche con corsa()) restano in memoria e home() le
        rimanda: se la Octopus si e' riavviata (le perde), tornano prima
        dell'homing. Restituisce {colonna: corsa} letto dalla Octopus.
        """
        for c, passi in sorted(corse.items()):
            self.corsa(int(c), -1 if passi is None else int(passi))
        return self.corsa()

    def inverti(self, colonne, valore=None):
        """Verso del motore: valore None lo inverte, 0/1 lo imposta. {colonna: dirinv}.

        Se il verso cambia, la colonna va rifatta con home(). La corsa resta.
        """
        testo = f"INVERTI {self._spec(colonne)}" + ("" if valore is None else f" {int(valore)}")
        return self._per_colonna(self.comando(testo, lambda r: r.startswith("OK INVERTI")))

    def diagnostica(self):
        """Giri del loop al secondo, giro piu' lungo (us), byte di uscita persi.

        I valori sono misurati dall'ultima chiamata (poi il firmware li azzera).
        Con sei colonne in moto loop_max_us deve restare ben sotto il tempo tra
        due passi (250 us a 4000 passi/s).
        """
        riga = self.comando("DIAG", lambda r: r.startswith("OK DIAG"))
        return {k: int(v) for k, v in (p.split("=") for p in riga.split()[2:])}

    def watchdog(self, ms=None):
        """Watchdog del collegamento in ms (0 = spento). Senza argomento lo legge."""
        testo = "WD" if ms is None else f"WD {int(ms)}"
        return int(self.comando(testo, lambda r: r.startswith("OK WD")).split()[2])

    # -- LED e luce del pulsante (funzionano anche durante i movimenti) --------
    def led(self, n, valore):
        """LED n della scenografia (1..4 = FAN0..FAN3) a luminosita' 0..1000, subito."""
        self.comando(f"LED {int(n)} {int(valore)}", lambda r: r.startswith("OK LED"))

    def fade(self, n, valore, ms):
        """Dissolvenza del LED n fino a valore (0..1000) in ms millisecondi.

        Ritorna subito: la dissolvenza la esegue la Octopus.
        """
        self.comando(f"FADE {int(n)} {int(valore)} {int(ms)}",
                     lambda r: r.startswith("OK FADE"))

    def pulsante(self, valore, ms=0):
        """Luce del pulsante (FAN4) a luminosita' 0..1000.

        Con ms > 0 ci arriva con una dissolvenza. Ferma il respiro.
        """
        testo = f"PULS {int(valore)}" + (f" {int(ms)}" if ms else "")
        self.comando(testo, lambda r: r.startswith("OK PULS"))

    def pulsante_respiro(self, periodo_ms=3000):
        """La luce del pulsante "respira" (1000 -> 100 -> 1000) con questo periodo.

        Il respiro lo esegue la Octopus finche' non arriva un altro comando PULS
        (o finche' il Pi non tace per piu' del watchdog del collegamento).
        """
        self.comando(f"PULS RESPIRO {int(periodo_ms)}", lambda r: r.startswith("OK PULS"))

    # -- movimenti ------------------------------------------------------------
    def move(self, colonna, passi, attendi=True, timeout=120.0):
        """Movimento relativo (+ verso MAX). Restituisce la posizione finale.

        Verso MAX non oltre la corsa; se la colonna non e' homed o la corsa non
        e' nota, al massimo 1600 passi (4 mm) per volta.
        """
        fine = self._movimento(f"MOVE {int(colonna)} {int(passi)}", colonna, attendi, timeout)
        return fine[colonna]["pos"] if fine else None

    def prova(self, colonna, passi, attendi=True, timeout=30.0):
        """Collaudo dello slot: movimento SENZA finecorsa (max 3200 passi, 1600 passi/s)."""
        fine = self._movimento(f"PROVA {int(colonna)} {int(passi)}", colonna, attendi, timeout)
        return fine[colonna]["pos"] if fine else None

    def goto(self, colonna, posizione, durata=None, attendi=True, timeout=None):
        """Va alla posizione assoluta 0..corsa (serve home() e la corsa). Restituisce
        la posizione finale.

        Con durata (secondi) il firmware sceglie la velocita' perche' il movimento
        duri quel tempo, con l'accelerazione della colonna; se non ci sta solleva
        OctopusError con la durata minima.
        """
        testo = f"GOTO {int(colonna)} {int(posizione)}"
        if durata is not None:
            testo += f" {max(1, round(durata * 1000))}"
        if timeout is None:
            timeout = max(120.0, 2 * (durata or 0) + 10)
        fine = self._movimento(testo, colonna, attendi, timeout)
        return fine[colonna]["pos"] if fine else None

    def home(self, colonne=None, attendi=True, timeout=180.0):
        """Ricerca dello zero sul MIN (None = tutte le colonne insieme).

        Prima rimanda le corse gia' mandate (imposta_corse(), corsa()), se ci sono.
        """
        if self._corse:
            for c, passi in sorted(self._corse.items()):
                self.corsa(int(c), -1 if passi is None else int(passi))
        self._movimento(f"HOME {self._spec(colonne)}", colonne, attendi, timeout)

    def verifica_zero(self, colonna, avvicinamento=None, oltre=100, pausa=0.01, timeout=60.0):
        """Controllo dei passi persi: da pos 0 va verso MIN finche' scatta.

        Il MIN deve scattare intorno a pos=-margine (800 passi, letto da INFO).
        Arriva veloce fino a -avvicinamento (di base margine - 50), poi
        prosegue un passo alla volta, cosi' la misura non dipende dalla
        velocita'. Restituisce
        la prima posizione in cui il MIN risulta premuto. Dopo questa prova
        serve un nuovo home().
        """
        chiave = f"{colonna}min"
        if avvicinamento is None:
            avvicinamento = self.margine - 50
        self.goto(colonna, 0, timeout=timeout)
        try:
            pos = self.move(colonna, -avvicinamento, timeout=timeout)
        except ErroreColonna as e:
            if "FC_MIN" in e.evento.get("testo", ""):
                return e.evento["pos"]   # scattato prima del previsto
            raise
        for _ in range(self.margine - avvicinamento + oltre):
            if self.finecorsa()[chiave] == 1:
                return pos
            try:
                pos = self.move(colonna, -1, timeout=timeout)
            except ErroreColonna as e:
                if "FC_MIN" in e.evento.get("testo", ""):
                    return e.evento["pos"]
                raise
            self.attendi(pausa)
        raise OctopusError(f"colonna {colonna}: il finecorsa MIN non e' scattato")
