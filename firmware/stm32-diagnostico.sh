#!/bin/bash
# ATENÇÃO (2026-12-07): NÃO USAR NA ZNP-K1 V2.0. As linhas gpiochip1 14/15 são
# da V1.0 (pads soldados); na V2.0 derrubaram o host (sem rede, sem watchdog).
# Diagnóstico do STM32 pelo bootloader de ROM da ST, sem abrir a impressora.
#
# O host controla BOOT0 e RESET do STM32 por 2 linhas do gpiochip1 (14 e 15),
# com a mesma sequência do OpenNept4une (mcu-firmware/alt-method). No modo ROM o
# STM32 fala pela mesma USART1 (/dev/ttyS0).
#
# NÃO GRAVA NADA: só identifica o chip e lê 1 KiB do início do bootloader
# (0x08000000) e da aplicação (0x08008000) para ~/stm32-diag/. No fim, reinicia
# o STM32 em modo normal (sempre, mesmo com erro).
#
# Uso: sudo systemctl stop klipper; sudo bash ~/n4max/firmware/stm32-diagnostico.sh
set -euo pipefail
echo "Desativado: derruba o host na ZNP-K1 V2.0 (ver cabeçalho)."; exit 1
[ "$(id -u)" -eq 0 ] || { echo "rode com sudo"; exit 1; }
if systemctl is-active -q klipper; then echo "Pare o Klipper antes: sudo systemctl stop klipper"; exit 1; fi
OUT=/home/mks/stm32-diag
TTY=/dev/ttyS0
mkdir -p "$OUT"

linha() { gpioset -t0 -c gpiochip1 "$1"; }
# BOOT0 = linha 14, RESET (ativo em baixo) = linha 15
modo_rom()    { linha 15=0; sleep 0.5; linha 14=1; sleep 0.5; linha 15=1; sleep 0.5; linha 14=0; }
modo_normal() { linha 14=0; linha 15=0; sleep 0.5; linha 15=1; echo "STM32 reiniciado em modo normal"; }
trap modo_normal EXIT

echo "== Entrando no bootloader de ROM"
modo_rom
echo "== Identificação"
stm32flash -b 115200 "$TTY" | tee "$OUT/info.txt"
echo "== Lendo 1 KiB em 0x08000000 (bootloader) e 0x08008000 (aplicação)"
stm32flash -b 115200 -S 0x08000000:1024 -r "$OUT/boot.bin" "$TTY"
stm32flash -b 115200 -S 0x08008000:1024 -r "$OUT/app.bin" "$TTY"
chown -R mks:mks "$OUT"
echo "== Pronto: $OUT"
