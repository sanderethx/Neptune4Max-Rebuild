#!/bin/bash
# Atualiza o Klipper das duas "placas" da Neptune 4 Max sem abrir nada:
#   - placa-mãe STM32F401: pelo Katapult, na /dev/ttyS0 a 250000;
#   - MCU Linux (klipper_mcu, os ADXL345 e GPIOs do host): instalado pelo serviço
#     root n4max-mcu-linux (sudo liberado só para "systemctl start" dele).
# Usar com a impressora PARADA. O serviço n4max-atualiza-mcus (n4max_atualiza_mcus.py)
# roda este script sozinho depois de atualizar o Klipper, ou pela macro ATUALIZAR_PLACAS.
#
# Uso (na impressora, usuário mks): bash ~/n4max/firmware/atualiza_mcus.sh
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$HERE/out"
PY=~/klippy-env/bin/python          # o python3 do sistema não tem o pyserial
FT=~/katapult/scripts/flashtool.py
API=localhost:7125

estado=$(curl -s -m 5 "$API/printer/objects/query?print_stats=state" | grep -o '"state":"[a-z]*"' || true)
case "$estado" in *printing*|*paused*) echo "impressora em uso ($estado)"; exit 1 ;; esac

echo "==> compilando (Klipper $(git -C ~/klipper describe --tags --always --dirty))"
nice "$HERE/build_fw.sh" all

echo "==> parando o Klipper"
curl -s -X POST "$API/machine/services/stop?service=klipper" >/dev/null
# se algo falhar daqui em diante, o Klipper volta a ser ligado mesmo assim
trap 'curl -s -X POST "$API/machine/services/start?service=klipper" >/dev/null' EXIT
sleep 3

echo "==> placa-mãe (STM32F401, /dev/ttyS0)"
$PY $FT -d /dev/ttyS0 -b 250000 -r || true      # se já estiver no Katapult, segue
sleep 2
$PY $FT -d /dev/ttyS0 -b 250000 -f "$OUT/mainboard/klipper.bin"
sleep 3

echo "==> MCU Linux (klipper_mcu)"
sudo -n /usr/bin/systemctl start n4max-mcu-linux.service
cmp -s "$OUT/linux/klipper.elf" /usr/local/bin/klipper_mcu || { echo "klipper_mcu não foi instalado"; exit 1; }
sleep 2

echo "==> ligando o Klipper"
curl -s -X POST "$API/machine/services/start?service=klipper" >/dev/null
sleep 15
curl -s "$API/printer/objects/query?webhooks=state&mcu=mcu_version&mcu%20rpi=mcu_version"
echo
