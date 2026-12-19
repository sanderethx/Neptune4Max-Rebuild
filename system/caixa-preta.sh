#!/bin/bash
# Instala a caixa-preta (system/caixa_preta.py): estado do sistema a cada 10 s em
# ~/printer_data/logs/caixa-preta.log, para diagnosticar travamentos da placa.
# Uso (na impressora): sudo bash ~/n4max/system/caixa-preta.sh
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "rode com sudo"; exit 1; }
DIR=$(cd "$(dirname "$0")" && pwd)
python3 -m py_compile "$DIR/caixa_preta.py"
install -m 644 "$DIR/caixa-preta.service" /etc/systemd/system/caixa-preta.service
systemctl daemon-reload
systemctl enable --now caixa-preta.service
systemctl restart caixa-preta.service
sleep 2
tail -n 2 /home/mks/printer_data/logs/caixa-preta.log
