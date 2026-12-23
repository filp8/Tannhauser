"""Lettura e controllo del config.yaml delle colonne.

    import config

    cfg = config.carica()        # {'porta': None, 'corse': {1: 37682, 2: None, ...}, 'inverti': []}
    oct, cfg = config.collega()  # apre la Octopus e le manda versi e corse
    with oct:
        oct.home()

Il file e' pi/config.yaml, accanto a questo modulo, e si puo' modificare a
mano. salva_corsa() e salva_inverti() cambiano solo la riga della loro voce:
commenti e resto del file restano come sono.

Serve il modulo yaml: sudo apt install python3-yaml
"""

import datetime
import os
import re
from pathlib import Path

PERCORSO = Path(__file__).with_name("config.yaml")
N_COLONNE = 6
CORSA_MASSIMA = 100000      # come nel firmware: 250 mm con la vite da 4 mm
PASSI_MM = 400              # 1600 passi al giro (1/8 di micropasso), vite da 4 mm


class ErroreConfig(Exception):
    """config.yaml mancante, scritto male o con valori fuori dai limiti."""


def _yaml():
    try:
        import yaml
    except ImportError:
        raise ErroreConfig("manca il modulo yaml: installalo con "
                           "sudo apt install python3-yaml") from None
    return yaml


# Voci usate da museo.py: (valore se non e' scritta, minimo, massimo, solo interi)
VOCI_MUSEO = {
    "pulsante_gpio": (17, 0, 27, True),         # contatto del pulsante tra questo GPIO e GND
    "pausa": (10, 0, 3600, False),              # s dopo lo spettacolo, prima di un nuovo avvio
    "homing_ogni": (10, 1, 1000, True),         # spettacoli tra un homing e l'altro
}


def _intero(v):
    return isinstance(v, int) and not isinstance(v, bool)


def carica(percorso=None):
    """Legge e controlla il config.yaml. Restituisce un dizionario con almeno:

    porta:   percorso della seriale o None (= cercala da sola)
    corse:   {colonna: passi o None} per le colonne 1..6
    inverti: lista ordinata delle colonne con il verso invertito
    pulsante_gpio, pausa, homing_ogni: vedi VOCI_MUSEO (si possono omettere)
    Le altre voci del file restano nel dizionario cosi' come sono.
    """
    percorso = Path(percorso or PERCORSO)
    yaml = _yaml()
    try:
        testo = percorso.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ErroreConfig(f"{percorso} non esiste") from None
    try:
        dati = yaml.safe_load(testo)
    except yaml.YAMLError as e:
        raise ErroreConfig(f"{percorso} non e' scritto bene: {e}") from None
    if dati is None:
        dati = {}
    if not isinstance(dati, dict):
        raise ErroreConfig(f"{percorso}: mi aspettavo delle voci 'nome: valore'")
    return controlla(dati, percorso)


def controlla(dati, percorso="config.yaml"):
    cfg = dict(dati)

    porta = dati.get("porta")
    if porta is not None and not isinstance(porta, str):
        raise ErroreConfig(f"{percorso}: porta deve essere un percorso (es. /dev/ttyACM0) o null")
    cfg["porta"] = porta

    lette = dati.get("corse")
    if lette is None:
        lette = {}
    if not isinstance(lette, dict):
        raise ErroreConfig(f"{percorso}: corse deve avere una riga per colonna, es. '  1: 37682'")
    corse = {c: None for c in range(1, N_COLONNE + 1)}
    for c, passi in lette.items():
        if not _intero(c) or not 1 <= c <= N_COLONNE:
            raise ErroreConfig(f"{percorso}: corse: colonna {c!r} non valida (da 1 a {N_COLONNE})")
        if passi is not None and (not _intero(passi) or not 0 <= passi <= CORSA_MASSIMA):
            raise ErroreConfig(f"{percorso}: corse: colonna {c}: {passi!r} non valido "
                               f"(passi interi da 0 a {CORSA_MASSIMA}, oppure null)")
        corse[c] = passi
    cfg["corse"] = corse

    inverti = dati.get("inverti")
    if inverti is None:
        inverti = []
    if (not isinstance(inverti, list) or
            not all(_intero(c) and 1 <= c <= N_COLONNE for c in inverti)):
        raise ErroreConfig(f"{percorso}: inverti deve essere una lista di colonne, es. [2, 5] "
                           "(oppure [] se nessuna)")
    cfg["inverti"] = sorted(set(inverti))

    for voce, (base, minimo, massimo, solo_interi) in VOCI_MUSEO.items():
        v = dati.get(voce)
        if v is None:
            v = base
        if not (_intero(v) or isinstance(v, float) and not solo_interi) or not minimo <= v <= massimo:
            raise ErroreConfig(f"{percorso}: {voce} deve essere un numero {'intero ' * solo_interi}"
                               f"da {minimo} a {massimo}, non {v!r}")
        cfg[voce] = v
    return cfg


# -- scrittura: una riga alla volta, il resto del file non cambia -------------

def _scrivi(percorso, righe, controllo):
    """Scrive il file (in modo atomico) e verifica il risultato con controllo(cfg).

    Se la verifica fallisce rimette il contenuto di prima e solleva ErroreConfig.
    """
    vecchio = percorso.read_text(encoding="utf-8")
    temporaneo = percorso.with_name(percorso.name + ".tmp")
    temporaneo.write_text("".join(righe), encoding="utf-8")
    os.replace(temporaneo, percorso)
    try:
        cfg = carica(percorso)
        if not controllo(cfg):
            raise ErroreConfig("dopo la modifica il valore letto non e' quello scritto")
    except ErroreConfig as e:
        percorso.write_text(vecchio, encoding="utf-8")
        raise ErroreConfig(f"{percorso} non modificato: {e}") from None
    return cfg


def salva_corsa(colonna, passi, percorso=None):
    """Scrive la corsa di una colonna (passi, o None) nella sua riga del blocco corse."""
    percorso = Path(percorso or PERCORSO)
    colonna = int(colonna)
    if passi is not None:
        passi = int(passi)
        if not 0 <= passi <= CORSA_MASSIMA:
            raise ErroreConfig(f"corsa {passi} fuori dai limiti (0..{CORSA_MASSIMA})")
    righe = percorso.read_text(encoding="utf-8").splitlines(keepends=True)
    inizio = next((i for i, r in enumerate(righe) if re.match(r"corse\s*:", r)), None)
    if inizio is None:
        raise ErroreConfig(f"{percorso}: manca la voce 'corse:'")
    if re.match(r"corse\s*:\s*[^\s#]", righe[inizio]):
        raise ErroreConfig(f"{percorso}: scrivi le corse una per riga sotto 'corse:', "
                           "come nel config.yaml originale")
    valore = "null" if passi is None else str(passi)
    data = datetime.date.today().isoformat()
    nota = "" if passi is None else f"# misurata il {data} con misura_corsa.py"
    trovata = None
    ultima = inizio
    for j in range(inizio + 1, len(righe)):
        r = righe[j]
        if not r.strip() or r.lstrip().startswith("#"):
            continue
        if not r[0].isspace():
            break                    # fine del blocco corse
        ultima = j
        m = re.match(r"(\s+)(\d+)\s*:", r)
        if m and int(m.group(2)) == colonna:
            trovata = j
            break
    rientro = "  "
    if trovata is not None:
        rientro = re.match(r"(\s+)", righe[trovata]).group(1)
    nuova = f"{rientro}{colonna}: {valore}"
    if nota:
        nuova = nuova.ljust(12) + "  " + nota
    nuova += "\n"
    if trovata is not None:
        righe[trovata] = nuova
    else:
        if not righe[ultima].endswith("\n"):
            righe[ultima] += "\n"
        righe.insert(ultima + 1, nuova)
    return _scrivi(percorso, righe, lambda cfg: cfg["corse"][colonna] == passi)


def salva_inverti(colonne, percorso=None):
    """Scrive la lista delle colonne con il verso invertito (riga 'inverti:')."""
    percorso = Path(percorso or PERCORSO)
    colonne = sorted(set(int(c) for c in colonne))
    righe = percorso.read_text(encoding="utf-8").splitlines(keepends=True)
    testo = "inverti: [" + ", ".join(str(c) for c in colonne) + "]"
    for i, r in enumerate(righe):
        m = re.match(r"inverti\s*:([^#]*)(#.*)?$", r.rstrip("\n"))
        if m:
            if not m.group(1).strip():
                raise ErroreConfig(f"{percorso}: scrivi inverti su una riga sola, es. inverti: [2, 5]")
            commento = m.group(2)
            righe[i] = testo + (f"    {commento}" if commento else "") + "\n"
            break
    else:
        if righe and not righe[-1].endswith("\n"):
            righe[-1] += "\n"
        righe.append(testo + "\n")
    return _scrivi(percorso, righe, lambda cfg: cfg["inverti"] == colonne)


# -- collegamento alla Octopus -------------------------------------------------

def applica(oct, cfg):
    """Manda alla Octopus versi (INVERTI) e corse (CORSA) della configurazione.

    Il verso si cambia solo dove e' diverso (cambiarlo annulla l'homing di quella
    colonna). Restituisce {colonna: corsa} letto dalla Octopus.
    """
    dirinv = oct.status()["dirinv"]
    for valore in (0, 1):
        da_cambiare = [c for c in range(1, N_COLONNE + 1)
                       if (c in cfg["inverti"]) == bool(valore) and dirinv[c - 1] != valore]
        if da_cambiare:
            oct.inverti(da_cambiare, valore)
    return oct.imposta_corse(cfg["corse"])


def collega(percorso=None, **opzioni):
    """Apre la Octopus (porta del config.yaml) e le manda versi e corse.

    Le opzioni vanno a Octopus() (log, battito, ...). Restituisce (oct, cfg).
    """
    from octopus import Octopus

    cfg = carica(percorso)
    oct = Octopus(porta=cfg["porta"], **opzioni)
    try:
        applica(oct, cfg)
    except BaseException:
        oct.close()
        raise
    return oct, cfg
