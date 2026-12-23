"""Video e immagine di attesa sullo schermo, con mpv.

    from player import Player

    with Player() as p:
        p.attesa("media/attesa.png")        # None = schermo nero
        p.avvia("media/atto1.mp4")          # torna quando si vede il primo fotogramma
        while (t := p.tempo()) is not None: # secondi dall'inizio del video
            ...                             # None = video finito
        p.attesa("media/attesa.png")

mpv resta acceso per tutto il tempo: tra immagine e video non si torna mai al
terminale. Si comanda con messaggi JSON su un canale privato (ipc.rst nel
manuale di mpv); se questo programma muore il canale si chiude e mpv esce da
solo. Lo schermo si usa in Full HD a 50 Hz, se lo permette: i video sono a 25
fotogrammi al secondo, e in 4K il Pi non ce la fa. Il resto delle impostazioni
video e' in ~/.config/mpv/mpv.conf.

Ogni problema (file che manca, mpv chiuso o bloccato) diventa ErrorePlayer:
dopo un mpv chiuso o bloccato serve un nuovo Player.
"""

import json
import os
import re
import select
import socket
import subprocess
import time
from collections import deque
from pathlib import Path

OPZIONI = (
    "--idle=yes",                       # resta acceso senza niente da riprodurre
    "--force-window=yes",               # e tiene lo schermo (nero)
    "--fullscreen=yes",
    "--keep-open=no",                   # a fine video deve arrivare "end-file"
    "--image-display-duration=inf",
    "--swapchain-depth=1",              # se no un'immagine dopo un'altra resta in coda e non si vede
    "--resume-playback=no",             # sempre dall'inizio
    "--osc=no",
    "--osd-level=0",
    "--cursor-autohide=always",
    "--input-default-bindings=no",
    "--input-terminal=no",
    "--msg-level=all=warn",             # solo avvisi ed errori, nel terminale o nel journal
)
TEMPO_APERTURA = 10.0                   # s al massimo per avviare mpv o aprire un file


PRESE_VIDEO = "/sys/class/drm"


def schermo_collegato(cartella=PRESE_VIDEO):
    """True se a una presa video c'e' uno schermo acceso, o se non si puo' sapere.

    Senza schermo mpv non puo' partire.
    """
    stati = [p.read_text().strip() for p in Path(cartella).glob("card*-*/status")]
    return not stati or "connected" in stati


HZ_PREFERITI = ("50.00", "60.00")       # poi qualunque altro in Full HD


def scegli_modo(testo):
    """Il modo Full HD migliore in quello che stampa mpv --drm-mode=help, None se non c'e'."""
    hz = re.findall(r"\(1920x1080@([\d.]+)Hz\)", testo)
    for voluto in (*HZ_PREFERITI, *hz):
        if voluto in hz:
            return f"1920x1080@{voluto}"
    return None


def _modo_schermo(programma):
    """Le opzioni per usare lo schermo in Full HD; vuote se non si puo' o non si sa."""
    try:
        testo = subprocess.run([programma, "--no-config", "--drm-mode=help"], capture_output=True,
                               text=True, stdin=subprocess.DEVNULL, timeout=TEMPO_APERTURA).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    modo = scegli_modo(testo)
    return [f"--drm-mode={modo}"] if modo else []


class ErrorePlayer(Exception):
    """Il video non parte, si e' interrotto, oppure mpv non c'e' piu'."""


class Player:
    def __init__(self, programma="mpv", opzioni=(), timeout=5.0):
        """opzioni: altre opzioni di mpv; vincono su quelle di qui e su mpv.conf."""
        self._timeout = timeout
        self._id = 0
        self._resto = b""
        self._eventi = deque()          # arrivati mentre si aspettava una risposta
        self._video = None              # nome del video in riproduzione
        schermo = _modo_schermo(programma)
        self._presa, sua = socket.socketpair()
        try:
            self._processo = subprocess.Popen(
                [programma, *OPZIONI, *schermo, f"--input-ipc-client=fd://{sua.fileno()}", *opzioni],
                pass_fds=(sua.fileno(),), stdin=subprocess.DEVNULL)
        except OSError as e:
            self._presa.close()
            raise ErrorePlayer(f"non riesco ad avviare {programma}: {e.strerror}. "
                               "Se manca: sudo apt install mpv") from None
        finally:
            sua.close()
        try:
            self._comando("get_property", "idle-active",    # risponde quando e' pronto
                          timeout=max(timeout, TEMPO_APERTURA))
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        """Chiude mpv, con le buone o con le cattive."""
        self._video = None
        self._presa.close()             # mpv esce da solo quando il canale si chiude
        for forza in (None, self._processo.terminate, self._processo.kill):
            if forza:
                forza()
            try:
                self._processo.wait(1.0)
                return
            except subprocess.TimeoutExpired:
                pass

    @property
    def vivo(self):
        return self._processo.poll() is None

    # -- comandi ----------------------------------------------------------------

    def attesa(self, immagine=None):
        """Mostra l'immagine finche' non arriva altro (None = nero). Interrompe il video."""
        self._video = None
        if immagine is None:
            self._comando("stop")
        else:
            self._apri(immagine, "file-loaded")

    def avvia(self, video):
        """Fa partire il video dall'inizio. Restituisce la sua durata in secondi."""
        self._video = None
        self._apri(video, "playback-restart")
        if not self.proprieta("vo-configured"):
            self.attesa(None)
            raise ErrorePlayer(f"{os.path.basename(video)}: mpv non riesce a usare lo schermo")
        self._video = os.path.basename(video)
        return self.proprieta("duration")

    def tempo(self):
        """Secondi dall'inizio del video, letti da mpv. None = nessun video, o finito."""
        scadenza = self._scadenza()
        while True:
            while self._eventi or self._pronto(0):
                self._gestisci(self._eventi.popleft() if self._eventi else self._leggi(scadenza))
            if self._video is None:
                return None
            t = self.proprieta("time-pos")
            if t is not None:
                return t
            # Appena partito, oppure ultimo fotogramma passato ed "end-file" in arrivo
            if time.monotonic() > scadenza:
                raise ErrorePlayer(f"{self._video}: mpv non dice a che punto e' il video")
            time.sleep(0.005)

    def scrivi(self, testo):
        """Scrive un testo sullo schermo, sopra a quello che c'e', finche' non se ne scrive un altro."""
        for nome, valore in (("osd-level", 1), ("osd-font-size", 26), ("osd-margin-x", 70), ("osd-margin-y", 70),
                             ("osd-msg1", testo.replace("$", "$$"))):
            self._comando("set_property", nome, valore)

    def proprieta(self, nome):
        """Una proprieta' di mpv (es. "frame-drop-count"), None se non disponibile."""
        risposta = self._comando("get_property", nome)
        return risposta.get("data") if risposta["error"] == "success" else None

    # -- protocollo ---------------------------------------------------------------

    def _apri(self, percorso, pronto):
        """Carica un file e aspetta l'evento "pronto"."""
        percorso = os.path.abspath(percorso)
        if not os.path.isfile(percorso):
            raise ErrorePlayer(f"non trovo {percorso}")
        self._comando("loadfile", percorso, "replace")
        scadenza = time.monotonic() + max(self._timeout, TEMPO_APERTURA)
        iniziato = False
        while True:
            evento = self._evento(scadenza)
            if evento["event"] == "start-file":
                iniziato = True         # prima di questo sono eventi del file precedente
            elif iniziato and evento["event"] == "end-file":
                raise ErrorePlayer(f"{os.path.basename(percorso)} non si apre: {_motivo(evento)}")
            elif iniziato and evento["event"] == pronto:
                return

    def _gestisci(self, messaggio):
        if messaggio.get("event") != "end-file" or self._video is None:
            return
        video, self._video = self._video, None
        if messaggio.get("reason") not in ("eof", "stop"):
            raise ErrorePlayer(f"{video} si e' interrotto: {_motivo(messaggio)}")

    def _comando(self, *comando, timeout=None):
        self._id += 1
        richiesta = json.dumps({"command": comando, "request_id": self._id}) + "\n"
        try:
            self._presa.sendall(richiesta.encode())
        except OSError:
            raise self._chiuso() from None
        scadenza = time.monotonic() + (timeout or self._timeout)
        while True:
            messaggio = self._leggi(scadenza)
            if "event" in messaggio:
                self._eventi.append(messaggio)
            elif messaggio.get("request_id") == self._id:
                return messaggio

    def _evento(self, scadenza):
        while not self._eventi:
            messaggio = self._leggi(scadenza)
            if "event" in messaggio:
                self._eventi.append(messaggio)
        return self._eventi.popleft()

    def _scadenza(self):
        return time.monotonic() + self._timeout

    def _pronto(self, secondi):
        """True se c'e' qualcosa da leggere entro questi secondi."""
        return b"\n" in self._resto or bool(select.select([self._presa], [], [], secondi)[0])

    def _leggi(self, scadenza):
        """Il prossimo messaggio di mpv."""
        while b"\n" not in self._resto:
            if not self._pronto(max(0, scadenza - time.monotonic())):
                raise ErrorePlayer("mpv non risponde")
            try:
                dati = self._presa.recv(65536)
            except OSError:
                dati = b""
            if not dati:
                raise self._chiuso()
            self._resto += dati
        riga, self._resto = self._resto.split(b"\n", 1)
        return json.loads(riga)

    def _chiuso(self):
        self._video = None
        return ErrorePlayer("mpv si e' chiuso: i suoi messaggi sono nel terminale o nel journal")


def _motivo(evento):
    return evento.get("file_error") or evento.get("reason") or "motivo sconosciuto"
