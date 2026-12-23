#!/usr/bin/env bash
# Fa partire museo.py all'accensione del Raspberry Pi. Da lanciare sul Pi, senza sudo.
#
# Uso:   ./installa_servizio.sh                                 spettacolo.yaml, video e pulsante
#        ./installa_servizio.sh prima_prova.yaml --senza-video  con altri argomenti di museo.py
#        ./installa_servizio.sh --mostra [argomenti]            mostra il file senza installare
#        ./installa_servizio.sh --togli                         torna tutto come prima
#
# Scrive due file:
#   /etc/systemd/system/tannhauser.service        il servizio
#   /etc/systemd/system.conf.d/tannhauser.conf    riavvia il Pi se si blocca del tutto
# e, se si risponde di si', nasconde il testo di avvio del Pi: cambia
# /boot/firmware/cmdline.txt e tiene l'originale in cmdline.txt.prima_del_museo
#
# Il servizio parte al prossimo avvio: qui non si muove niente.

set -euo pipefail

CARTELLA="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVIZIO=/etc/systemd/system/tannhauser.service
BLOCCO=/etc/systemd/system.conf.d/tannhauser.conf
CMDLINE="${CMDLINE:-/boot/firmware/cmdline.txt}"
# I log vanno nella loro parte della microSD, se c'e' (prepara_scheda.sh)
if [[ -z "${CARTELLA_LOG:-}" ]]; then
    if mountpoint -q /var/log/museo 2>/dev/null; then CARTELLA_LOG=/var/log/museo; else CARTELLA_LOG="$CARTELLA/log"; fi
fi
ORIGINALE="$CMDLINE.prima_del_museo"

file_del_servizio() {
    local gruppi="" g
    for g in video render audio dialout gpio input; do      # schermo, cassa, USB, pulsante
        if getent group "$g" >/dev/null; then gruppi="$gruppi $g"; fi
    done
    cat <<EOF
[Unit]
Description=Plastico Tannhauser
# Lo schermo e' del plastico: niente richiesta di login
Conflicts=getty@tty1.service
After=getty@tty1.service spettacolo.mount var-log-museo.mount
# Dopo 4 uscite impreviste in 10 minuti smette di riprovare
StartLimitIntervalSec=600
StartLimitBurst=4

[Service]
Type=notify
User=$(id -un)
SupplementaryGroups=${gruppi# }
WorkingDirectory=$CARTELLA
ExecStart=/usr/bin/python3 -B $CARTELLA/museo.py --log $CARTELLA_LOG${*:+ $*}
Restart=always
RestartSec=5
# Se il programma tace per 60 s si e' bloccato: riavvio
WatchdogSec=60
# Allo spegnimento avvisa solo museo.py, che ferma le colonne e poi chiude mpv
KillMode=mixed
TimeoutStopSec=15
StandardInput=tty
TTYPath=/dev/tty1
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF
}

# cmdline.txt e' una riga sola e il Pi non si avvia se e' sbagliata: la si cambia
# solo se e' come la aspettiamo, e sempre tenendo l'originale.
nascondi_testo_di_avvio() {
    local riga nuova parola
    [[ -f "$CMDLINE" ]] || return 0
    riga="$(tr -d '\r' < "$CMDLINE")"
    if [[ "$riga" == *$'\n'* || "$riga" != *"root="* || "$riga" != *"console=tty"* ]]; then
        echo "$CMDLINE non e' come mi aspettavo: non lo tocco, il testo di avvio resta visibile."
        return 0
    fi
    nuova="${riga/console=tty1/console=tty3}"
    for parola in quiet loglevel=3 vt.global_cursor_default=0 logo.nologo; do
        [[ " $nuova " == *" $parola "* ]] || nuova="$nuova $parola"
    done
    if [[ "$nuova" == "$riga" ]]; then
        echo "Il testo di avvio e' gia' nascosto."
        return 0
    fi
    echo
    echo "Nascondo il testo che il Pi scrive sullo schermo mentre si avvia?"
    echo "Cambia $CMDLINE (l'originale resta in $(basename "$ORIGINALE"))."
    local risposta=n
    read -r -p "[s/N] " risposta || true
    if [[ "$risposta" != [sS]* ]]; then
        echo "Lo lascio visibile."
        return 0
    fi
    [[ -f "$ORIGINALE" ]] || sudo cp "$CMDLINE" "$ORIGINALE"
    printf '%s\n' "$nuova" | sudo tee "$CMDLINE.nuovo" >/dev/null
    if [[ "$(cat "$CMDLINE.nuovo")" != "$nuova" ]]; then
        echo "Scrittura non riuscita: $CMDLINE e' rimasto com'era."
        return 0
    fi
    sudo mv "$CMDLINE.nuovo" "$CMDLINE"
    sync
    echo "Fatto: dal prossimo avvio lo schermo resta nero finche' non parte il plastico."
}

if [[ "${1:-}" == "--mostra" ]]; then
    shift
    file_del_servizio "$@"
    exit 0
fi

if [[ "$(id -u)" -eq 0 ]]; then
    echo "Lancialo senza sudo: la password la chiede lui quando serve."
    exit 1
fi

if [[ "${1:-}" == "--togli" ]]; then
    sudo systemctl disable --now tannhauser || true
    sudo rm -f "$SERVIZIO" "$BLOCCO"
    if [[ -f "$ORIGINALE" ]]; then sudo mv "$ORIGINALE" "$CMDLINE"; fi
    sudo systemctl daemon-reload
    echo "Tolto. Dal prossimo avvio torna la richiesta di login sullo schermo."
    exit 0
fi

spettacolo="$CARTELLA/spettacolo.yaml"
senza_video=no
tastiera=no
for a in "$@"; do
    case "$a" in
        --senza-video) senza_video=si ;;
        --tastiera) tastiera=si ;;
        -*) echo "Opzione sconosciuta: $a"; exit 1 ;;
        *[[:space:]]*) echo "Il nome del file non puo' contenere spazi: $a"; exit 1 ;;
        *) spettacolo="$a" ;;
    esac
done
if [[ "$tastiera" == si ]]; then
    echo "--tastiera non serve in un servizio: nessuno puo' premere Invio."
    exit 1
fi

manca=""
/usr/bin/python3 -c "import serial" 2>/dev/null || manca="$manca python3-serial"
/usr/bin/python3 -c "import yaml" 2>/dev/null || manca="$manca python3-yaml"
/usr/bin/python3 -c "import gpiozero, lgpio" 2>/dev/null || manca="$manca python3-gpiozero python3-lgpio"
if [[ "$senza_video" == no ]] && ! command -v mpv >/dev/null; then manca="$manca mpv"; fi
if [[ -n "$manca" ]]; then
    echo "Prima installa quello che manca:"
    echo "  sudo apt install -y$manca"
    exit 1
fi

cd "$CARTELLA"
echo "Controllo $spettacolo"
/usr/bin/python3 -B timeline.py "$spettacolo" || exit 1

file_del_servizio "$@" | sudo tee "$SERVIZIO" >/dev/null
sudo mkdir -p "$(dirname "$BLOCCO")"
printf '# Plastico Tannhauser: se il Pi si blocca del tutto si riavvia da solo\n[Manager]\nRuntimeWatchdogSec=15\n' |
    sudo tee "$BLOCCO" >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable tannhauser
nascondi_testo_di_avvio

echo
echo "Fatto: dal prossimo avvio il plastico parte da solo."
echo "ATTENZIONE: all'accensione tutte le colonne fanno l'homing, senza chiedere conferma."
echo "  Avviarlo adesso:      sudo systemctl start tannhauser"
echo "  Fermarlo:             sudo systemctl stop tannhauser"
echo "  Vedere cosa fa:       systemctl status tannhauser"
echo "  Leggere il log:       tail -f $CARTELLA_LOG/museo.log"
echo "  Togliere l'avvio:     $CARTELLA/installa_servizio.sh --togli"
