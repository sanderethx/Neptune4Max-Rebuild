#!/bin/bash
# CPU do RK3328 em frequência fixa (Neptune 4 Max / Armbian; igual à SK1)
#
# Com o governador ondemand a CPU troca milhares de vezes por hora entre 408 MHz
# (vdd_arm 0,95 V) e 1296 MHz (1,3 V). Na SK1: precaução contra os travamentos de 30/11
# e 06/12 (placa parada, alarme contínuo): fixa em 1008 MHz (sobra para o
# Klipper), a tensão não varia mais. O teste de pânico em 408 MHz reiniciou
# normalmente, então a tensão baixa não foi confirmada como causa.
#
# No boot o armbian-hardware-optimize aplica /etc/default/cpufrequtils (mesmo
# com ENABLE=false) e desfaz qualquer serviço próprio: o ajuste vai nesse arquivo.
#
# Uso (na impressora): sudo bash ~/n4max/system/cpu-fixa.sh [frequência em kHz]
# Desfazer: sudo bash ~/n4max/system/cpu-fixa.sh ondemand
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "rode com sudo"; exit 1; }
C=/sys/devices/system/cpu/cpu0/cpufreq
F=/etc/default/cpufrequtils
[ -f $F ] || { echo "$F não existe"; exit 1; }

if [ "${1:-}" = ondemand ]; then
    GOV=ondemand MIN=408000 MAX=1296000
else
    MIN=${1:-1008000} MAX=$MIN GOV=performance
    grep -qw "$MIN" $C/scaling_available_frequencies || { echo "frequência $MIN não existe"; exit 1; }
fi

# serviço da versão anterior (o Armbian desfazia o ajuste dele no boot)
if [ -f /etc/systemd/system/n4max-cpu.service ]; then
    systemctl disable n4max-cpu
    rm /etc/systemd/system/n4max-cpu.service
    systemctl daemon-reload
fi

sed -i -e "s/^MIN_SPEED=.*/MIN_SPEED=$MIN/" -e "s/^MAX_SPEED=.*/MAX_SPEED=$MAX/" \
    -e "s/^GOVERNOR=.*/GOVERNOR=$GOV/" $F
cat $F

# aplica agora (max antes de min ao subir, min antes de max ao descer)
echo $GOV > $C/scaling_governor
echo $MAX > $C/scaling_max_freq 2>/dev/null || true
echo $MIN > $C/scaling_min_freq
echo $MAX > $C/scaling_max_freq
sleep 1
echo "agora: $(cat $C/scaling_governor) $(cat $C/scaling_cur_freq) kHz, vdd_arm: $(for r in /sys/class/regulator/*; do [ "$(cat $r/name 2>/dev/null)" = vdd_arm ] && cat $r/microvolts; done) uV"
