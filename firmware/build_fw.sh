#!/bin/bash
# Compila os firmwares da Neptune 4 Max a partir das configs deste diretório.
#
# Uso (na impressora, usuário mks):
#   ./build_fw.sh mainboard   -> out/mainboard/klipper.bin (copiar como elegoo_k1.bin)
#   ./build_fw.sh linux       -> out/linux/klipper.elf     (= /usr/local/bin/klipper_mcu)
#   ./build_fw.sh katapult    -> out/katapult/deployer.bin (SD da placa, 1 vez)
#   ./build_fw.sh katapult-rom -> out/katapult-rom/katapult.bin (0x08000000 pela ROM)
#   ./build_fw.sh all
#
# Não grava nada: só compila (pasta de build separada; não mexe no .config do
# ~/klipper). A gravação está em docs/firmware.md.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
KLIPPER_DIR="${KLIPPER_DIR:-$HOME/klipper}"
KATAPULT_DIR="${KATAPULT_DIR:-$HOME/katapult}"
OUT="${OUT:-$HERE/out}"

build() {
    local name=$1 config=$2 artifact=$3 src=${4:-$KLIPPER_DIR}
    local b="$OUT/$name"
    echo "==> $name: $(basename "$config")"
    rm -rf "$b"; mkdir -p "$b/build"
    cp "$config" "$b/config.resolved"
    make -C "$src" KCONFIG_CONFIG="$b/config.resolved" OUT="$b/build/" olddefconfig >/dev/null
    make -C "$src" KCONFIG_CONFIG="$b/config.resolved" OUT="$b/build/" -j"$(nproc)" >/dev/null
    cp "$b/build/$artifact" "$b/"
    [ ! -f "$b/build/klipper.dict" ] || cp "$b/build/klipper.dict" "$b/"
    rm -f "$b/config.resolved.old"
    git -C "$src" describe --always --tags --dirty > "$b/version.txt"
    rm -rf "$b/build"
    echo "    $b/$artifact ($(cat "$b/version.txt"))"
}

case "${1:-}" in
    mainboard) build mainboard "$HERE/mainboard-stm32f401.config" klipper.bin ;;
    linux)     build linux "$HERE/linux-mcu.config" klipper.elf ;;
    katapult)  build katapult "$HERE/katapult-stm32f401.config" deployer.bin "$KATAPULT_DIR" ;;
    katapult-rom) build katapult-rom "$HERE/katapult-stm32f401-rom.config" katapult.bin "$KATAPULT_DIR" ;;
    all)       "$0" mainboard; "$0" linux ;;
    *) sed -n '2,10p' "$0"; exit 1 ;;
esac
