#!/usr/bin/env python3
"""Lettura e controllo di spettacolo.yaml, la coreografia del plastico.

Da terminale controlla un file, senza muovere niente e senza la Octopus:

    python3 timeline.py                    # spettacolo.yaml accanto a questo modulo
    python3 timeline.py /percorso/file.yaml

Da Python:

    import timeline

    s = timeline.carica()       # ErroreSpettacolo se il file contiene errori
    for e in s.eventi:          # Movimento e Luce, in ordine di tempo
        print(e.t, e)

Il file si crea con editor/editor_coreografia.html, che applica le stesse
regole. Le posizioni sono in % della corsa: qui diventano passi con le corse
del config.yaml, quindi se una colonna viene rimisurata la coreografia resta
valida.
"""

import math
import sys
from dataclasses import dataclass
from pathlib import Path

import config

PERCORSO = Path(__file__).with_name("spettacolo.yaml")
N_COLONNE = config.N_COLONNE
N_LUCI = 4

# Limiti della Octopus per GOTO con durata: gli stessi del firmware
VEL_MASSIMA = 5200          # passi/s (13 mm/s), VEL_MAX_DURATA
ACC = 4000                  # passi/s^2 (10 mm/s^2), ACC_DEFAULT
DURATA_MASSIMA = 600        # s, MS_MAX_DURATA
MARGINE = 0.002             # s: con la durata esattamente minima il firmware puo'
                            # rifiutare il movimento per un arrotondamento

TOLLERANZA_CORSA = 1        # mm tra la corsa scritta nell'editor e quella misurata


class ErroreSpettacolo(Exception):
    """spettacolo.yaml mancante o sbagliato.

    problemi: tutti gli errori trovati, come [(riga o None, testo)].
    """

    def __init__(self, percorso, problemi):
        self.percorso = Path(percorso)
        self.problemi = problemi
        super().__init__("\n".join([f"{self.percorso.name} contiene errori:"]
                                   + [f"  {_con_riga(*p)}" for p in problemi]))


@dataclass(frozen=True)
class Movimento:
    t: float            # secondi dall'inizio del video
    colonna: int        # 1..6
    percento: float     # posizione di arrivo, % della corsa
    passi: int          # la stessa posizione in passi, per GOTO
    durata: float       # secondi
    riga: int           # riga del file, per i messaggi


@dataclass(frozen=True)
class Luce:
    t: float
    n: int              # 1..4
    valore: int         # 0..1000
    durata: float       # secondi, 0 = subito
    riga: int


@dataclass(frozen=True)
class Spettacolo:
    nome: str
    video: Path
    immagine: Path | None       # schermo in attesa; None = nero
    riposo_colonne: dict        # {colonna: passi}
    riposo_luci: dict           # {luce: 0..1000}
    eventi: tuple               # Movimento e Luce in ordine di tempo
    avvisi: tuple               # (riga o None, testo): strano, ma non impedisce di partire

    @property
    def fine(self):
        """Secondo in cui finisce l'ultimo evento."""
        return max((e.t + e.durata for e in self.eventi), default=0)


def _con_riga(riga, testo):
    return testo if riga is None else f"riga {riga}: {testo}"


def _n(x):
    """Un numero come lo scriverebbe una persona: 15 e non 15.0, 12.7 e non 12.700001."""
    return f"{round(x, 2):g}"


def durata_minima(passi, vel_massima=VEL_MASSIMA):
    """Secondi che servono a una colonna per fare tanti passi, da ferma a ferma.

    Come tempoMinimo() del firmware: conta anche accelerazione e frenata.
    """
    d = abs(passi)
    if ACC * d >= vel_massima ** 2:
        return d / vel_massima + vel_massima / ACC
    return 2 * math.sqrt(d / ACC)


def durata_accettata(passi, vel_massima=VEL_MASSIMA):
    """La piu' corta durata da scrivere nel file, in decimi di secondo."""
    return math.ceil((durata_minima(passi, vel_massima) + MARGINE) * 10) / 10


# -- lettura dello YAML ricordando i numeri di riga ----------------------------

class _Mappa(dict):
    """Le voci 'nome: valore' di un blocco. riga = inizio del blocco, righe = {nome: riga}."""


class _Lista(list):
    """Una lista. righe = riga di ogni elemento."""


def _leggi(testo):
    """Restituisce (dati, errori). I blocchi sono _Mappa e _Lista."""
    yaml = config._yaml()
    errori = []

    class Lettore(yaml.SafeLoader):
        pass

    def mappa(lettore, nodo):
        m = _Mappa()
        m.riga, m.righe = nodo.start_mark.line + 1, {}
        yield m
        for nodo_nome, nodo_valore in nodo.value:
            riga = nodo_nome.start_mark.line + 1
            if not isinstance(nodo_nome, yaml.ScalarNode):
                errori.append((riga, "mi aspettavo 'nome: valore'"))
                continue
            nome = lettore.construct_object(nodo_nome, deep=True)
            if nome in m:
                errori.append((riga, f"{nome} e' scritto due volte nello stesso blocco"))
                continue
            m[nome] = lettore.construct_object(nodo_valore, deep=True)
            m.righe[nome] = riga

    def lista(lettore, nodo):
        v = _Lista()
        v.righe = [n.start_mark.line + 1 for n in nodo.value]
        yield v
        v.extend(lettore.construct_object(n, deep=True) for n in nodo.value)

    Lettore.add_constructor("tag:yaml.org,2002:map", mappa)
    Lettore.add_constructor("tag:yaml.org,2002:seq", lista)
    try:
        return yaml.load(testo, Loader=Lettore), errori
    except yaml.YAMLError as e:
        segno = getattr(e, "problem_mark", None)
        problema = getattr(e, "problem", None) or str(e)
        if "\\t" in problema:
            problema = "c'e' un tabulatore: per il rientro usa gli spazi"
        else:
            problema = f"scritto male, controlla rientri, virgole e parentesi ({problema})"
        return None, [(segno.line + 1 if segno else None, problema)]


# -- controlli -----------------------------------------------------------------

def _numero(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


class _Controllo:
    """Costruisce lo Spettacolo raccogliendo tutti gli errori, non solo il primo."""

    def __init__(self, dati, percorso, corse):
        self.dati = dati
        self.cartella = percorso.parent
        self.corse = corse
        self.errori = []
        self.avvisi = []
        self.vel_massima = VEL_MASSIMA

    def errore(self, riga, testo):
        self.errori.append((riga, testo))

    def avviso(self, riga, testo):
        self.avvisi.append((riga, testo))

    # Ogni funzione qui sotto segnala l'errore e restituisce None se il valore non va

    def numero(self, blocco, nome, dove, minimo=-math.inf, massimo=math.inf):
        riga = blocco.righe.get(nome, blocco.riga)
        if blocco.get(nome) is None:
            return self.errore(riga, f"{dove}: manca {nome}")
        v = blocco[nome]
        if not _numero(v):
            virgola = isinstance(v, str) and _numero_con_virgola(v)
            return self.errore(riga, f"{dove}: {nome} deve essere un numero, non {v!r}"
                               + (" (per i decimali usa il punto)" if virgola else ""))
        if not minimo <= v <= massimo:
            limiti = (f"da {_n(minimo)} a {_n(massimo)}" if massimo < math.inf
                      else "0 o piu', non negativo")
            return self.errore(riga, f"{dove}: {nome} deve essere {limiti}, non {_n(v)}")
        return v

    def indice(self, blocco, massimo, dove):
        v = self.numero(blocco, "n", dove)
        if v is None:
            return None
        if v != int(v) or not 1 <= v <= massimo:
            return self.errore(blocco.righe["n"], f"{dove}: n deve essere da 1 a {massimo}, non {_n(v)}")
        return int(v)

    def sei_valori(self, blocco, nome, dove):
        """Lista di 6 percentuali, null compresi. Restituisce [(colonna, %)] senza i null."""
        riga = blocco.righe.get(nome, blocco.riga)
        v = blocco.get(nome)
        if v is None:
            return self.errore(riga, f"{dove}: manca {nome}")
        if not isinstance(v, list) or len(v) != N_COLONNE:
            return self.errore(riga, f"{dove}: {nome} deve avere {N_COLONNE} valori, uno per colonna, "
                               "tra parentesi quadre")
        valori = []
        for c, p in enumerate(v, start=1):
            if p is None:
                continue
            if not _numero(p) or not 0 <= p <= 100:
                return self.errore(riga, f"{dove}: la posizione della colonna {c} deve essere "
                                   f"un numero da 0 a 100, non {p!r}")
            valori.append((c, p))
        return valori

    def sezione(self, nome):
        """Sezione di primo livello; se manca o non va, una vuota."""
        v = self.dati.get(nome)
        if isinstance(v, _Mappa):
            return v
        riga = self.dati.righe.get(nome)
        if v is not None:
            self.errore(riga, f"{nome} deve contenere righe 'nome: valore'")
        vuota = _Mappa()
        vuota.riga, vuota.righe = riga, {}
        return vuota

    def sconosciute(self, blocco, note, dove):
        for nome, valore in blocco.items():
            if nome in note:
                continue
            if isinstance(nome, (int, float)) and valore is None:
                self.errore(blocco.righe[nome], f"{dove}: {nome} da solo non vuol dire niente "
                            "(per i decimali usa il punto, non la virgola)")
            else:
                self.avviso(blocco.righe[nome], f"{dove}: non conosco {nome}, lo ignoro")

    def media(self, blocco, nome, dove):
        v = blocco.get(nome)
        if v is None:
            return None
        if not isinstance(v, str) or not v.strip():
            return self.errore(blocco.righe[nome], f"{dove}: {nome} deve essere il percorso di un file, "
                               "es. media/atto1.mp4")
        percorso = self.cartella / v
        if not percorso.is_file():
            self.avviso(blocco.righe[nome], f"non trovo {v}")
        return percorso

    def passi(self, colonna, percento, riga):
        """Da % a passi, se la corsa della colonna e' nota."""
        corsa = self.corse.get(colonna)
        if corsa is None:
            if percento == 0:
                return 0
            return self.errore(riga, f"colonna {colonna}: corsa non ancora misurata "
                               f"(python3 misura_corsa.py --colonna {colonna})")
        return round(corsa * percento / 100)

    # -- le sezioni del file ---------------------------------------------------

    def plastico(self):
        p = self.sezione("plastico")
        self.sconosciute(p, ("corse_mm", "velocita_max", "teatro"), "plastico")
        massima = VEL_MASSIMA / config.PASSI_MM
        if p.get("velocita_max") is not None:
            v = self.numero(p, "velocita_max", "plastico")
            if v is not None and not 1 <= v <= massima:
                self.errore(p.righe["velocita_max"], f"plastico: velocita_max deve essere da 1 a "
                            f"{_n(massima)} mm/s, il massimo della Octopus, non {_n(v)}")
            elif v is not None:
                self.vel_massima = v * config.PASSI_MM
        corse = p.get("corse_mm")
        if isinstance(corse, list):
            diverse = [f"colonna {c}: {_n(mm)} mm invece di {_n(self.corse[c] / config.PASSI_MM)}"
                       for c, mm in enumerate(corse[:N_COLONNE], start=1)
                       if _numero(mm) and self.corse.get(c) is not None
                       and abs(mm - self.corse[c] / config.PASSI_MM) > TOLLERANZA_CORSA]
            if diverse:
                self.avviso(p.righe["corse_mm"], "le corse scritte nell'editor non sono quelle misurate ("
                            + ", ".join(diverse) + "): correggile nell'editor")

    def riposo(self):
        r = self.sezione("riposo")
        self.sconosciute(r, ("immagine", "colonne", "luci"), "riposo")
        immagine = self.media(r, "immagine", "riposo")
        if r.get("immagine") is None:
            self.avviso(r.riga, "riposo: manca immagine, in attesa lo schermo resta nero")

        percento = {c: 0 for c in range(1, N_COLONNE + 1)}
        if r.get("colonne") is not None:
            percento.update(self.sei_valori(r, "colonne", "riposo") or [])
        riga = r.righe.get("colonne", r.riga)
        passi = {c: self.passi(c, p, riga) for c, p in percento.items()}

        luci = {n: 0 for n in range(1, N_LUCI + 1)}
        scritte = r.get("luci")
        if scritte is not None and not isinstance(scritte, _Mappa):
            self.errore(r.righe["luci"], "riposo: scrivi le luci cosi': luci: {1: 150, 2: 0}")
        elif scritte is not None:
            for n in scritte:
                if n not in luci:
                    self.errore(scritte.righe[n], f"riposo: luce {n}: le luci vanno da 1 a {N_LUCI}")
                    continue
                v = self.numero(scritte, n, "riposo: luci", 0, 1000)
                luci[n] = 0 if v is None else round(v)
        return immagine, passi, luci

    def evento(self, e, riga):
        """Un elemento di 'eventi'. Restituisce la lista dei Movimento e delle Luce."""
        if not isinstance(e, _Mappa):
            self.errore(riga, "evento sbagliato: deve essere come "
                        "- {t: 5, luce: {n: 1, valore: 800, durata: 2}}")
            return []
        self.sconosciute(e, ("t", "nota", "colonna", "colonne", "luce"), "evento")
        t = self.numero(e, "t", "evento", 0)
        azioni = [a for a in ("colonna", "colonne", "luce") if a in e]
        if len(azioni) != 1:
            self.errore(e.riga, "evento: serve una sola azione tra colonna, colonne e luce" if azioni
                        else "evento: manca l'azione: colonna, colonne o luce")
            return []
        nome = azioni[0]
        a = e[nome]
        if not isinstance(a, _Mappa):
            self.errore(e.righe[nome], f"{nome}: scrivi i valori tra parentesi graffe, "
                        "es. {n: 1, a: 60, durata: 9}")
            return []
        if nome == "luce":
            self.sconosciute(a, ("n", "valore", "durata"), nome)
            n = self.indice(a, N_LUCI, nome)
            valore = self.numero(a, "valore", nome, 0, 1000)
            durata = self.numero(a, "durata", nome, 0)
            if None in (t, n, valore, durata):
                return []
            return [Luce(t, n, round(valore), durata, e.riga)]

        if nome == "colonna":
            self.sconosciute(a, ("n", "a", "durata"), nome)
            n = self.indice(a, N_COLONNE, nome)
            p = self.numero(a, "a", nome, 0, 100)
            arrivi = None if None in (n, p) else [(n, p)]
        else:
            self.sconosciute(a, ("a", "durata"), nome)
            arrivi = self.sei_valori(a, "a", nome)
            if arrivi == []:
                self.avviso(e.riga, "colonne: tutti i valori sono null, non si muove niente")
        durata = self.numero(a, "durata", nome)
        if durata is not None and not 0 < durata <= DURATA_MASSIMA:
            durata = self.errore(a.righe["durata"], f"{nome}: durata deve essere maggiore di 0 e al "
                                 f"massimo {DURATA_MASSIMA} s, non {_n(durata)}")
        if None in (t, arrivi, durata):
            return []
        movimenti = [(c, p, self.passi(c, p, e.riga)) for c, p in arrivi]
        return [Movimento(t, c, p, passi, durata, e.riga)
                for c, p, passi in movimenti if passi is not None]

    def movimenti(self, eventi, riposo):
        """Ogni colonna parte da dove e' arrivata prima: distanze, durate e sovrapposizioni."""
        posizione = dict(riposo)
        precedente = {}
        for m in eventi:
            if not isinstance(m, Movimento) or posizione[m.colonna] is None:
                continue
            prima = precedente.get(m.colonna)
            if prima and prima.t + prima.durata > m.t + 1e-6:
                self.errore(m.riga, f"colonna {m.colonna}: a {_n(m.t)} s e' ancora in movimento fino a "
                            f"{_n(prima.t + prima.durata)} s (evento alla riga {prima.riga})")
            distanza = abs(m.passi - posizione[m.colonna])
            minima = durata_minima(distanza, self.vel_massima)
            if distanza == 0:
                self.avviso(m.riga, f"colonna {m.colonna}: e' gia' al {_n(m.percento)} %, non si muove")
            elif m.durata < minima + MARGINE:
                self.errore(m.riga, f"colonna {m.colonna}: {_n(distanza / config.PASSI_MM)} mm in "
                            f"{_n(m.durata)} s sono troppo veloci, servono almeno "
                            f"{_n(durata_accettata(distanza, self.vel_massima))} s (massimo "
                            f"{_n(self.vel_massima / config.PASSI_MM)} mm/s, piu' accelerazione e frenata)")
            posizione[m.colonna] = m.passi
            precedente[m.colonna] = m

    def spettacolo(self):
        self.sconosciute(self.dati, ("spettacolo", "plastico", "riposo", "eventi"), "file")
        s = self.sezione("spettacolo")
        self.sconosciute(s, ("nome", "video"), "spettacolo")
        video = self.media(s, "video", "spettacolo")
        if s.get("video") is None:
            self.errore(s.riga, "spettacolo: manca video, es. video: media/atto1.mp4")
        self.plastico()
        immagine, riposo, luci = self.riposo()

        lista = self.dati.get("eventi")
        eventi = []
        if not isinstance(lista, _Lista):
            self.errore(self.dati.righe.get("eventi"), "eventi manca o non e' una lista: "
                        "ogni evento comincia con '- t:'")
        else:
            for e, riga in zip(lista, lista.righe):
                eventi += self.evento(e, riga)
            if not lista:
                self.avviso(self.dati.righe["eventi"], "nessun evento: parte solo il video")
        eventi.sort(key=lambda e: e.t)
        self.movimenti(eventi, riposo)
        return Spettacolo(str(s.get("nome") or "senza nome"), video, immagine, riposo, luci,
                          tuple(eventi), tuple(self.avvisi))


def _numero_con_virgola(testo):
    try:
        float(testo.replace(",", "."))
    except ValueError:
        return False
    return "," in testo


def carica(percorso=None, corse=None):
    """Legge e controlla spettacolo.yaml. Restituisce uno Spettacolo.

    corse: {colonna: passi o None}; di base quelle del config.yaml.
    Se il file contiene errori solleva ErroreSpettacolo, che li elenca tutti.
    """
    percorso = Path(percorso or PERCORSO)
    if corse is None:
        corse = config.carica()["corse"]
    try:
        testo = percorso.read_bytes().decode("utf-8-sig")
    except FileNotFoundError:
        raise ErroreSpettacolo(percorso, [(None, f"{percorso} non esiste")]) from None
    except UnicodeDecodeError:
        raise ErroreSpettacolo(percorso, [(None, "il file non e' in UTF-8: salvalo di nuovo "
                                           "scegliendo la codifica UTF-8")]) from None
    dati, errori = _leggi(testo)
    if dati is None and not errori:
        errori = [(None, "il file e' vuoto")]
    elif not errori and not isinstance(dati, _Mappa):
        errori = [(1, "mancano le sezioni spettacolo, riposo ed eventi")]
    if errori:
        raise ErroreSpettacolo(percorso, errori)
    controllo = _Controllo(dati, percorso, corse)
    spettacolo = controllo.spettacolo()
    if controllo.errori:
        raise ErroreSpettacolo(percorso, sorted(controllo.errori, key=lambda p: p[0] or 0))
    return spettacolo


def main():
    if len(sys.argv) > 2:
        raise SystemExit("Uso: python3 timeline.py [spettacolo.yaml]")
    try:
        s = carica(sys.argv[1] if len(sys.argv) == 2 else None)
    except (ErroreSpettacolo, config.ErroreConfig) as e:
        raise SystemExit(f"ERRORE: {e}")
    movimenti = sum(isinstance(e, Movimento) for e in s.eventi)
    print(f"OK: {s.nome}")
    print(f"  {movimenti} movimenti di colonna, {len(s.eventi) - movimenti} cambi di luce, "
          f"l'ultimo finisce a {_n(s.fine)} s")
    for a in s.avvisi:
        print(f"  attenzione, {_con_riga(*a)}")


if __name__ == "__main__":
    main()
