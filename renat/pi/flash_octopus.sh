#!/usr/bin/env bash
# Carica un nuovo firmware sulla Octopus dal Raspberry Pi, senza jumper.
#
# Uso:   ./flash_octopus.sh <firmware.bin>
#
# 1. Se la Octopus risponde sulla seriale, le manda il comando DFU
#    (serve un firmware che lo conosca, da octopus_colonna 1.2 in poi).
# 2. Aspetta che compaia il bootloader DFU (USB 0483:df11).
# 3. Carica il firmware con dfu-util e riavvia la scheda.
#    Se il caricamento si interrompe, resetta la USB e riprova (3 tentativi).
#
# Se dfu-util si interrompe dopo "Erase done", il firmware vecchio e' gia'
# cancellato: NON spegnere la Octopus finche' il caricamento non riesce.
# Finche' resta accesa e' nel bootloader e si puo' ricaricare senza jumper.
# Se non riesce in nessun modo: procedura con i jumper BOOT0 (+ V_BUS dal PC).

set -euo pipefail

BIN="${1:-}"
if [[ -z "$BIN" || ! -f "$BIN" ]]; then
    echo "Uso: $0 <firmware.bin>"
    exit 1
fi

DFU_ID="0483:df11"
TENTATIVI=3

in_dfu() { lsusb -d "$DFU_ID" >/dev/null 2>&1; }
porta_app() { ls /dev/serial/by-id/usb-STMicroelectronics* 2>/dev/null | head -1 || true; }
attendi_dfu() {
    for _ in $(seq 20); do
        if in_dfu; then return 0; fi
        sleep 0.5
    done
    return 1
}
reset_usb() {
    if command -v usbreset >/dev/null 2>&1; then
        sudo usbreset "$DFU_ID" >/dev/null 2>&1 || true
    fi
    sleep 3
}

# Il servizio del museo usa la stessa porta: va fermato prima
if systemctl is-active --quiet tannhauser 2>/dev/null; then
    echo "Fermo il servizio del museo (per riaccenderlo: sudo systemctl start tannhauser)."
    sudo systemctl stop tannhauser
fi

if in_dfu; then
    echo "La Octopus e' gia' in modalita' DFU."
else
    PORTA=$(porta_app)
    if [[ -z "$PORTA" ]]; then
        echo "Octopus non trovata: e' collegata e accesa?"
        exit 1
    fi
    echo "Porta: $PORTA"
    echo "Invio il comando DFU..."
    python3 - "$PORTA" <<'EOF'
import sys, time
import serial
with serial.Serial(sys.argv[1], 115200, timeout=1) as s:
    time.sleep(0.3)
    s.reset_input_buffer()
    s.write(b"DFU\n")
    s.flush()
    risposta = s.readline().decode(errors="replace").strip()
    print("Risposta:", risposta or "(nessuna)")
EOF
fi

riuscito=0
for tentativo in $(seq "$TENTATIVI"); do
    echo "Attendo il bootloader DFU..."
    if ! attendi_dfu; then
        echo "Il bootloader DFU non risponde."
        break
    fi
    echo "Carico $BIN (tentativo $tentativo di $TENTATIVI)..."
    if sudo dfu-util -a 0 -s 0x08000000:leave -D "$BIN"; then
        riuscito=1
        break
    fi
    echo
    echo "!! Caricamento interrotto. Il firmware vecchio potrebbe essere gia' cancellato:"
    echo "!! NON spegnere la Octopus. Resetto la USB e riprovo..."
    reset_usb
done

echo "Attendo il riavvio della scheda..."
for _ in $(seq 10); do
    if [[ -n "$(porta_app)" ]]; then break; fi
    sleep 1
done

if [[ -n "$(porta_app)" ]]; then
    echo "Fatto: la Octopus e' ripartita con il firmware nuovo."
    ls /dev/serial/by-id/
    exit 0
fi
if [[ "$riuscito" -eq 1 ]]; then
    echo "Firmware caricato, ma la porta seriale non e' ancora visibile: ricontrolla tra qualche secondo."
    exit 0
fi

echo
echo "Caricamento NON riuscito. Non spegnere la Octopus e prova cosi':"
echo "  1. stacca e riattacca il cavo USB dal Pi (i 24 V restano accesi);"
echo "  2. controlla con:  lsusb -d $DFU_ID"
echo "  3. rilancia:       $0 $BIN"
echo "Se il bootloader non ricompare: procedura con i jumper BOOT0 + V_BUS dal PC."
exit 1
