#!/bin/bash
# Testa se o watchdog de hardware do RK3328 reinicia a placa quando o sistema trava.
#
# Provoca um pânico do kernel com o reinício automático do kernel DESLIGADO
# (kernel.panic=0): a placa fica parada e só volta se o watchdog (30 s, alimentado
# pelo systemd) a reiniciar. Resultado esperado: a placa volta sozinha em ~1 min.
# Se não voltar em 3 min, o watchdog NÃO funciona: desligue e ligue na chave.
#
# Uso (na impressora, parada): sudo bash ~/n4max/system/teste-watchdog.sh
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "rode com sudo"; exit 1; }
ESTADO=$(curl -s localhost:7125/printer/objects/query?print_stats | grep -o '"state":"[a-z]*"' || true)
case "$ESTADO" in *printing*|*paused*) echo "Impressão em andamento ($ESTADO): não testar agora."; exit 1;; esac
[ "$(cat /sys/class/watchdog/watchdog0/state 2>/dev/null)" = active ] || { echo "watchdog não está ativo"; exit 1; }

date '+%F %T' > /home/mks/printer_data/logs/teste-watchdog.txt
echo "Pânico às $(date '+%T'): aguarde a placa voltar sozinha (até ~1 min)."
sync; sync
sysctl -q kernel.panic=0          # só nesta sessão; o padrão (10) volta no próximo boot
echo 1 > /proc/sys/kernel/sysrq
sleep 1
echo c > /proc/sysrq-trigger
