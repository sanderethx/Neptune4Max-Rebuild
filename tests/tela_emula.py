#!/usr/bin/env python3
"""Emulador da tela TJC para conferir o que o cliente desenha, página a página.

Roda o cliente (n4maxtela.App) sem hardware, com um estado do Klipper (exemplo ou
capturado da impressora), executa os comandos que ele mandaria à tela (page0.pic,
xpic, xstr, fill) sobre as imagens do projeto e salva uma imagem por página.
Também aponta os textos que a TJC não desenharia: fonte mais alta que a caixa,
caractere ausente na fonte, texto mais largo que a caixa.

Uso: python3 tests/tela_emula.py [estado.json] [pasta_saida]
"""
import json
import os
import re
import sys

from PIL import Image, ImageDraw, ImageFont

AQUI = os.path.dirname(os.path.abspath(__file__))
TELA = os.path.join(AQUI, "..", "tela")
sys.argv += [""] * 2
ESTADO, SAIDA = sys.argv[1] or None, sys.argv[2] or "/tmp/tela_emula"
sys.argv = sys.argv[:1]
sys.path.insert(0, AQUI)
import tela_sim as ts  # noqa: E402  (monta o App falso; o teste de botões roda no import)

app = ts.app
IMG = os.path.join(TELA, "build", "imagens")
imgs = {int(f[:2]): Image.open(os.path.join(IMG, f)).convert("RGB") for f in os.listdir(IMG) if f.endswith(".png")}
FONTES = {0: ("Medium", 16), 1: ("Bold", 56), 2: ("Bold", 24), 3: ("Bold", 40)}
chars = {k: open(os.path.join(IMG, f"fonte{k}-caracteres.txt"), encoding="utf-8").read() for k in FONTES}
fontes = {k: ImageFont.truetype(os.path.join(TELA, "fontes", f"Inter-{p}.ttf"), round(a / 1.21)) for k, (p, a) in FONTES.items()}
avisos = []


def cor(c565):
    c = int(c565)
    return ((c >> 11 & 31) * 255 // 31, (c >> 5 & 63) * 255 // 63, (c & 31) * 255 // 31)


def executa(tela, cmds, pagina):
    for c in cmds:
        if c.startswith("page0.pic="):
            tela.paste(imgs[int(c.split("=")[1])])
        elif c.startswith("xpic "):
            x, y, w, h, sx, sy, i = map(int, c[5:].split(","))
            tela.paste(imgs[i].crop((sx, sy, sx + w, sy + h)), (x, y))
        elif c.startswith("fill "):
            x, y, w, h, k = map(int, c[5:].split(","))
            ImageDraw.Draw(tela).rectangle([x, y, x + w - 1, y + h - 1], fill=cor(k))
        elif c.startswith("xstr "):
            m = re.match(r'xstr (\d+),(\d+),(\d+),(\d+),(\d+),(\d+),(\d+),(\d),(\d),(\d),"(.*)"$', c)
            x, y, w, h, f, pco, bco, xc, yc, sta = map(int, m.groups()[:10])
            txt = m.group(11).replace('\\"', '"').replace("\\\\", "\\")
            tela.paste(imgs[bco].crop((x, y, x + w, y + h)), (x, y))
            if FONTES[f][1] > h:
                avisos.append(f"{pagina}: fonte {f} ({FONTES[f][1]}px) maior que a caixa ({h}px) em ({x},{y}): '{txt}' NÃO aparece")
                continue
            falta = set(txt) - set(chars[f]) - {" "}
            if falta:
                avisos.append(f"{pagina}: '{txt}' usa caracteres fora da fonte {f}: {''.join(sorted(falta))}")
            fn = fontes[f]
            tw = fn.getlength(txt)
            if tw > w + 1:
                avisos.append(f"{pagina}: '{txt}' ({tw:.0f}px) maior que a caixa ({w}px)")
            ax = {0: x, 1: x + (w - tw) / 2, 2: x + w - tw}[xc]
            ImageDraw.Draw(tela).text((ax, y + h / 2), txt, font=fn, fill=cor(pco), anchor="lm")


if ESTADO:
    st = json.load(open(ESTADO))["result"]["status"]
    app.st.clear()
    app.st.update(st)
os.makedirs(SAIDA, exist_ok=True)
quadros = []
for nome in app.lay["paginas"]:
    app.tela.cmds = []
    app.mostra(nome, empilha=False)
    app.desenha()
    tela = Image.new("RGB", tuple(app.lay["tela"]))
    executa(tela, app.tela.cmds, nome)
    tela.save(os.path.join(SAIDA, f"{nome}.png"))
    quadros.append((nome, tela))
cols, pad = 6, 10
W, H = app.lay["tela"]
rows = (len(quadros) + cols - 1) // cols
folha = Image.new("RGB", (cols * (W + pad) + pad, rows * (H + 20 + pad) + pad), (60, 60, 66))
d = ImageDraw.Draw(folha)
for k, (nome, im) in enumerate(quadros):
    x, y = pad + (k % cols) * (W + pad), pad + (k // cols) * (H + 20 + pad)
    d.text((x, y), nome, fill=(230, 230, 230), font=fontes[0])
    folha.paste(im, (x, y + 20))
folha.save(os.path.join(SAIDA, "todas.png"))
print(f"{len(quadros)} páginas em {SAIDA}")
for a in sorted(set(avisos)):
    print("  ", a)
