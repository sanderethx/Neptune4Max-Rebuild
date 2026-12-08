#!/bin/bash
# Ajustes de hardware da Elegoo Neptune 4 Max num Armbian "mkspi" (rodar como root).
# Os mesmos ajustes são gravados offline na imagem por scripts/build_image.py.
#
#   - overlay oficial rk3328-mkspi-disable-lcd-spi: desliga a LCD/touch SPI da
#     MKS PI e ativa a UART1 (tela TJC em /dev/ttyS1)
#   - overlay n4max (system/n4max.dts): Wi-Fi AP6212 na SDIO1 e SPI0 como na fábrica
#   - firmware do AP6212 com o nome da placa
#   - serviço n4max-wifi-setup: Wi-Fi a partir de /boot/n4max-wifi.txt
set -euo pipefail
REPO="${1:-$(cd "$(dirname "$0")/.." && pwd)}"
ENV=/boot/armbianEnv.txt

# set_list CHAVE ADICIONAR REMOVER: mantém a lista "CHAVE=a b c" no armbianEnv
set_list() {
    local key=$1 add=$2 del=$3 cur
    cur=$(sed -n "s/^$key=//p" $ENV | head -1)
    cur=$(echo " $cur " | sed "s/ $del / /g; s/ $add / /g" | xargs)
    sed -i "/^$key=/d" $ENV
    echo "$key=$(echo "$cur $add" | xargs)" >> $ENV
}

[ -f /boot/dtb/rockchip/overlay/rockchip-rk3328-mkspi-disable-lcd-spi.dtbo ] || {
    echo "Overlay rk3328-mkspi-disable-lcd-spi não encontrado"; exit 1; }
grep -q '^overlay_prefix=' $ENV || echo "overlay_prefix=rockchip" >> $ENV
set_list overlays rk3328-mkspi-disable-lcd-spi rk3328-uart1
install -d /boot/overlay-user
dtc -@ -q -I dts -O dtb -o /boot/overlay-user/n4max.dtbo "$REPO/system/n4max.dts"
rm -f /boot/overlay-user/n4max-wifi.dtbo
set_list user_overlays n4max n4max-wifi
grep -E '^(overlay_prefix|overlays|user_overlays)=' $ENV

# Firmware do AP6212: usa o .bin e o .clm_blob do pacote armbian-firmware
# (7.45.98.118, um par coerente). O .bin de fábrica (7.45.77.0) trava com esse
# clm_blob ("firmware trap in dongle"). Só a calibração (.txt) de fábrica fica
# com o nome da placa, para não depender de mudanças no pacote.
rm -f "/lib/firmware/brcm/brcmfmac43430-sdio.mks,rk3328-mkspi.bin"
install -m 644 "$REPO/system/wifi/brcmfmac43430-sdio.txt" \
    "/lib/firmware/brcm/brcmfmac43430-sdio.mks,rk3328-mkspi.txt"

install -m 755 "$REPO/system/firstboot/n4max-wifi-setup" /usr/local/sbin/n4max-wifi-setup
install -m 644 "$REPO/system/firstboot/n4max-wifi-setup.service" /etc/systemd/system/
[ -f /boot/n4max-wifi.txt ] || install -m 644 "$REPO/system/firstboot/n4max-wifi.txt" /boot/n4max-wifi.txt
systemctl daemon-reload
systemctl enable n4max-wifi-setup.service
# Wi-Fi com wpa_supplicant e arquivo permanente (a rede escolhida na tela
# sobrevive ao reboot). Instalações antigas tinham a rede no netplan: migra.
if [ -f /etc/netplan/20-n4max-wifi.yaml ]; then
    /usr/local/sbin/n4max-wifi-setup --migrate
else
    /usr/local/sbin/n4max-wifi-setup --init
fi
echo "Reinicie para aplicar os overlays."
