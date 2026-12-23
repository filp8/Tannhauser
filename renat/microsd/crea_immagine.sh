#!/usr/bin/env bash
# Crea l'immagine della microSD del museo. Si lancia sul PC (Linux).
#
#   ./crea_immagine.sh /dev/sdX ~/microsd      legge la scheda del Pi in un lettore del PC
#   ./crea_immagine.sh copia.img ~/microsd     oppure un'immagine gia' copiata
#
# LA SCHEDA DI PARTENZA VIENE SOLO LETTA. In ~/microsd/ restano:
#   tannhauser.img       l'immagine nuova, da scrivere con Raspberry Pi Imager
#   boot.img, root.img   i pezzi di partenza (si possono cancellare alla fine)
#
# L'immagine nuova ha quattro parti:
#   1  bootfs       avvio del Pi, uguale a prima
#   2  rootfs       il sistema, uguale a prima ma ristretto a 8 GB
#   3  TANNHAUSER   scenografia e video: si apre da Windows, Mac e Linux
#   4  MUSEO_LOG    i log del programma

set -euo pipefail
export PATH="$PATH:/usr/sbin:/sbin"

# Posizioni in MiB. Le prime due iniziano dove iniziano sulla scheda di partenza.
INIZIO_BOOT=8;     LUNGO_BOOT=512
INIZIO_ROOT=520;   LUNGO_ROOT=8192
INIZIO_FILE=8712;  LUNGO_FILE=4096
INIZIO_LOG=12808;  LUNGO_LOG=256
TOTALE=13064

errore() { echo "ERRORE: $*" >&2; exit 1; }
settori() { echo $(($1 * 2048)); }

[[ $# -eq 2 ]] || { sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; exit 1; }
ORIGINE="$1"; CARTELLA="$2"
for p in sfdisk e2image e2fsck resize2fs mkfs.vfat mkfs.ext4 blkid; do
    command -v "$p" >/dev/null || errore "manca $p: sudo apt install e2fsprogs dosfstools fdisk"
done
mkdir -p "$CARTELLA"; cd "$CARTELLA"
[[ "$ORIGINE" == /* ]] || ORIGINE="$OLDPWD/$ORIGINE"

inizio_di() { sfdisk_ -d "$ORIGINE" | awk -v n="$1" '/start=/ {if (++k == n) {match($0, /start= *[0-9]+/); v = substr($0, RSTART, RLENGTH); gsub(/[^0-9]/, "", v); print v}}'; }

if [[ -b "$ORIGINE" ]]; then
    [[ "$(lsblk -dno TYPE "$ORIGINE")" == disk ]] || errore "$ORIGINE e' una partizione: serve la scheda intera, es. /dev/sdb"
    etichette="$(lsblk -no LABEL "$ORIGINE" | xargs)"
    [[ "$etichette" == "bootfs rootfs" ]] || errore "$ORIGINE non sembra la scheda del Pi (trovo: '${etichette:-niente}')"
    if lsblk -no MOUNTPOINTS "$ORIGINE" | grep -qxE "/|/home|/boot|/boot/efi"; then errore "$ORIGINE e' il disco di questo PC"; fi
    echo "Leggo $ORIGINE ($(lsblk -dno SIZE,MODEL "$ORIGINE" | xargs)). Serve la password del PC per leggere la scheda."
    sfdisk_() { sudo sfdisk "$@"; }
    prefisso="$ORIGINE"; [[ "$ORIGINE" =~ [0-9]$ ]] && prefisso="${ORIGINE}p"
    for n in 1 2; do
        while read -r punto; do
            if [[ -n "$punto" ]]; then sudo umount "$punto"; fi
        done < <(lsblk -no MOUNTPOINTS "$prefisso$n")
    done
    sudo dd if="${prefisso}1" of=boot.img bs=4M status=none
    sudo rm -f root.img
    sudo e2image -ra -p "${prefisso}2" root.img
    sudo chown "$(id -u):$(id -g)" boot.img root.img
elif [[ -f "$ORIGINE" ]]; then
    sfdisk_() { sfdisk "$@"; }
    echo "Leggo l'immagine $ORIGINE"
    dd if="$ORIGINE" of=boot.img bs=1M skip="$INIZIO_BOOT" count="$LUNGO_BOOT" status=none
    rm -f root.img
    e2image -ra -o $(($(inizio_di 2) * 512)) "$ORIGINE" root.img
else
    errore "$ORIGINE non esiste"
fi
[[ "$(inizio_di 1)" == "$(settori $INIZIO_BOOT)" && "$(inizio_di 2)" == "$(settori $INIZIO_ROOT)" ]] ||
    errore "le partizioni non sono dove mi aspettavo: questa non e' la scheda del plastico"
# Il Pi trova le sue partizioni con questo numero (PARTUUID): deve restare lo stesso
IDENTITA="$(sfdisk_ --disk-id "$ORIGINE")"
[[ "$IDENTITA" =~ ^0x[0-9a-fA-F]{8}$ ]] || errore "identita' della scheda non valida: $IDENTITA"

echo "Restringo il sistema a $((LUNGO_ROOT / 1024)) GB (sulla copia)"
esito=0; e2fsck -fy root.img >controllo.txt 2>&1 || esito=$?
[[ $esito -lt 4 ]] || errore "il sistema copiato e' danneggiato: guarda $CARTELLA/controllo.txt"
resize2fs root.img "${LUNGO_ROOT}M" >>controllo.txt 2>&1 || errore "non riesco a restringere: guarda $CARTELLA/controllo.txt"
truncate -s "${LUNGO_ROOT}M" root.img

echo "Costruisco tannhauser.img"
rm -f tannhauser.img; truncate -s "${TOTALE}M" tannhauser.img
sfdisk -q tannhauser.img <<EOF
label: dos
label-id: $IDENTITA
start=$(settori $INIZIO_BOOT), size=$(settori $LUNGO_BOOT), type=c
start=$(settori $INIZIO_ROOT), size=$(settori $LUNGO_ROOT), type=83
start=$(settori $INIZIO_FILE), size=$(settori $LUNGO_FILE), type=c
start=$(settori $INIZIO_LOG), size=$(settori $LUNGO_LOG), type=83
EOF
dd if=boot.img of=tannhauser.img bs=1M seek="$INIZIO_BOOT" conv=notrunc,sparse status=none
dd if=root.img of=tannhauser.img bs=1M seek="$INIZIO_ROOT" conv=notrunc,sparse status=none
mkfs.vfat -F 32 -n TANNHAUSER -h "$(settori $INIZIO_FILE)" --offset "$(settori $INIZIO_FILE)" \
    tannhauser.img $((LUNGO_FILE * 1024)) >>controllo.txt 2>&1
mkfs.ext4 -q -F -L MUSEO_LOG -E "offset=$((INIZIO_LOG * 1048576))" tannhauser.img "${LUNGO_LOG}M"

echo "Controllo"
sfdisk -q --verify tannhauser.img >/dev/null || errore "tabella delle partizioni sbagliata"
cmp -n $((LUNGO_BOOT * 1048576)) -i 0:$((INIZIO_BOOT * 1048576)) boot.img tannhauser.img || errore "l'avvio copiato e' diverso"
for coppia in "$INIZIO_ROOT rootfs" "$INIZIO_LOG MUSEO_LOG"; do
    read -r inizio nome <<<"$coppia"
    e2fsck -fn "tannhauser.img?offset=$((inizio * 1048576))" >>controllo.txt 2>&1 || errore "$nome ha problemi: guarda $CARTELLA/controllo.txt"
done
for coppia in "$INIZIO_BOOT bootfs" "$INIZIO_ROOT rootfs" "$INIZIO_FILE TANNHAUSER" "$INIZIO_LOG MUSEO_LOG"; do
    read -r inizio nome <<<"$coppia"
    trovato="$(blkid -p --offset $((inizio * 1048576)) -s LABEL -o value tannhauser.img || true)"
    [[ "$trovato" == "$nome" ]] || errore "mi aspettavo $nome, trovo '$trovato'"
done
[[ "$(sfdisk --disk-id tannhauser.img)" == "$IDENTITA" ]] || errore "identita' della scheda cambiata"

echo
echo "Pronta: $CARTELLA/tannhauser.img ($((TOTALE / 1024)) GB, ne occupa $(du -h tannhauser.img | cut -f1) sul PC)"
echo "Scrivila su una microSD da almeno 16 GB con Raspberry Pi Imager:"
echo "  sistema operativo -> Usa immagine personalizzata -> tannhauser.img"
echo "  se chiede di personalizzare le impostazioni: NO"
