#!/bin/bash
# Instala o n4max-atualiza-mcus: grava o Klipper nas placas (STM32 e MCU Linux) sozinho
# depois de atualizar o Klipper do host, e a macro ATUALIZAR_PLACAS para pedir na hora.
# O MCU Linux é instalado pelo serviço root n4max-mcu-linux; o mks só pode iniciá-lo
# (regra em /etc/sudoers.d/n4max-mcu-linux, sem senha, só para esse comando).
# Uso (na impressora, sem impressão em andamento): sudo bash ~/n4max/firmware/instalar_servico.sh
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "rode com sudo"; exit 1; }
DIR=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$DIR/.." && pwd)
PD=/home/mks/printer_data
ASVC=$PD/moonraker.asvc

ESTADO=$(curl -s localhost:7125/printer/objects/query?print_stats | grep -o '"state":"[a-z]*"' || true)
case "$ESTADO" in *printing*|*paused*) echo "Impressão em andamento ($ESTADO): rode depois."; exit 1;; esac

python3 -B -c "import ast,sys; ast.parse(open(sys.argv[1]).read())" "$DIR/n4max_atualiza_mcus.py"
install -d -o mks -g mks $PD/atualiza-mcus
install -m 644 -o mks -g mks "$REPO/config/macros/atualiza-placas.cfg" $PD/config/macros/atualiza-placas.cfg

install -m 644 "$DIR/n4max-mcu-linux.service" /etc/systemd/system/n4max-mcu-linux.service
S=$(mktemp)
echo 'mks ALL=(root) NOPASSWD: /usr/bin/systemctl start n4max-mcu-linux.service' > "$S"
visudo -cqf "$S"
install -m 440 -o root -g root "$S" /etc/sudoers.d/n4max-mcu-linux
rm -f "$S"

install -m 644 "$DIR/n4max-atualiza-mcus.service" /etc/systemd/system/n4max-atualiza-mcus.service
systemctl daemon-reload
systemctl enable n4max-atualiza-mcus.service
systemctl restart n4max-atualiza-mcus.service

if [ -f "$ASVC" ] && ! grep -qx n4max-atualiza-mcus "$ASVC"; then
    echo n4max-atualiza-mcus >> "$ASVC"
    chown mks:mks "$ASVC"
    systemctl restart moonraker.service
fi

sync
sleep 2
sudo -u mks sudo -n -l /usr/bin/systemctl start n4max-mcu-linux.service >/dev/null && echo "sudo do MCU Linux: ok"
systemctl --no-pager --lines=5 status n4max-atualiza-mcus.service || true
echo
echo "Falta carregar a macro nova: RESTART no console (ou reinicie a impressora)."
echo "Se as placas estiverem com versão diferente do host, a gravação começa em ~1 min."
