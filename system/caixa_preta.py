#!/usr/bin/env python3
"""Caixa-preta da placa: a cada 10 s grava (com fsync) uma linha com o estado do sistema em
~/printer_data/logs/caixa-preta.log. Se a placa travar, a última linha mostra quando foi e
como estava: carga, memória, temperatura, Wi-Fi, eMMC e processos travados em disco (D).

Só lê /proc e /sys; não precisa de root. Gira o arquivo em 2 MB (~1,5 dia).
"""
import glob
import os
import time

LOG = os.path.expanduser("~/printer_data/logs/caixa-preta.log")
INTERVALO = 10
LIMITE = 2 * 1024 * 1024


def le(caminho, padrao="?"):
    try:
        with open(caminho) as f:
            return f.read().strip()
    except OSError:
        return padrao


def linha():
    up = le("/proc/uptime").split()[0]
    load = " ".join(le("/proc/loadavg").split()[:3])
    mem = {l.split(":")[0]: l.split()[1] for l in le("/proc/meminfo", "").splitlines() if ":" in l}
    temps = "/".join(str(int(le(z, "0")) // 1000) for z in sorted(glob.glob("/sys/class/thermal/thermal_zone*/temp")))
    freq = int(le("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq", "0")) // 1000
    wifi = "-"
    for l in le("/proc/net/wireless", "").splitlines()[2:]:
        c = l.split()
        wifi = f"{c[0].rstrip(':')} q={c[2].rstrip('.')} s={c[3].rstrip('.')}"
    # eMMC: pedidos em andamento (in_flight) e tempo total em I/O
    st = le("/sys/block/mmcblk1/stat", "").split()
    emmc = f"fila={st[8]} io_ms={st[9]}" if len(st) > 9 else "-"
    # processos em espera de disco (estado D): sintoma de eMMC travado
    d = 0
    for p in glob.glob("/proc/[0-9]*/stat"):
        try:
            with open(p) as f:
                if f.read().rsplit(")", 1)[1].split()[0] == "D":
                    d += 1
        except (OSError, IndexError):
            pass
    pressao = le("/proc/pressure/io", "").splitlines()[:1]
    io = pressao[0].split()[1] if pressao else "-"
    return (f"{time.strftime('%Y-%m-%d %H:%M:%S')} up={up} load={load} "
            f"memlivre={int(mem.get('MemAvailable', 0)) // 1024}MB temp={temps}C cpu={freq}MHz "
            f"wifi={wifi} emmc={emmc} procD={d} io_{io}\n")


def main():
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a") as f:
        f.write(f"--- início {time.strftime('%Y-%m-%d %H:%M:%S')} (boot {le('/proc/sys/kernel/random/boot_id')})\n")
    while True:
        try:
            if os.path.getsize(LOG) > LIMITE:
                os.replace(LOG, LOG + ".1")
            with open(LOG, "a") as f:
                f.write(linha())
                f.flush()
                os.fsync(f.fileno())
        except OSError:
            pass
        time.sleep(INTERVALO)


if __name__ == "__main__":
    main()
