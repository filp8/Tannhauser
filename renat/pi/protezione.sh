#!/usr/bin/env bash
# Protegge il sistema dalla corrente tolta di colpo: la microSD diventa di sola
# lettura e le modifiche restano in memoria, quindi spariscono allo spegnimento.
# I log e la cartella TANNHAUSER hanno la loro parte della scheda e non cambiano.
#
#   ./protezione.sh stato
#   ./protezione.sh attiva      serve internet la prima volta
#   ./protezione.sh togli       per cambiare qualcosa nel sistema
#
# attiva e togli valgono dal riavvio successivo. Senza sudo.

set -euo pipefail

CMDLINE="${CMDLINE:-/boot/firmware/cmdline.txt}"
FSTAB="${FSTAB:-/etc/fstab}"
SWAP="${SWAP:-/etc/rpi/swap.conf.d}"
PARAMETRO="overlayroot=tmpfs:recurse=0"

protetto_adesso() { [[ "${RADICE:-$(findmnt -no FSTYPE /)}" == overlay ]]; }
richiesto() { grep -q "overlayroot=tmpfs" "$CMDLINE"; }

# cmdline.txt e' una riga sola e il Pi non si avvia se e' sbagliata
scrivi_avvio() {
    local nuova="$1"
    [[ "$nuova" == *"root=PARTUUID="* && "$nuova" != *$'\n'* ]] || { echo "Riga di avvio non valida: non cambio niente."; exit 1; }
    printf '%s\n' "$nuova" | sudo tee "$CMDLINE.nuovo" >/dev/null
    [[ "$(cat "$CMDLINE.nuovo")" == "$nuova" ]] || { echo "Scrittura non riuscita: non cambio niente."; exit 1; }
    sudo mv "$CMDLINE.nuovo" "$CMDLINE"
    sync
}

case "${1:-stato}" in
stato)
    if protetto_adesso; then echo "Adesso: PROTETTO"; else echo "Adesso: non protetto"; fi
    if richiesto; then echo "Dal prossimo avvio: PROTETTO"; else echo "Dal prossimo avvio: non protetto"; fi
    ;;
attiva)
    if richiesto; then echo "La protezione e' gia' attiva."; exit 0; fi
    dpkg-query -W -f '${Status}' overlayroot 2>/dev/null | grep -q "ok installed" || sudo apt-get install -y overlayroot
    # Lo scambio su file riempirebbe la memoria: resta solo quello compresso in RAM
    sudo mkdir -p "$SWAP"
    printf '[Main]\nMechanism=zram\n' | sudo tee "$SWAP/90-museo.conf" >/dev/null
    # Al museo non c'e' rete: questi lavori non servono e scrivono sulla scheda
    sudo systemctl disable apt-daily.timer apt-daily-upgrade.timer man-db.timer fstrim.timer || true
    sudo sed -i -E '/\/boot\/firmware[[:space:]]/ s/([[:space:]])defaults([[:space:],])/\1defaults,ro\2/' "$FSTAB"
    scrivi_avvio "$(tr -d '\r\n' < "$CMDLINE") $PARAMETRO"
    echo "Fatto. Riavvia: sudo reboot"
    ;;
togli)
    if ! richiesto; then echo "La protezione non e' attiva."; exit 0; fi
    riga="$(tr -d '\r\n' < "$CMDLINE")"
    if protetto_adesso; then sudo mount -o remount,rw "$(dirname "$CMDLINE")"; fi
    scrivi_avvio "${riga/ $PARAMETRO/}"
    if protetto_adesso; then
        sudo overlayroot-chroot sed -i 's/defaults,ro/defaults/' "$FSTAB"
    else
        sudo sed -i 's/defaults,ro/defaults/' "$FSTAB"
    fi
    echo "Fatto. Riavvia: sudo reboot"
    ;;
*)
    sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
