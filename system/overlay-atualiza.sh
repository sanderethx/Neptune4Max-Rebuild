#!/bin/bash
# Recompila system/n4max.dts e instala em /boot/overlay-user/n4max.dtbo, depois de
# testar a aplicação sobre o DTB atual da placa (fdtoverlay). Vale no próximo boot.
# Remove também o ajuste do ramoops (testado: a RAM do RK3328 se perde no reset).
# Uso (na impressora, parada): sudo bash ~/n4max/system/overlay-atualiza.sh
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "rode com sudo"; exit 1; }
DIR=$(cd "$(dirname "$0")" && pwd)
. /boot/armbianEnv.txt 2>/dev/null || true
BASE=/boot/dtb/${fdtfile:-rockchip/rk3328-mkspi.dtb}
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
dtc -@ -q -I dts -O dtb -o "$T/n4max.dtbo" "$DIR/n4max.dts"
OV=(); for o in $overlays; do OV+=("/boot/dtb/rockchip/overlay/${overlay_prefix:-rockchip}-$o.dtbo"); done
fdtoverlay -i "$BASE" -o "$T/teste.dtb" "${OV[@]}" "$T/n4max.dtbo"
fdtget "$T/teste.dtb" /spi@ff190000/spidev@1 compatible
cp /boot/overlay-user/n4max.dtbo "/boot/overlay-user/n4max.dtbo.bak-$(date +%Y%m%d%H%M)"
install -m 644 "$T/n4max.dtbo" /boot/overlay-user/n4max.dtbo
rm -rf /etc/systemd/system/systemd-pstore.service.d
systemctl daemon-reload
sync
echo "Overlay instalado (backup em /boot/overlay-user/). Reinicie a placa para aplicar."
