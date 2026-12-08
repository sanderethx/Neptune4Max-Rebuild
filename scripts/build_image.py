#!/usr/bin/env python3
"""Gera a imagem da N4MAX a partir da imagem oficial do Armbian "mkspi".

Grava offline (sem montar, sem root) os mesmos ajustes de system/board-setup.sh:
  /boot (FAT):  armbianEnv.txt com os overlays, overlay-user/n4max.dtbo,
                n4max-wifi.txt (preencher no Windows depois de gravar o cartão)
  / (ext4):     firmware do AP6212, serviço n4max-wifi-setup (habilitado) e este
                repositório em /opt/n4max (versão commitada, via git archive)

Uso:  build_image.py ARMBIAN.img SAIDA.img
Requer: pyfatfs, debugfs/e2fsck (e2fsprogs), dtc, git.
"""
import io
import os
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile

from pyfatfs.PyFatFS import PyFatFS

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FW_NAME = "brcmfmac43430-sdio.mks,rk3328-mkspi"
LCD_OVERLAY = "rk3328-mkspi-disable-lcd-spi"


def run(*cmd, **kw):
    return subprocess.run(cmd, check=True, text=True, capture_output=True, **kw).stdout


def partitions(img):
    with open(img, "rb") as f:
        mbr = f.read(512)
    parts = []
    for i in range(4):
        e = mbr[446 + 16 * i: 462 + 16 * i]
        if e[4]:
            start, size = struct.unpack("<II", e[8:16])
            parts.append((start * 512, size * 512))
    return parts


def copy_range(src, dst, offset, size, to_image=False):
    with open(src, "rb") as fi, open(dst, "r+b" if to_image else "wb") as fo:
        (fo if to_image else fi).seek(offset)
        left = size
        while left:
            buf = fi.read(min(left, 1 << 24))
            fo.write(buf)
            left -= len(buf)


def set_list(env, key, add, remove):
    lines, items = [], []
    for line in env.splitlines():
        if line.startswith(key + "="):
            items = line.split("=", 1)[1].split()
        else:
            lines.append(line)
    items = [i for i in items if i not in (add, remove)] + [add]
    lines.append(f"{key}={' '.join(items)}")
    return "\n".join(lines) + "\n"


def edit_boot(part, stage):
    fs = PyFatFS(part)
    try:
        overlay_dir = "/dtb/rockchip/overlay"
        if f"rockchip-{LCD_OVERLAY}.dtbo" not in fs.listdir(overlay_dir):
            sys.exit(f"overlay {LCD_OVERLAY} ausente na imagem")
        env = fs.readtext("/armbianEnv.txt")
        if "overlay_prefix=" not in env:
            env += "overlay_prefix=rockchip\n"
        env = set_list(env, "overlays", LCD_OVERLAY, "rk3328-uart1")
        env = set_list(env, "user_overlays", "n4max", "n4max-wifi")
        fs.writetext("/armbianEnv.txt", env)
        if not fs.exists("/overlay-user"):
            fs.makedir("/overlay-user")
        fs.writebytes("/overlay-user/n4max.dtbo", open(f"{stage}/n4max.dtbo", "rb").read())
        txt = open(f"{REPO}/system/firstboot/n4max-wifi.txt").read()
        fs.writebytes("/n4max-wifi.txt", txt.replace("\n", "\r\n").encode())
        print("  armbianEnv.txt:\n    " + "\n    ".join(
            l for l in env.splitlines() if "overlay" in l))
    finally:
        fs.close()


def edit_root(part, stage):
    """Monta um script de debugfs e aplica na partição ext4."""
    cmds = []
    dirs, files, links = set(), [], []

    def add_file(src, dst, mode):
        files.append((src, dst, mode))
        d = os.path.dirname(dst)
        while d not in ("/", ""):
            dirs.add(d)
            d = os.path.dirname(d)

    # Repositório (versão commitada) em /opt/n4max
    data = subprocess.run(["git", "-C", REPO, "archive", "--format=tar", "HEAD"],
                          check=True, capture_output=True).stdout
    tree = os.path.join(stage, "tree")
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        for m in t.getmembers():
            if m.isfile():
                t.extract(m, tree, filter="data")
                add_file(os.path.join(tree, m.name), "/opt/n4max/" + m.name,
                         0o755 if m.mode & 0o111 else 0o644)
            elif m.isdir():
                dirs.add("/opt/n4max/" + m.name.rstrip("/"))
    dirs.add("/opt/n4max")
    # Só a calibração de fábrica; o .bin vem do armbian-firmware (ver board-setup.sh)
    add_file(f"{REPO}/system/wifi/brcmfmac43430-sdio.txt",
             f"/usr/lib/firmware/brcm/{FW_NAME}.txt", 0o644)
    add_file(f"{REPO}/system/firstboot/n4max-wifi-setup", "/usr/local/sbin/n4max-wifi-setup", 0o755)
    add_file(f"{REPO}/system/firstboot/n4max-wifi-setup.service",
             "/etc/systemd/system/n4max-wifi-setup.service", 0o644)
    links.append(("/etc/systemd/system/multi-user.target.wants/n4max-wifi-setup.service",
                  "/etc/systemd/system/n4max-wifi-setup.service"))

    # debugfs não lida bem com espaços no caminho de origem: copia para o stage
    flat = os.path.join(stage, "flat")
    os.makedirs(flat, exist_ok=True)
    for n, d in enumerate(sorted(dirs, key=len)):
        cmds.append(f'mkdir "{d}"')
        cmds += [f'sif "{d}" {f} {v}' for f, v in (("mode", "040755"), ("uid", 0), ("gid", 0))]
    for n, (src, dst, mode) in enumerate(files):
        tmp = os.path.join(flat, str(n))
        shutil.copyfile(src, tmp)
        cmds.append(f'rm "{dst}"')
        cmds.append(f'write {tmp} "{dst}"')
        cmds += [f'sif "{dst}" {f} {v}' for f, v in
                 (("mode", "0%o" % (0o100000 | mode)), ("uid", 0), ("gid", 0))]
    for link, target in links:
        cmds.append(f'rm "{link}"')
        cmds.append(f'symlink "{link}" "{target}"')
    script = os.path.join(stage, "debugfs.cmds")
    open(script, "w").write("\n".join(cmds) + "\n")
    out = subprocess.run(["debugfs", "-w", "-f", script, part],
                         capture_output=True, text=True)
    errors = [l for l in out.stderr.splitlines()
              if l.strip() and "File not found by ext2_lookup" not in l
              and "Ext2 directory already exists" not in l and not l.startswith("debugfs ")]
    if out.returncode or errors:
        sys.exit("debugfs falhou:\n" + "\n".join(errors[:20]))
    print(f"  {len(files)} arquivos, {len(dirs)} pastas, {len(links)} link(s)")


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    src, dst = sys.argv[1:]
    if run("git", "-C", REPO, "status", "--porcelain").strip():
        sys.exit("O repositório tem alterações não commitadas; commite antes de gerar a imagem.")
    head = run("git", "-C", REPO, "rev-parse", "--short", "HEAD").strip()
    print(f"Repositório n4max @ {head}")

    stage = tempfile.mkdtemp(prefix="n4maximg-")
    try:
        run("dtc", "-@", "-q", "-I", "dts", "-O", "dtb", "-o", f"{stage}/n4max.dtbo",
            f"{REPO}/system/n4max.dts")
        print(f"Copiando {os.path.basename(src)} -> {os.path.basename(dst)}")
        shutil.copyfile(src, dst)
        (boot_off, boot_size), (root_off, root_size) = partitions(dst)[:2]
        bootp, rootp = f"{stage}/boot.part", f"{stage}/root.part"
        copy_range(dst, bootp, boot_off, boot_size)
        copy_range(dst, rootp, root_off, root_size)

        print("Partição de boot (FAT)")
        edit_boot(bootp, stage)
        print("Partição do sistema (ext4)")
        edit_root(rootp, stage)
        fsck = subprocess.run(["e2fsck", "-fn", rootp], capture_output=True, text=True)
        if fsck.returncode:
            sys.exit("e2fsck encontrou problemas:\n" + fsck.stdout[-2000:])
        print("  e2fsck: sem erros")

        copy_range(bootp, dst, boot_off, boot_size, to_image=True)
        copy_range(rootp, dst, root_off, root_size, to_image=True)
        sha = run("sha256sum", dst).split()[0]
        open(dst + ".sha256", "w").write(f"{sha}  {os.path.basename(dst)}\n")
        print(f"Imagem pronta: {dst}\nSHA-256: {sha}")
    finally:
        shutil.rmtree(stage, ignore_errors=True)


if __name__ == "__main__":
    main()
