#!/usr/bin/env python3
"""Disegna le schermate del plastico (1920x1080) in renat/pi/media:

attesa.png          invita a premere il pulsante ("riposo: immagine" in spettacolo.yaml)
manutenzione.png    la mostra museo.py quando c'e' un guasto

    python3 crea_schermate.py
    python3 crea_schermate.py --contatto "Nome, 000 0000000"    # chi chiamare per un guasto

Si lancia sul PC. Servono python3-pil e i caratteri Noto (fonts-noto-core,
fonts-noto-extra).
"""

import argparse
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

MEDIA = Path(__file__).resolve().parents[1] / "renat" / "pi" / "media"
L, A = 1920, 1080
MARGINE = 140               # i televisori possono tagliare i bordi
FINE = 4                    # le colonne si disegnano 4 volte piu' grandi, per avere bordi lisci

# Gli stessi colori dell'editor, tema scuro
SFONDO, INCHIOSTRO, CHIARO = "#121011", "#f1eded", "#c3bbbd"
LINEA, GUIDA, ACCENTO, LUCE = "#2e292b", "#463f42", "#e8687c", "#f0b429"

CORSE = (147, 146, 148, 148, 198, 197)          # mm: le sei colonne del plastico
A_META = (0.62, 0.30, 0.78, 0.46, 0.70, 0.38)   # carrelli fermi durante un guasto
A_RIPOSO = tuple(8 / corsa for corsa in CORSE)  # carrelli in basso, tutti alla stessa altezza


def carattere(nome, stile, corpo):
    trovato = subprocess.run(["fc-match", "-f", "%{family}|%{file}", f"{nome}:style={stile}"],
                             capture_output=True, text=True, check=True).stdout
    famiglia, file = trovato.split("|")
    if nome not in famiglia:
        raise SystemExit(f"Manca il carattere {nome}: sudo apt install fonts-noto-core fonts-noto-extra")
    return ImageFont.truetype(file, corpo)


def a_capo(testo, font, larghezza):
    righe = [""]
    for parola in testo.split():
        prova = f"{righe[-1]} {parola}".strip()
        if font.getlength(prova) <= larghezza:
            righe[-1] = prova
        else:
            righe.append(parola)
    return "\n".join(righe)


def colonne(base, scala, altezze):
    """Il plastico: sei guide lunghe come le colonne vere, ognuna con il suo carrello."""
    immagine = Image.new("RGB", (L * FINE, A * FINE), SFONDO)
    d = ImageDraw.Draw(immagine)

    def rettangolo(x0, y0, x1, y1, raggio, colore):
        d.rounded_rectangle([v * FINE for v in (x0, y0, x1, y1)], raggio * FINE, fill=colore)

    passo = 96
    inizio = L - MARGINE - passo * 5 - 22
    for i, (corsa, dove) in enumerate(zip(CORSE, altezze)):
        x, alto = inizio + passo * i, corsa * scala
        rettangolo(x - 5, base - alto, x + 5, base, 5, GUIDA)
        y = base - alto * dove
        rettangolo(x - 22, y - 22, x + 22, y + 22, 9, ACCENTO)
    return immagine.resize((L, A), Image.Resampling.LANCZOS)


def pulsante_acceso(immagine, x, y, raggio):
    """Il pulsante con la sua luce, che in attesa respira davvero."""
    lato = raggio * 5
    alone = Image.new("L", (lato * 2, lato * 2))
    ImageDraw.Draw(alone).ellipse([lato - raggio * 1.25, lato - raggio * 1.25,
                                   lato + raggio * 1.25, lato + raggio * 1.25], fill=150)
    alone = alone.filter(ImageFilter.GaussianBlur(raggio * 0.75))
    immagine.paste(LUCE, (x - lato, y - lato), alone)

    centro = raggio * FINE
    for quota, colore in ((1, "#2a2113"), (0.74, LUCE)):        # la ghiera, poi la parte luminosa
        r = centro * quota
        disco = Image.new("L", (centro * 2, centro * 2))
        ImageDraw.Draw(disco).ellipse([centro - r, centro - r, centro + r, centro + r], fill=255)
        immagine.paste(colore, (x - raggio, y - raggio),
                       disco.resize((raggio * 2, raggio * 2), Image.Resampling.LANCZOS))


def attesa():
    # "quando si accende": la stessa immagine resta anche nella pausa, a pulsante spento
    immagine = colonne(base=900, scala=3.4, altezze=A_RIPOSO)
    d = ImageDraw.Draw(immagine)
    titolo = carattere("Noto Serif Display", "SemiBold", 184)
    invito = carattere("Noto Serif Display", "SemiBold", 76)
    sotto = carattere("Noto Sans", "Regular", 44)

    d.text((MARGINE - 8, 322), "Tannhäuser", font=titolo, fill=INCHIOSTRO, anchor="ls")
    raggio = 74
    pulsante_acceso(immagine, MARGINE + raggio, 706, raggio)
    x = MARGINE + raggio * 2 + 64
    d.text((x, 684), "Premi il pulsante", font=invito, fill=INCHIOSTRO, anchor="ls")
    d.text((x, 778), "quando si accende", font=invito, fill=INCHIOSTRO, anchor="ls")
    d.text((x, 872), "Press the button when it lights up", font=sotto, fill=CHIARO, anchor="ls")
    return immagine


def manutenzione(contatto=None):
    immagine = colonne(base=692, scala=2.45, altezze=A_META)
    d = ImageDraw.Draw(immagine)
    marchio = carattere("Noto Serif Display", "SemiBold", 54)
    titolo = carattere("Noto Serif Display", "SemiBold", 168)
    sotto = carattere("Noto Sans", "Regular", 52)
    etichetta = carattere("Noto Sans", "SemiBold", 28)
    nota = carattere("Noto Sans", "Regular", 36)

    d.text((MARGINE, 120), "Tannhäuser", font=marchio, fill=CHIARO, anchor="ls")
    d.text((MARGINE - 6, 386), "Torniamo", font=titolo, fill=INCHIOSTRO, anchor="ls")
    d.text((MARGINE - 6, 566), "tra poco", font=titolo, fill=INCHIOSTRO, anchor="ls")
    d.text((MARGINE, 692), "We’ll be right back", font=sotto, fill=CHIARO, anchor="ls")

    d.rectangle((MARGINE, 800, L - MARGINE, 801), fill=LINEA)
    d.text((MARGINE, 858), "PER IL PERSONALE", font=etichetta, fill=ACCENTO, anchor="ls")
    testo = ("Se questa schermata resta per più di 5 minuti, spegnere il plastico, aspettare "
             "10 secondi e riaccenderlo. Se succede di nuovo, annotare l’ora e chiamare "
             + (contatto or "il riferimento tecnico") + ".")
    d.multiline_text((MARGINE, 884), a_capo(testo, nota, L - 2 * MARGINE), font=nota,
                     fill=CHIARO, spacing=16)
    return immagine


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--contatto", help="chi chiamare, al posto di 'il riferimento tecnico'")
    args = parser.parse_args()
    MEDIA.mkdir(parents=True, exist_ok=True)
    for nome, immagine in (("attesa.png", attesa()), ("manutenzione.png", manutenzione(args.contatto))):
        immagine.save(MEDIA / nome, optimize=True)
        print(f"Scritta {MEDIA / nome}")


if __name__ == "__main__":
    main()
