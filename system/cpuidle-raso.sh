#!/bin/bash
# Desliga o estado de repouso profundo da CPU (cpuidle "cpu-sleep") em todo boot.
# Teste contra os travamentos do host RK3328. A CPU continua usando o WFI (repouso leve).
# Uso (na impressora): sudo bash ~/n4max/system/cpuidle-raso.sh
# Desfazer:            sudo bash ~/n4max/system/cpuidle-raso.sh --desfazer
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "rode com sudo"; exit 1; }
DIR=$(cd "$(dirname "$0")" && pwd)
if [ "${1:-}" = "--desfazer" ]; then
    systemctl disable --now cpuidle-raso.service || true
    rm -f /etc/systemd/system/cpuidle-raso.service
    systemctl daemon-reload
else
    install -m 644 "$DIR/cpuidle-raso.service" /etc/systemd/system/cpuidle-raso.service
    systemctl daemon-reload
    systemctl enable cpuidle-raso.service
    systemctl restart cpuidle-raso.service
fi
for s in /sys/devices/system/cpu/cpu*/cpuidle/state1; do
    echo "$(basename "$(dirname "$(dirname "$s")")"): $(cat "$s/name") desligado=$(cat "$s/disable")"
done
