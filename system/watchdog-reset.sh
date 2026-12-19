#!/bin/bash
# Instala o ajuste do reset do watchdog (system/watchdog_reset.py) em todo boot.
# Uso (na impressora): sudo bash ~/n4max/system/watchdog-reset.sh
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "rode com sudo"; exit 1; }
DIR=$(cd "$(dirname "$0")" && pwd)
python3 -m py_compile "$DIR/watchdog_reset.py"
install -m 644 "$DIR/watchdog-reset.service" /etc/systemd/system/watchdog-reset.service
systemctl daemon-reload
systemctl enable watchdog-reset.service
systemctl restart watchdog-reset.service
journalctl -u watchdog-reset.service -b --no-pager -o cat | tail -n 2
python3 "$DIR/watchdog_reset.py" --ler
