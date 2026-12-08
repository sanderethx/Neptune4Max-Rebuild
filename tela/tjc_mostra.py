#!/usr/bin/env python3
"""Mostra uma imagem do projeto na tela (teste de orientação/página, sem o cliente).

Uso: python3 tjc_mostra.py NUMERO_DA_IMAGEM [--port /dev/ttyS1]
"""
import argparse
import time

import serial

END = b"\xff\xff\xff"
ap = argparse.ArgumentParser()
ap.add_argument("imagem", type=int)
ap.add_argument("--port", default="/dev/ttyS1")
a = ap.parse_args()
s = serial.Serial(a.port, 9600, timeout=0.3)
s.write(END + b"baud=115200" + END)          # o projeto inicia a 9600
s.flush()
time.sleep(0.6)
s.baudrate = 115200
s.reset_input_buffer()
for c in ("bkcmd=3", "dim=100", f"page0.pic={a.imagem}"):
    s.write(c.encode() + END)
    time.sleep(0.15)
print("resposta:", s.read(64).hex() or "(nenhuma)")
