#!/usr/bin/env python3
"""mpv simulato per le prove: stesso protocollo JSON, nessun video.

Il contenuto dei "video" di prova dice cosa succede:
    durata=0.4      dura 0,4 secondi
    rotto           non si apre
    senza-schermo   parte, ma l'uscita video non funziona
    si-rovina       errore a meta' riproduzione
    crash           mpv si chiude a meta' riproduzione
    blocco          mpv smette di rispondere
    in-ritardo=5    dura 5 secondi, ma nei primi 0,1 il tempo non e' disponibile
"crash=2", "blocco=2" e "si-rovina=2" lo fanno dopo 2 secondi. Un .png resta sullo schermo finche' non arriva altro. I comandi ricevuti
finiscono nel file indicato da FINTO_MPV_LOG. Con FINTO_MPV_SCALA=4 il video
scorre 4 volte piu' veloce, come il simulatore della Octopus con --scala 4;
con FINTO_MPV_AVVIO=0.5 ci mette mezzo secondo a partire. A --drm-mode=help
risponde con il testo di FINTO_MPV_MODI.
"""

import json
import os
import select
import socket
import sys
import time


class FintoMpv:
    def __init__(self, fd):
        self.presa = socket.socket(fileno=fd)
        self.voce = 0
        self.file = None            # contenuto di quello che si sta riproducendo
        self.inizio = self.durata = 0
        self.scala = float(os.environ.get("FINTO_MPV_SCALA", 1))
        self.log = open(os.environ.get("FINTO_MPV_LOG", os.devnull), "a")
        self.scrivi_log({"argomenti": sys.argv[1:]})

    def scrivi_log(self, dati):
        self.log.write(json.dumps(dati) + "\n")
        self.log.flush()

    def manda(self, **dati):
        riga = (json.dumps(dati) + "\n").encode()
        self.presa.sendall(riga[:7])        # a pezzi, come puo' capitare davvero
        self.presa.sendall(riga[7:])

    def fine(self, motivo, **altro):
        self.file = None
        self.manda(event="end-file", reason=motivo, playlist_entry_id=self.voce, **altro)

    def tempo(self):
        return (time.monotonic() - self.inizio) * self.scala

    def carica(self, percorso):
        if self.file is not None:
            self.fine("stop")
        self.voce += 1
        self.manda(event="start-file", playlist_entry_id=self.voce)
        if percorso.endswith(".png"):
            self.file, self.durata = "immagine", float("inf")
        else:
            self.file = open(percorso).read().strip()
            self.durata = float(self.file.split("=")[1]) if "=" in self.file else 0.2
        if self.file == "rotto":
            self.fine("error", file_error="unrecognized file format")
            return
        self.manda(event="file-loaded")
        self.manda(event="audio-reconfig")
        self.inizio = time.monotonic()
        self.manda(event="playback-restart")

    def rispondi(self, richiesta):
        comando, *arg = richiesta["command"]
        self.scrivi_log(richiesta["command"])
        id_ = richiesta["request_id"]
        if comando == "get_property":
            valori = {"idle-active": self.file is None}
            if self.file is not None:
                valori.update({"time-pos": self.tempo(), "duration": self.durata,
                               "vo-configured": self.file != "senza-schermo"})
                if self.file.startswith("in-ritardo") and self.tempo() < 0.1:
                    del valori["time-pos"]
            self.manda(event="video-reconfig")          # un evento prima della risposta
            if arg[0] in valori:
                self.manda(request_id=id_, error="success", data=valori[arg[0]])
            else:
                self.manda(request_id=id_, error="property unavailable")
        elif comando == "loadfile":
            self.manda(request_id=id_, error="success", data={"playlist_entry_id": self.voce + 1})
            self.carica(arg[0])
        elif comando == "stop":
            self.manda(request_id=id_, error="success")
            if self.file is not None:
                self.fine("stop")
        elif comando == "set_property":
            self.manda(request_id=id_, error="success")
        else:
            self.manda(request_id=id_, error="invalid parameter")

    def gira(self):
        resto = b""
        while True:
            if select.select([self.presa], [], [], 0.005)[0]:
                dati = self.presa.recv(4096)
                if not dati:
                    self.scrivi_log("chiuso")
                    return
                *righe, resto = (resto + dati).split(b"\n")
                for riga in righe:
                    self.rispondi(json.loads(riga))
            if self.file is None or self.tempo() < self.durata:
                continue
            if self.file.startswith("crash"):
                os._exit(1)
            if self.file.startswith("blocco"):
                time.sleep(60)
            if self.file.startswith("si-rovina"):
                self.fine("error", file_error="loading failed")
            else:
                self.fine("eof")


if __name__ == "__main__":
    if "--drm-mode=help" in sys.argv:
        print(os.environ.get("FINTO_MPV_MODI", "Cannot retrieve DRM resources: Operation not supported"))
        sys.exit()
    canale = next(a for a in sys.argv if a.startswith("--input-ipc-client=fd://"))
    time.sleep(float(os.environ.get("FINTO_MPV_AVVIO", 0)))
    FintoMpv(int(canale.rsplit("/", 1)[1])).gira()
