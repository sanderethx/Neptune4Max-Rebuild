#!/bin/bash
# Instala o n4max-retomada (continuar impressão após travamento, erro ou queda de energia).
# Uso (na impressora, sem impressão em andamento): sudo bash ~/n4max/retomada/instalar.sh
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "rode com sudo"; exit 1; }
DIR=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$DIR/.." && pwd)
PD=/home/mks/printer_data
ASVC=$PD/moonraker.asvc

ESTADO=$(curl -s localhost:7125/printer/objects/query?print_stats | grep -o '"state":"[a-z]*"' || true)
case "$ESTADO" in *printing*|*paused*) echo "Impressão em andamento ($ESTADO): rode depois."; exit 1;; esac

python3 -m py_compile "$DIR/n4max_retomada.py"
install -d -o mks -g mks $PD/retomada

# macro CALIBRAR_RETOMADA (malha de referência da mesa inteira)
install -m 644 -o mks -g mks "$REPO/config/macros/retomada.cfg" $PD/config/macros/retomada.cfg

install -m 644 "$DIR/n4max-retomada.service" /etc/systemd/system/n4max-retomada.service
systemctl daemon-reload
systemctl enable n4max-retomada.service
systemctl restart n4max-retomada.service

if [ -f "$ASVC" ] && ! grep -qx n4max-retomada "$ASVC"; then
    echo n4max-retomada >> "$ASVC"
    chown mks:mks "$ASVC"
    systemctl restart moonraker.service
fi

sync
sleep 2
systemctl --no-pager --lines=5 status n4max-retomada.service || true
echo
echo "Falta carregar a macro nova: RESTART no console (ou reinicie a impressora)."
echo "Depois rode uma vez: CALIBRAR_RETOMADA"
