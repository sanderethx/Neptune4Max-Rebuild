#!/bin/bash
# Ajustes do sistema para a N4MAX: menos serviços, menos escrita no eMMC,
# SSH só por chave. Rodar como root. Pode ser rodado de novo.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Rode como root (sudo)."; exit 1; }

echo "== Serviços desnecessários numa impressora (1 GB de RAM)"
for s in cups.service cups-browsed.service brltty.service bluetooth.service \
         ModemManager.service strongswan.service strongswan-starter.service \
         openvpn.service smartmontools.service sysstat.service \
         unattended-upgrades.service apt-daily.timer apt-daily-upgrade.timer; do
    if systemctl list-unit-files "$s" --no-legend 2>/dev/null | grep -q .; then
        systemctl disable --now "$s" >/dev/null 2>&1 || true
        echo "  desativado: $s"
    fi
done
# Atualizações automáticas desligadas de propósito: um "apt upgrade" no meio de
# uma impressão pode reiniciar serviços. Atualizar pela interface web (Voyager), com a
# impressora parada.

# Logs do sistema: persistentes, configurados por system/logs-watchdog.sh
# (journal em RAM perdia o motivo dos travamentos).

echo "== Relógio"
systemctl enable --now systemd-timesyncd >/dev/null 2>&1 || true

echo "== SSH"
KEYS=/home/mks/.ssh/authorized_keys
if [ -s "$KEYS" ]; then
    install -d /etc/ssh/sshd_config.d
    cat > /etc/ssh/sshd_config.d/n4max.conf <<'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
EOF
    sshd -t && systemctl reload ssh
    echo "  login só por chave (chaves em $KEYS)"
else
    echo "  $KEYS vazio: login por senha mantido para não trancar o acesso"
fi
