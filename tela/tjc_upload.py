#!/usr/bin/env python3
"""Grava um arquivo .tft na tela TJC pela serial (sem desmontar a tela).

Protocolo de atualização TJC/Nextion:
  1. "connect" -> a tela responde "comok ..." (modelo, firmware, flash)
  2. "whmi-wri <tamanho>,<baud>,0" -> a tela responde 0x05 e passa ao baud pedido
  3. o arquivo vai em blocos de 4096 bytes; a tela responde 0x05 a cada bloco
  4. no fim a tela reinicia com a interface nova

Uso (programa da tela parado, ex.: curl -X POST localhost:7125/machine/services/stop?service=mksclient):
  python3 tjc_upload.py arquivo.tft [--port /dev/ttyS1] [--baud 115200] [--speed 115200]

Lições (2026-10-20, SK1):
  - --speed 921600 travou o RK3328 inteiro aos 13% (buzzer ligado = Klipper sem host).
    Usar 115200 (~9,4 KB/s): o LKS.tft de 10 MB leva ~18 min.
  - Nunca interromper: a tela fica presa esperando o resto do arquivo e só volta
    desligando a impressora. Depois disso ela mostra "Data ERROR!", responde ao
    connect a 9600 baud e aceita uma gravação nova normalmente.
  - Rodar desacoplado da sessão SSH (nohup setsid ... > log) e dar sync antes:
    o rootfs usa commit=120 e um desligamento na chave perde os últimos 2 min.
"""
import argparse
import os
import sys
import time

import serial

END = b"\xff\xff\xff"


def connect(s):
    for baud in (s.baudrate, 115200, 9600, 57600, 921600):
        s.baudrate = baud
        s.reset_input_buffer()
        s.write(END + b"connect" + END)
        time.sleep(0.5)
        data = s.read(256)
        if b"comok" in data:
            return baud, data[data.index(b"comok"):].split(END)[0].decode(errors="replace")
    sys.exit("A tela não respondeu ao 'connect'")


def wait_ack(s, timeout):
    t0 = time.time()
    while time.time() - t0 < timeout:
        b = s.read(1)
        if b == b"\x05":
            return True
        if b:
            # 0x08 = protocolo v1.2 pedindo para pular; não usado com whmi-wri
            continue
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tft")
    ap.add_argument("--port", default="/dev/ttyS1")
    ap.add_argument("--baud", type=int, default=115200, help="velocidade atual da tela")
    ap.add_argument("--speed", type=int, default=115200, help="velocidade da transferência")
    a = ap.parse_args()
    data = open(a.tft, "rb").read()
    size = len(data)
    with serial.Serial(a.port, a.baud, timeout=0.2) as s:
        baud, info = connect(s)
        print(f"Tela: {info}  (a {baud} baud)")
        s.reset_input_buffer()
        s.write(f"whmi-wri {size},{a.speed},0".encode() + END)
        time.sleep(0.05)
        s.baudrate = a.speed
        if not wait_ack(s, 5):
            sys.exit("A tela não aceitou o início da gravação (modelo ou arquivo incompatível?)")
        sent = 0
        t0 = time.time()
        while sent < size:
            chunk = data[sent:sent + 4096]
            s.write(chunk)
            if not wait_ack(s, 5):
                sys.exit(f"\nSem confirmação após {sent} bytes; a tela pode estar em modo de gravação."
                         " Rode de novo com o arquivo original (LKS.tft).")
            sent += len(chunk)
            pct = sent * 100 // size
            print(f"\r{sent}/{size} bytes ({pct}%)  {sent / (time.time() - t0) / 1024:.1f} KB/s",
                  end="", flush=True)
        print("\nGravação concluída; a tela vai reiniciar.")


if __name__ == "__main__":
    main()
