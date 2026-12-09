#!/bin/bash
# Instala o n4max-tela como serviço (cliente aberto da tela TJC em /dev/ttyS1).
# Uso (na impressora): sudo bash ~/n4max/tela/cliente/instalar.sh
set -euo pipefail

DIR=$(cd "$(dirname "$0")" && pwd)
ASVC=/home/mks/printer_data/moonraker.asvc

[ "$(id -u)" -eq 0 ] || { echo "rode com sudo"; exit 1; }
[ -f "$DIR/layout.json" ] || { echo "falta $DIR/layout.json"; exit 1; }

# Pillow no ambiente do Klipper (miniaturas dos G-codes em JPG para a tela)
sudo -u mks /home/mks/klippy-env/bin/pip install -q pillow

install -m 644 "$DIR/n4max-tela.service" /etc/systemd/system/n4max-tela.service
systemctl daemon-reload
systemctl enable n4max-tela.service
systemctl restart n4max-tela.service

# Moonraker: permite reiniciar o serviço pela interface web
if [ -f "$ASVC" ] && ! grep -qx n4max-tela "$ASVC"; then
    echo n4max-tela >> "$ASVC"
    chown mks:mks "$ASVC"
    systemctl restart moonraker.service      # o Moonraker só lê o arquivo ao iniciar
fi

sync
sleep 3
systemctl --no-pager --lines=5 status n4max-tela.service || true
