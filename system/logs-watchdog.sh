#!/bin/bash
# Registros persistentes e watchdog do sistema (N4MAX / Armbian)
#
# 1. Desliga o armbian-ramlog: por padrão o Armbian guarda /var/log (inclusive o
#    journal) em RAM e só copia para o eMMC uma vez por dia; num travamento os
#    registros somem.
# 2. Journal persistente no eMMC (/var/log/journal, até 50 MB, gravado a cada
#    30 s). O harden.sh antigo deixava Storage=volatile: em 27/10 a placa travou
#    imprimindo e o journal do boot travado se perdeu ao desligar.
# 3. Pânico em travamento do kernel (soft/hard lockup, oops): o kernel reinicia a
#    placa em 10 s e o motivo fica no journal do boot anterior (journalctl -b -1).
# 4. Liga o watchdog de hardware do RK3328 (Synopsys DesignWare, /dev/watchdog):
#    se o sistema travar, o systemd deixa de "alimentar" o watchdog e a placa
#    reinicia sozinha em ~30 s, em vez de ficar parada até desligar na chave.
#
# Uso (na impressora): sudo bash ~/n4max/system/logs-watchdog.sh && sudo reboot
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "rode com sudo"; exit 1; }

if [ -f /etc/default/armbian-ramlog ]; then
    sed -i 's/^ENABLED=true/ENABLED=false/' /etc/default/armbian-ramlog
    grep '^ENABLED' /etc/default/armbian-ramlog
fi

# Sem o ramlog, /var/log passa a ser a pasta do eMMC, que não tem as subpastas
# criadas na RAM durante a instalação: o nginx não subia ("/var/log/nginx/
# error.log: No such file"). O tmpfiles recria no boot.
cat > /etc/tmpfiles.d/n4max-logs.conf <<'EOF'
d /var/log/nginx 0755 www-data adm -
EOF
systemd-tmpfiles --create /etc/tmpfiles.d/n4max-logs.conf

install -d /etc/systemd/journald.conf.d /var/log/journal
cat > /etc/systemd/journald.conf.d/n4max.conf <<'EOF'
# N4MAX: journal persistente (diagnóstico de travamentos)
[Journal]
Storage=persistent
SystemMaxUse=50M
SyncIntervalSec=30s
EOF
# No Armbian atual /var/log/journal é link para /var/log.hdd/journal e o
# tmpfiles reclama de atributo (chattr) nele: não é erro para nós.
systemd-tmpfiles --create --prefix /var/log/journal || true
systemctl restart systemd-journald
journalctl --flush
# grep -m1 fecha o pipe cedo: com pipefail o journalctl (SIGPIPE) derrubava o script
journalctl --header 2>/dev/null | grep -m1 "File path" || true

# O kernel do Armbian (rockchip64) não tem os detectores de soft/hard lockup:
# só entram as chaves que existem (senão o systemd-sysctl acusa erro no boot).
{
    echo "# N4MAX: pânico do kernel -> reinicia em 10 s (em vez de ficar parado)"
    echo "kernel.panic = 10"
    echo "kernel.panic_on_oops = 1"
    for k in softlockup_panic hardlockup_panic; do
        if [ -e /proc/sys/kernel/$k ]; then echo "kernel.$k = 1"; fi
    done
} > /etc/sysctl.d/90-n4max-travamento.conf
sysctl -p /etc/sysctl.d/90-n4max-travamento.conf

mkdir -p /etc/systemd/system.conf.d
cat > /etc/systemd/system.conf.d/n4max-watchdog.conf <<'EOF'
# N4MAX: watchdog de hardware (reinicia a placa se o sistema travar)
[Manager]
RuntimeWatchdogSec=30s
RebootWatchdogSec=2min
EOF
systemctl daemon-reexec
systemctl show -p RuntimeWatchdogUSec

sync
echo "Pronto (não precisa reiniciar). Após um travamento: journalctl -b -1"
