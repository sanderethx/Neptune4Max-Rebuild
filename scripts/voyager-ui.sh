#!/bin/bash
# Instala a Voyager UI (github.com/ozancs/voyager-ui) como interface web única,
# na porta 80, e retira o Mainsail. Versão fixa e conferida (a mesma auditada na
# TwoTrees SK1); depois o Moonraker atualiza pelo [update_manager voyager-ui].
#
# Uso (na impressora): sudo bash ~/n4max/scripts/voyager-ui.sh
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "rode com sudo"; exit 1; }
REPO="$(cd "$(dirname "$0")/.." && pwd)"
U=mks
H=/home/$U
VERSAO=v0.38.78
SHA256=ec97ca2aa9e4293a601051de375b3140a2dc74cca120e11197f99fa6e60323d4

if [ ! -f $H/voyager-ui/index.html ]; then
    TMP=$(mktemp -d)
    curl -fsSL -o "$TMP/voyager-ui.zip" \
        "https://github.com/ozancs/voyager-ui/releases/download/$VERSAO/voyager-ui.zip"
    echo "$SHA256  $TMP/voyager-ui.zip" | sha256sum -c -
    install -d -o $U -g $U $H/voyager-ui
    unzip -q "$TMP/voyager-ui.zip" -d $H/voyager-ui
    chown -R $U:$U $H/voyager-ui
    rm -rf "$TMP"
fi
echo "Voyager UI: $(grep -o '"version":"[^"]*"' $H/voyager-ui/release_info.json)"
chmod 755 $H          # nginx (www-data) precisa ler ~/voyager-ui

# Mainsail sai: o site dele ocupava a porta 80
rm -f /etc/nginx/sites-enabled/mainsail /etc/nginx/sites-available/mainsail /etc/nginx/sites-enabled/default
install -m 644 "$REPO/scripts/nginx-voyager-ui.conf" /etc/nginx/sites-available/voyager-ui
ln -sfn /etc/nginx/sites-available/voyager-ui /etc/nginx/sites-enabled/voyager-ui
nginx -t
systemctl reload nginx
rm -rf $H/mainsail
echo "Pronto: http://$(hostname -I | awk '{print $1}')/"
