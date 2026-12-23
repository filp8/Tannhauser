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
#
# Il servizio parte al prossimo avvio: qui non si muove niente.

set -euo pipefail

CARTELLA="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVIZIO=/etc/systemd/system/tannhauser.service
BLOCCO=/etc/systemd/system.conf.d/tannhauser.conf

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
After=getty@tty1.service
# Dopo 4 uscite impreviste in 10 minuti smette di riprovare
StartLimitIntervalSec=600
StartLimitBurst=4

[Service]
Type=notify
User=$(id -un)
SupplementaryGroups=${gruppi# }
WorkingDirectory=$CARTELLA
ExecStart=/usr/bin/python3 -B $CARTELLA/museo.py --log $CARTELLA/log${*:+ $*}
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

echo
echo "Fatto: dal prossimo avvio il plastico parte da solo."
echo "ATTENZIONE: all'accensione tutte le colonne fanno l'homing, senza chiedere conferma."
echo "  Avviarlo adesso:      sudo systemctl start tannhauser"
echo "  Fermarlo:             sudo systemctl stop tannhauser"
echo "  Vedere cosa fa:       systemctl status tannhauser"
echo "  Leggere il log:       tail -f $CARTELLA/log/museo.log"
echo "  Togliere l'avvio:     $CARTELLA/installa_servizio.sh --togli"
