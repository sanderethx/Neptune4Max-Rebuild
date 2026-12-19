#!/usr/bin/env python3
"""Faz o watchdog (e o desligamento por temperatura) do RK3328 usar o 1º reset global.

Por padrão o RK3328 usa o 2º reset global, que não reinicia GRF/GPIO: quando o
watchdog dispara, a placa fica travada até alguém desligar na chave. Ligar os bits
wdt_glb_srst_ctrl (14) e tsadc_glb_srst_ctrl (15) de CRU_GLB_CNT_TH (0xff440090)
faz o reset do watchdog reiniciar a placa de verdade.
Ref.: linux-rockchip, "[PATCH] rk3328: request that SoC resets use the first reset".
Uso: sudo python3 watchdog_reset.py [--ler]
"""
import mmap, os, struct, sys

CRU = 0xFF440000
GLB_CNT_TH = 0x90
BITS = (1 << 14) | (1 << 15)


def main():
    if "rk3328" not in open("/proc/device-tree/compatible", "rb").read().decode(errors="ignore"):
        sys.exit("não é RK3328: nada feito")
    fd = os.open("/dev/mem", os.O_RDWR | os.O_SYNC)
    try:
        m = mmap.mmap(fd, 4096, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=CRU)
        antes = struct.unpack_from("<I", m, GLB_CNT_TH)[0]
        if "--ler" in sys.argv or antes & BITS == BITS:
            print(f"CRU_GLB_CNT_TH=0x{antes:08x} ({'1º reset' if antes & BITS == BITS else '2º reset'})")
            return
        struct.pack_into("<I", m, GLB_CNT_TH, antes | BITS)
        depois = struct.unpack_from("<I", m, GLB_CNT_TH)[0]
        print(f"CRU_GLB_CNT_TH 0x{antes:08x} -> 0x{depois:08x}")
        if depois & BITS != BITS:
            sys.exit("falhou: bits não ficaram ligados")
    finally:
        os.close(fd)


if __name__ == "__main__":
    main()
