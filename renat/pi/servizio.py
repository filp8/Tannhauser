"""Messaggi a systemd quando museo.py gira come servizio (installa_servizio.sh).

battito() va chiamato spesso: se per 60 s non arriva niente systemd considera
bloccato il programma e lo riavvia. Da terminale queste funzioni non fanno
niente. Protocollo: man sd_notify.
"""

import os
import socket
import time

_ultimo_battito = 0.0


def attivo():
    """True se il programma e' stato lanciato da systemd."""
    return bool(os.environ.get("NOTIFY_SOCKET"))


def _manda(testo):
    indirizzo = os.environ.get("NOTIFY_SOCKET")
    if not indirizzo:
        return
    if indirizzo.startswith("@"):
        indirizzo = "\0" + indirizzo[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as presa:
            presa.sendto(testo.encode(), indirizzo)
    except OSError:
        pass                    # senza systemd lo spettacolo va avanti lo stesso


def pronto():
    _manda("READY=1")


def stato(testo):
    """Si legge con: systemctl status tannhauser"""
    _manda(f"STATUS={testo}")


def battito():
    """Il programma e' vivo. Al massimo un messaggio al secondo."""
    global _ultimo_battito
    adesso = time.monotonic()
    if adesso - _ultimo_battito >= 1:
        _ultimo_battito = adesso
        _manda("WATCHDOG=1")
