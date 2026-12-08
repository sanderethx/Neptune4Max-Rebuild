#!/bin/bash
# Instala o sistema da Elegoo Neptune 4 Max num Armbian (mkspi, Debian 13)
# recém-gravado.
#
# Uso, como root (na imagem preparada o repositório vem em /opt/n4max e é
# copiado para /home/mks/n4max):
#   sudo /opt/n4max/scripts/install.sh
#
# Só componentes oficiais e abertos: Klipper, Moonraker, Mainsail e o
# "MCU Linux" do Klipper (acelerômetros no SPI e luzes nos GPIOs da placa).
# Sem Fluidd, câmera ou recuperação de queda de energia da Elegoo.
#
# Pode ser rodado de novo: cada etapa verifica o que já existe.
# Não grava o firmware do STM32 (ver docs/firmware.md).
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
U=mks
H=/home/$U
PD=$H/printer_data

KLIPPER_REPO=https://github.com/Klipper3d/klipper.git
MOONRAKER_REPO=https://github.com/Arksine/moonraker.git
MAINSAIL_ZIP=https://github.com/mainsail-crew/mainsail/releases/latest/download/mainsail.zip

ARGS=("$@")
[ $# -eq 0 ] || { sed -n '2,13p' "$0"; exit 1; }

step() { echo; echo "######## $*"; }
as_mks() { sudo -u $U -H bash -c "$*"; }

# Versão estável mais recente de um repositório git (maior tag vX.Y.Z)
checkout_latest_tag() {
    local dir=$1 tag
    tag=$(sudo -u $U git -C "$dir" tag -l 'v*' --sort=-v:refname \
          | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | head -1)
    sudo -u $U git -C "$dir" reset -q --hard "$tag"
    echo "  $(basename "$dir"): $tag"
}

clone() {   # clone URL DIR  (como mks)
    [ -d "$2/.git" ] || as_mks "git clone -q '$1' '$2'"
}

# ---------------------------------------------------------------------------
step "Verificações"
[ "$(id -u)" = 0 ] || { echo "Rode como root (sudo)."; exit 1; }
[ "$(uname -m)" = aarch64 ] || { echo "Esperado aarch64 (RK3328)."; exit 1; }
[ -f /boot/armbianEnv.txt ] || { echo "Não parece Armbian (/boot/armbianEnv.txt)."; exit 1; }

# ---------------------------------------------------------------------------
step "Usuário $U"
if ! id $U >/dev/null 2>&1; then
    adduser --disabled-password --gecos "" $U
    echo "Defina a senha do usuário $U:"
    passwd $U
fi
# O repositório mora em ~mks/n4max
if [ "$REPO" != "$H/n4max" ]; then
    install -d -o $U -g $U $H/n4max
    cp -a "$REPO/." $H/n4max/
    chown -R $U:$U $H/n4max
    echo "  repositório copiado de $REPO para $H/n4max"
    exec "$H/n4max/scripts/install.sh" "${ARGS[@]}"
fi
usermod -aG sudo,dialout,tty,video $U
chmod 755 $H          # nginx (www-data) precisa ler ~/mainsail
install -d -m 700 -o $U -g $U $H/.ssh
# keys/authorized_keys (fora do git): chaves públicas; sem ele o login por senha continua
if [ -s "$REPO/keys/authorized_keys" ] && ! grep -qF -f "$REPO/keys/authorized_keys" $H/.ssh/authorized_keys 2>/dev/null; then
    cat "$REPO/keys/authorized_keys" >> $H/.ssh/authorized_keys
fi
touch $H/.ssh/authorized_keys
chown $U:$U $H/.ssh/authorized_keys; chmod 600 $H/.ssh/authorized_keys
chown -R $U:$U "$REPO"
# Durante a instalação o mks usa sudo sem senha (os instaladores oficiais pedem)
echo "$U ALL=(ALL) NOPASSWD: ALL" > /etc/sudoers.d/90-n4max-install
chmod 440 /etc/sudoers.d/90-n4max-install
trap 'rm -f /etc/sudoers.d/90-n4max-install' EXIT

# ---------------------------------------------------------------------------
step "Pacotes do sistema"
apt-get update
apt-get install -y --no-install-recommends \
    device-tree-compiler \
    git curl unzip ca-certificates sudo \
    python3 python3-venv python3-virtualenv python3-dev libffi-dev \
    build-essential pkg-config libncurses-dev libusb-dev libusb-1.0-0 \
    gcc-arm-none-eabi binutils-arm-none-eabi libnewlib-arm-none-eabi \
    stm32flash \
    nginx \
    python3-numpy python3-pil

# ---------------------------------------------------------------------------
step "Placa ZNP-K1: tela (UART1), Wi-Fi (AP6212) e SPI"
# Já vem pronto na imagem gerada por scripts/build_image.py; aqui só confere.
"$REPO/system/board-setup.sh" "$REPO"
# O board-setup reinicia o wpa_supplicant: o Wi-Fi cai por alguns segundos e o
# próximo git clone falhava com "Could not resolve host". Espera a rede voltar.
for i in $(seq 1 60); do
    getent hosts github.com >/dev/null && break
    [ "$i" = 1 ] && echo "  aguardando a rede voltar..."
    sleep 2
done
getent hosts github.com >/dev/null || { echo "Sem rede (github.com não resolve)."; exit 1; }

# ---------------------------------------------------------------------------
step "Estrutura printer_data"
as_mks "mkdir -p $PD/config $PD/logs $PD/gcodes $PD/comms $PD/systemd"

# ---------------------------------------------------------------------------
step "Configuração da impressora"
if [ ! -f $PD/config/printer.cfg ]; then
    as_mks "cp -r '$REPO/config/.' $PD/config/"
else
    echo "  printer.cfg já existe: mantido (repositório não sobrescreve)"
fi

# ---------------------------------------------------------------------------
step "Klipper"
clone $KLIPPER_REPO $H/klipper
# Klipper no master (a v0.13.0 não instala no Python 3.13 do Debian 13)
sudo -u $U git -C $H/klipper checkout -q master
sudo -u $U git -C $H/klipper reset -q --hard origin/master
echo "  klipper: master $(sudo -u $U git -C $H/klipper describe --tags --always)"
as_mks "[ -d $H/klippy-env ] || python3 -m venv $H/klippy-env"
as_mks "$H/klippy-env/bin/pip install -q --upgrade pip"
as_mks "$H/klippy-env/bin/pip install -q -r $H/klipper/scripts/klippy-requirements.txt"
# numpy: análise do input shaper (SHAPER_CALIBRATE) com os acelerômetros
as_mks "$H/klippy-env/bin/pip install -q numpy"
cat > $PD/systemd/klipper.env <<EOF
KLIPPER_ARGS="$H/klipper/klippy/klippy.py $PD/config/printer.cfg -I $PD/comms/klippy.serial -l $PD/logs/klippy.log -a $PD/comms/klippy.sock"
EOF
chown $U:$U $PD/systemd/klipper.env
cat > /etc/systemd/system/klipper.service <<EOF
[Unit]
Description=Klipper 3D Printer Firmware SV1
Documentation=https://www.klipper3d.org/
After=network-online.target klipper-mcu.service
Wants=udev.target

[Install]
WantedBy=multi-user.target

[Service]
Type=simple
User=$U
RemainAfterExit=yes
WorkingDirectory=$H/klipper
EnvironmentFile=$PD/systemd/klipper.env
ExecStart=$H/klippy-env/bin/python \$KLIPPER_ARGS
Restart=always
RestartSec=10
EOF
systemctl daemon-reload
systemctl enable klipper.service

# ---------------------------------------------------------------------------
step "MCU Linux do Klipper (acelerômetros e luzes)"
# Compila o processo klipper_mcu na mesma versão do Klipper (precisa casar).
as_mks "$REPO/firmware/build_fw.sh linux"
install -m 755 $REPO/firmware/out/linux/klipper.elf /usr/local/bin/klipper_mcu
install -m 644 $H/klipper/scripts/klipper-mcu.service /etc/systemd/system/klipper-mcu.service
systemctl daemon-reload
systemctl enable klipper-mcu.service
echo "  klipper_mcu: $(cat $REPO/firmware/out/linux/version.txt)"

# ---------------------------------------------------------------------------
step "Katapult (gravação do STM32 pela serial)"
clone https://github.com/Arksine/katapult.git $H/katapult

# ---------------------------------------------------------------------------
step "Moonraker (instalador oficial)"
clone $MOONRAKER_REPO $H/moonraker
checkout_latest_tag $H/moonraker
as_mks "$H/moonraker/scripts/install-moonraker.sh -d $PD -c $PD/config/moonraker.conf"
# Serviços que o Moonraker pode reiniciar a pedido do Mainsail
ASVC=$PD/moonraker.asvc
for s in klipper klipper-mcu moonraker; do
    grep -qx "$s" $ASVC 2>/dev/null || echo "$s" >> $ASVC
done
chown $U:$U $ASVC

# ---------------------------------------------------------------------------
step "Mainsail + nginx"
TMP=$(mktemp -d)
curl -fsSL -o "$TMP/mainsail.zip" $MAINSAIL_ZIP
rm -rf $H/mainsail && install -d -o $U -g $U $H/mainsail
unzip -q "$TMP/mainsail.zip" -d $H/mainsail && chown -R $U:$U $H/mainsail
rm -rf "$TMP"
install -m 644 "$REPO/scripts/nginx-mainsail.conf" /etc/nginx/sites-available/mainsail
ln -sfn /etc/nginx/sites-available/mainsail /etc/nginx/sites-enabled/mainsail
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl enable --now nginx
systemctl reload nginx

# ---------------------------------------------------------------------------
step "Tela (n4max-tela)"
# Cliente aberto da tela TJC; a interface (.tft) é gravada à parte (tela/tjc_upload.py)
"$REPO/tela/cliente/instalar.sh"

# ---------------------------------------------------------------------------
step "Registros persistentes e watchdog"
"$REPO/system/logs-watchdog.sh"

# ---------------------------------------------------------------------------
step "CPU fixa em 1008 MHz (como na SK1)"
"$REPO/system/cpu-fixa.sh"

# ---------------------------------------------------------------------------
step "Ajustes do sistema"
"$REPO/scripts/harden.sh"

# ---------------------------------------------------------------------------
step "Concluído"
cat <<EOF
Versões:
  Klipper   $(git -C $H/klipper describe --tags --always)
  Moonraker $(git -C $H/moonraker describe --tags --always)
  Mainsail  $(cat $H/mainsail/.version 2>/dev/null || echo '?')

Próximos passos:
  1. Reinicie (ativa a UART1 da tela):  sudo reboot
  2. Grave o firmware do STM32:          docs/firmware.md
  3. Acesse o Mainsail:                  http://$(hostname -I | awk '{print $1}')/
EOF
