"""Il pulsante che avvia lo spettacolo.

    p = Pulsante(17)            # contatto tra GPIO17 e GND
    p.azzera()                  # le pressioni di prima non contano
    while not p.premuto():      # True una volta sola per ogni pressione
        ...

Tastiera() fa lo stesso con il tasto Invio, per provare senza pulsante. La
luce del pulsante e' sulla Octopus: octopus.py, pulsante() e pulsante_respiro().
"""

import select
import sys
import threading

ANTIRIMBALZO = 0.05     # s


class ErrorePulsante(Exception):
    """Il pulsante non si puo' leggere."""


class Pulsante:
    def __init__(self, gpio):
        try:
            from gpiozero import Button
        except ImportError:
            raise ErrorePulsante("manca il modulo gpiozero: installalo con "
                                 "sudo apt install python3-gpiozero python3-lgpio") from None
        self._pressione = threading.Event()     # gpiozero avvisa da un altro thread
        self._bottone = Button(gpio, bounce_time=ANTIRIMBALZO)
        self._bottone.when_pressed = self._pressione.set

    def azzera(self):
        self._pressione.clear()

    def premuto(self):
        premuto = self._pressione.is_set()
        self._pressione.clear()
        return premuto

    def close(self):
        self._bottone.close()


class Tastiera:
    def __init__(self, ingresso=None):
        self._ingresso = ingresso or sys.stdin

    def _riga(self):
        """True se c'era una riga da leggere."""
        if self._ingresso is None or not select.select([self._ingresso], [], [], 0)[0]:
            return False
        if not self._ingresso.buffer.raw.read(1):
            self._ingresso = None               # ingresso chiuso: nessuno puo' piu' premere
            return False
        return True

    def azzera(self):
        while self._riga():
            pass

    def premuto(self):
        premuto = self._riga()
        self.azzera()
        return premuto

    def close(self):
        pass
