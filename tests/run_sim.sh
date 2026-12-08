#!/bin/bash
# Roda a configuração no Klipper em modo batch (sem hardware) e confere que
# carrega e que os comandos básicos rodam sem erro.
#
# Uso: tests/run_sim.sh ~/ref/klipper-v0.13.0 [~/ref/klipper-master ...]
# Requer: python com cffi/greenlet/jinja2/pyserial, gcc, arm-none-eabi-gcc.
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
WORK="${WORK:-$HOME/n4max-sim}"
fail=0
for KLIPPER in "$@"; do
    name=$(basename "$KLIPPER")
    echo "################ $name"
    OUT="$WORK/$name"; rm -rf "$OUT"; mkdir -p "$OUT"
    KLIPPER_DIR="$KLIPPER" OUT="$OUT/fw" bash "$REPO/firmware/build_fw.sh" all >/dev/null || { echo "build falhou"; fail=1; continue; }
    export HOME="$OUT/home"
    CFG="$HOME/printer_data/config"
    mkdir -p "$CFG" "$HOME/printer_data/gcodes"
    cp -r "$REPO/config/." "$CFG/"
    cp "$REPO/tests/sim_check.cfg" "$CFG/macros/zz_sim_check.cfg"
    python "$KLIPPER/klippy/klippy.py" "$CFG/printer.cfg" \
        -i "$REPO/tests/sim.gcode" -o "$OUT/mcu.serial" -l "$OUT/klippy.log" \
        -d "$OUT/fw/mainboard/klipper.dict" -d "rpi=$OUT/fw/linux/klipper.dict"
    rc=$?
    echo "klippy saiu com código $rc"
    [ $rc -eq 0 ] || fail=1
    check() {
        if grep -q -- "$1" "$OUT/klippy.log"; then echo "  OK   $2"
        else echo "  FALHA $2  (esperado: $1)"; fail=1; fi
    }
    check "CHECK homed=xyz" "eixos com home"
    check "CHECK pos purga_adaptativa X=190.1 Y=7.0" "START_PRINT completo, purga na frente, no centro da mesa"
    check "CHECK pos etapas X=190.1 Y=7.0" "START_PRINT em etapas (ETAPAS=1) completo"
    check "CHECK soak_restante=0.000" "soak dividido em chamadas de MAX minutos"
    check "CHECK pos end_print X=10.0 Y=420.0" "END_PRINT completo (mesa para a frente)"
    check "CHECK pos test_speed X=410.1 Y=410.1" "TEST_SPEED completo"
    if grep -qiE "^(Config error|Error|Internal error)|Unknown command|^!!" "$OUT/klippy.log"; then
        echo "  FALHA erros no log:"; grep -iE "^(Config error|Error|Internal error)|Unknown command|^!!" "$OUT/klippy.log" | head -8; fail=1
    fi
done
exit $fail
