#!/usr/bin/env bash
# Da lanciare sul Pi una volta sola, dopo il primo avvio dalla microSD nuova
# (quella creata con renat/microsd/crea_immagine.sh). Senza sudo.
#
# 1. collega la cartella TANNHAUSER in /spettacolo, in sola lettura
# 2. ci mette uno spettacolo di prova, l'editor e le istruzioni, se e' vuota
# 3. mette i log nella loro parte della scheda, in /var/log/museo
# 4. installa l'avvio automatico con quello spettacolo
#
# Non muove niente: il plastico parte al prossimo avvio.

set -euo pipefail

CARTELLA="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FSTAB="${FSTAB:-/etc/fstab}"
ETICHETTE="${ETICHETTE:-/dev/disk/by-label}"
SPETTACOLO="${SPETTACOLO:-/spettacolo}"
LOG="${LOG_MUSEO:-/var/log/museo}"
VIDEO_DI_PROVA="${VIDEO_DI_PROVA:-$HOME/test_audio_sync.mp4}"

if [[ "$(id -u)" -eq 0 ]]; then
    echo "Lancialo senza sudo: la password la chiede lui quando serve."
    exit 1
fi
for nome in TANNHAUSER MUSEO_LOG; do
    if [[ ! -e "$ETICHETTE/$nome" ]]; then
        echo "Questa microSD non ha la parte $nome: va creata con crea_immagine.sh."
        exit 1
    fi
done

[[ -f "$FSTAB.prima_del_museo" ]] || sudo cp "$FSTAB" "$FSTAB.prima_del_museo"
aggiungi() {        # nome, riga
    grep -q "^LABEL=$1[[:space:]]" "$FSTAB" || printf '%s\n' "$2" | sudo tee -a "$FSTAB" >/dev/null
}
aggiungi TANNHAUSER "LABEL=TANNHAUSER $SPETTACOLO vfat ro,nofail,x-systemd.device-timeout=10s,uid=$(id -u),gid=$(id -g),umask=022,utf8 0 0"
aggiungi MUSEO_LOG "LABEL=MUSEO_LOG $LOG ext4 defaults,noatime,nofail,x-systemd.device-timeout=10s 0 2"
sudo mkdir -p "$SPETTACOLO" "$LOG"
sudo systemctl daemon-reload
sudo mount -a
sudo chown "$(id -u):$(id -g)" "$LOG"

if [[ ! -e "$SPETTACOLO/spettacolo.yaml" ]]; then
    echo "Metto uno spettacolo di prova in $SPETTACOLO"
    if [[ ! -f "$VIDEO_DI_PROVA" ]]; then
        echo "Manca il video di prova $VIDEO_DI_PROVA"
        exit 1
    fi
    sudo mount -o remount,rw "$SPETTACOLO"
    mkdir -p "$SPETTACOLO/media"
    cp "$CARTELLA"/media/*.png "$SPETTACOLO/media/"
    cp "$VIDEO_DI_PROVA" "$SPETTACOLO/media/prova.mp4"
    # Windows vuole gli a capo con il ritorno carrello
    sed 's/$/\r/' "$CARTELLA/LEGGIMI.txt" > "$SPETTACOLO/LEGGIMI.txt"
    if [[ -f "$CARTELLA/editor_coreografia.html" ]]; then cp "$CARTELLA/editor_coreografia.html" "$SPETTACOLO/"; fi
    sed -e 's|^  video: .*|  video: media/prova.mp4|' -e '1,3d' "$CARTELLA/prova_museo.yaml" > "$SPETTACOLO/spettacolo.yaml"
    sync
    sudo mount -o remount,ro "$SPETTACOLO"
fi

CARTELLA_LOG="$LOG" "$CARTELLA/installa_servizio.sh" "$SPETTACOLO/spettacolo.yaml"
echo
echo "La cartella TANNHAUSER e' pronta. Quando tutto e' collaudato: ./protezione.sh attiva"
