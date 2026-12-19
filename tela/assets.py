#!/usr/bin/env python3
"""Imagens da tela da Neptune 4 Max (retrato, 272x480) e o layout usado pelo cliente Python.

A tela só guarda imagens e fontes. O cliente desenha tudo que muda pela serial:
  - fundo da página:    pic 0,0,<imagem fundo>
  - textos:             xstr (sta=0 recorta o fundo, então o texto não deixa rastro)
  - botão pressionado ou selecionado: xpic recortando a mesma área da imagem "press"
  - barras:             fill (trilho e progresso)
  - toque:              sendxy=1 -> 0x67 x y estado; o cliente decide qual botão foi
Não há componentes no editor; só imagens (na ordem dos números) e 4 fontes.

Saída em PASTA_SAIDA:
  NN-<pagina>-fundo.png / NN-<pagina>-press.png   imagens, NN = id na tela
  NN-extras.png                                    variações de botões (ex.: Retomar)
  previa/<pagina>.png e previa/prancha.png         conferência com textos de exemplo
  layout.json                                      posições de tudo, para o cliente
  fonteN-caracteres.txt                            caracteres de cada fonte

Uso: assets.py PASTA_FONTES_INTER PASTA_SAIDA
"""
import json
import math
import os
import sys

from PIL import Image

import esboco as e
from esboco import BG, DANGER, HOT, LINE, MUTED, OK, PANEL, PANEL2, TEXT, H, W, Page

e.FONTS = sys.argv[1] if len(sys.argv) > 1 else "fontes"
OUT = sys.argv[2] if len(sys.argv) > 2 else "build/imagens"
A = e.ACCENTS["ciano"]
AMARELO = (255, 196, 61)
VERMELHO_ESCURO = (52, 24, 27)
CIANO_ESCURO = (20, 46, 44)

BASE = (" !\"#$%&'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`"
        "abcdefghijklmnopqrstuvwxyz{|}~ÁÀÂÃÉÊÍÓÔÕÚÜÇáàâãéêíóôõúüç°●•·…×–—")
NUMEROS = "0123456789-+.,:%° /"

# Fontes geradas no editor (altura em pixels). O gerador da TJC desenha a fonte
# com a altura da célula = ascendente + descendente; no Inter isso é 1,21 em.
FONTES = {
    0: dict(nome="Inter Medium", altura=16, peso="m", arquivo="inter16", chars=BASE,
            uso="textos pequenos"),
    1: dict(nome="Inter + 加粗", altura=56, peso="b", arquivo="inter56", chars=NUMEROS,
            uso="temperaturas do Início"),
    2: dict(nome="Inter + 加粗", altura=24, peso="b", arquivo="inter24", chars=BASE,
            uso="valores e nomes"),
    3: dict(nome="Inter + 加粗", altura=40, peso="b", arquivo="inter40", chars=NUMEROS,
            uso="temperaturas e altura do bico"),
}
EM = 1.21
MINUSCULAS = []          # textos fixos que começam com minúscula (o gerador avisa)


def rgb565(c):
    r, g, b = c
    return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)


def mix(c1, c2, k):
    return tuple(int(a + (b - a) * k) for a, b in zip(c1, c2))


def tela_font(fid):
    f = FONTES[fid]
    return e.font(f["peso"], f["altura"] / EM)


def largura(fid, txt):
    return tela_font(fid).getlength(txt) / e.S


def cor_press(fill):
    """Estado pressionado/selecionado: preenchimento e borda."""
    if fill == A:
        return mix(A, (255, 255, 255), .3), (255, 255, 255)
    if fill in (VERMELHO_ESCURO, DANGER):
        return mix(VERMELHO_ESCURO, DANGER, .45), DANGER
    return mix(fill if fill != BG else PANEL, A, .22), A


class P(Page):
    """Página que desenha a parte fixa e registra o que o cliente desenha."""

    def __init__(self, nome, press=False):
        super().__init__(A)
        self.nome, self.press = nome, press
        self.textos, self.botoes, self.barras, self.minis, self.sinais = [], [], [], [], []

    # ---- partes dinâmicas ----
    def t(self, n, x, y, w, h, f, cor, al, ex):
        self.textos.append(dict(n=n, x=round(x), y=round(y), w=round(w), h=h, f=f, cor=cor, al=al, ex=ex))

    def b(self, n, x, y, w, h, fill=PANEL, r=10, outline=None, sel=False):
        """Botão: desenha o fundo (normal ou pressionado); o conteúdo vem depois."""
        if self.press:
            pf, po = cor_press(fill)
            self.box(x, y, w, h, fill=pf, r=r, outline=po)
        else:
            self.box(x, y, w, h, fill=fill, r=r, outline=outline)
        # área que o xpic recorta: cobre todo o desenho (coordenadas fracionárias e a
        # borda de 1 px em x+w e y+h), senão a borda do selecionado sai cortada
        x0, y0 = math.floor(x), math.floor(y)
        self.botoes.append(dict(n=n, x=x0, y=y0, w=math.ceil(x + w) + 1 - x0, h=math.ceil(y + h) + 1 - y0, sel=sel))

    def barra(self, n, x, y, w, h, cor, frac):
        self.barras.append(dict(n=n, x=round(x), y=round(y), w=round(w), h=round(h), cor=cor, fundo=PANEL2,
                                frac=frac))

    def mini(self, n, x, y, lado, comp):
        """Miniatura do arquivo: o espaço fica com um cubo genérico até o cliente desenhar."""
        self.box(x, y, lado, lado, fill=(20, 22, 27), r=8)
        self.thumb(x + lado * .1, y + lado * .1, lado * .8, LINE)
        # o decodificador JPG da TJC só funciona com lados múltiplos de 16 (46 e 116 saíam
        # listrados; 176 ok): o componente usa o múltiplo de 16 mais próximo, centrado no slot
        cl = int(round(lado / 16) * 16)
        cx, cy = round(x + (lado - cl) / 2), round(y + (lado - cl) / 2)
        self.minis.append(dict(n=n, x=round(x), y=round(y), w=round(lado), h=round(lado), comp=comp,
                               cx=cx, cy=cy, cl=cl))

    def sinal(self, n, x, y):
        self.sinais.append(dict(n=n, x=round(x), y=round(y)))

    def label(self, x, y, s, peso, tam, fill=TEXT, anchor="la"):
        if s[:1].islower():
            MINUSCULAS.append(f"{self.nome}: '{s}'")
        self.text(x, y, s, e.font(peso, tam), fill=fill, anchor=anchor)

    # ---- blocos ----
    def statusbar(self):
        """Retrato: nome à esquerda, estado no meio, hora à direita (o IP fica no Menu/Rede)."""
        f = e.font("b", 12)
        self.text(8, 14, "N4 Max", f, anchor="lm")
        px = round(8 + f.getlength("N4 Max") / e.S + 8)
        self.box(px, 4, 118, 20, fill=PANEL2, r=10)
        self.t("status", px, 6, 118, 16, 0, OK, "centro", "● Imprimindo")
        self.t("hora", W - 48, 6, 40, 16, 0, TEXT, "dir", "14:32")

    def topo(self, titulo, info=None, titulo_dinamico=False):
        """Topo das páginas internas: botão voltar + título + informação à direita."""
        f = e.font("b", 13)
        tw = 200 if titulo_dinamico else f.getlength(titulo) / e.S
        self.b("voltar", 2, 2, 38 + tw, 24, fill=BG, r=12)
        self.ic_back(18, 14, 14, TEXT)
        if titulo_dinamico:
            self.t("titulo", 32, 6, tw, 16, 0, TEXT, "esq", titulo)
        else:
            self.text(32, 14, titulo, f, anchor="lm")
        if info:
            # retrato: a informação fica numa linha própria, abaixo do título
            self.t("info", 8, 30, W - 16, 16, 0, MUTED, "esq", info)

    def icone(self, nome, cx, cy, t, c):
        getattr(self, "ic_" + nome)(cx, cy, t, c)

    def menos_mais(self, prefixo, xs, y, w, h, cor=TEXT, fill=PANEL2, t=16):
        for bx, ic in zip(xs, ("minus", "plus")):
            self.b(f"{prefixo}_{'menos' if ic == 'minus' else 'mais'}", bx, y, w, h, fill=fill, r=8)
            self.icone(ic, bx + w / 2, y + h / 2, t, cor)

    def chips(self, prefixo, x, y, w, itens, sel, h=28):
        cw = (w - (len(itens) - 1) * 6) / len(itens)
        for k, s in enumerate(itens):
            cx = x + k * (cw + 6)
            self.b(f"{prefixo}{k}", cx, y, cw, h, fill=PANEL2, r=8, sel=k == sel)
            self.label(cx + cw / 2, y + h / 2, s, "s", 10.5, anchor="mm")


# ---------------------------------------------------------------- páginas

def inicio(p):
    p.statusbar()
    # cartões de temperatura empilhados (largura toda)
    for y, icon, label, n in ((32, "nozzle", "Bico", "bico"), (142, "bed", "Mesa", "mesa")):
        p.b("card_" + n, 8, y, W - 16, 102)
        p.icone(icon, 30, y + 22, 20, HOT)
        p.label(48, y + 15, label, "m", 12, fill=MUTED)
        p.t(n, 20, y + 32, 140, 56, 1, TEXT, "esq", "215°" if n == "bico" else "60°")
        p.t(n + "_alvo", 160, y + 64, 92, 16, 0, MUTED, "dir", "Alvo 215°" if n == "bico" else "Alvo 60°")
        p.barra(n + "_barra", 20, y + 88, W - 40, 6, HOT, 1.0)
    # 4 botões em grade 2x2
    bw, bh, y0 = (W - 16 - 8) / 2, 106, 252
    for k, (n, icon, label) in enumerate((("imprimir", "play", "Imprimir"), ("mover", "move", "Mover"),
                                          ("temperatura", "thermo", "Temperatura"), ("menu", "menu", "Menu"))):
        x, y = 8 + (k % 2) * (bw + 8), y0 + (k // 2) * (bh + 8)
        p.b(n, x, y, bw, bh)
        p.icone(icon, x + bw / 2, y + bh * .4, 24, A)
        p.label(x + bw / 2, y + bh - 24, label, "m", 12, anchor="ma")


# botões de baixo do Imprimindo (o Retomar das extras usa o mesmo tamanho)
IMP_BW, IMP_BH = (272 - 16 - 8) / 2, 46


def botao_pausa(p, x, y, w, h, retomar=False):
    icon, label = ("play", "Retomar") if retomar else ("pause", "Pausar")
    p.icone(icon, x + 24, y + h / 2, 16, A)
    p.label(x + 42, y + h / 2, label, "s", 12, anchor="lm")


def imprimindo(p):
    p.statusbar()
    p.mini("mini", 8, 32, 112, "ep0")
    x0, wd = 128, W - 128 - 8
    p.t("arquivo", x0, 34, wd, 16, 0, TEXT, "esq", "Suporte_celular")
    p.t("pct", x0, 58, wd, 24, 2, A, "esq", "62%")
    p.barra("progresso", x0, 92, wd, 8, A, .62)
    p.t("fim", x0, 110, wd, 16, 0, MUTED, "esq", "Fim 15:56")
    # 3 linhas de informação: rótulo e detalhe à esquerda, valor grande à direita
    for k, (n, icon, label, val, sub) in enumerate((("restante", "clock", "Restante", "1h 24m", "Total 3h 10m"),
                                                    ("camada", "layers", "Camada", "45/210", "Z 9,00 mm"),
                                                    ("veloc", "speed", "Velocidade", "100%", "180 mm/s"))):
        y = 152 + k * 50
        p.box(8, y, W - 16, 44)
        p.icone(icon, 24, y + 14, 14, MUTED)
        p.label(36, y + 14, label, "m", 10, fill=MUTED, anchor="lm")
        p.t(n + "_sub", 16, y + 24, 112, 16, 0, MUTED, "esq", sub)
        p.t(n, 128, y + 10, 128, 24, 2, TEXT, "dir", val)
    # temperaturas lado a lado
    cw = (W - 16 - 8) / 2
    for x, icon, label, n, cur, alvo in ((8, "nozzle", "Bico", "bico", "215°", "/215°"),
                                         (8 + cw + 8, "bed", "Mesa", "mesa", "60°", "/60°")):
        p.b("card_" + n, x, 304, cw, 62)
        p.icone(icon, x + 18, 320, 16, HOT)
        p.label(x + 32, 320, label, "m", 10, fill=MUTED, anchor="lm")
        p.t(n, x + 10, 334, 62, 24, 2, TEXT, "esq", cur)
        p.t(n + "_alvo", x + 72, 340, cw - 80, 16, 0, MUTED, "esq", alvo)
    # 4 botões em grade 2x2
    for k, (n, icon, label, col, fill) in enumerate((("pausar", "pause", "Pausar", A, PANEL),
                                                     ("ajustes", "tune", "Ajustes", A, PANEL),
                                                     ("luz", "light", "Luz", A, PANEL),
                                                     ("cancelar", "stop", "Cancelar", DANGER, VERMELHO_ESCURO))):
        x, y = 8 + (k % 2) * (IMP_BW + 8), 374 + (k // 2) * (IMP_BH + 6)
        p.b(n, x, y, IMP_BW, IMP_BH, fill=fill)
        if n == "pausar":
            botao_pausa(p, x, y, IMP_BW, IMP_BH)
        else:
            p.icone(icon, x + 24, y + IMP_BH / 2, 16, col)
            p.label(x + 42, y + IMP_BH / 2, label, "s", 12, fill=col if col == DANGER else TEXT, anchor="lm")


def arquivos(p):
    p.topo("Arquivos", "43 arquivos")
    exemplos = (("Suporte_celular_PETG", "1h 24m  ·  PETG  ·  4,2 m"), ("LeafLampv2_PETG", "2h 46m  ·  PETG  ·  9,8 m"),
                ("Manto_PLA", "6h 45m  ·  PLA  ·  21,3 m"), ("Cube_PLA", "10m 12s  ·  PLA  ·  0,6 m"),
                ("Vaso_espiral", "3h 02m  ·  PLA  ·  12,1 m"), ("Engrenagem_PETG", "45m  ·  PETG  ·  2,0 m"))
    for k, (nome, det) in enumerate(exemplos):
        y = 52 + k * 70
        p.b(f"linha{k}", 8, y, 248, 64)
        p.mini(f"mini{k}", 13, y + 8, 48, f"ep{2 + k}")
        p.t(f"nome{k}", 68, y + 13, 160, 16, 0, TEXT, "esq", nome)
        p.t(f"det{k}", 68, y + 35, 160, 16, 0, MUTED, "esq", det)
        p.ic_chev(242, y + 32, 16, MUTED)
    p.barra("rolagem", 261, 52, 5, 414, MUTED, .25)


def confirmar(p):
    p.topo("Imprimir?")
    p.mini("mini", 48, 34, 176, "ep1")
    p.t("nome", 8, 218, 256, 24, 2, TEXT, "centro", "Suporte_celular_PETG")
    for k, (n, lab, val) in enumerate((("tempo", "Tempo estimado", "1h 24m"), ("filamento", "Filamento", "PETG · 4,2 m · 12 g"),
                                       ("altura", "Altura", "38,4 mm · 210 camadas"),
                                       ("fatiador", "Fatiador", "OrcaSlicer"))):
        y = 252 + k * 36
        p.label(16, y, lab, "m", 9.5, fill=MUTED)
        p.t(n, 16, y + 13, 240, 16, 0, TEXT, "esq", val)
    p.b("voltar2", 8, 408, 100, 62, fill=PANEL2)
    p.label(58, 439, "Voltar", "s", 13, anchor="mm")
    p.b("imprimir", 116, 408, 148, 62, fill=A)
    p.ic_play(150, 439, 18, BG)
    p.label(168, 439, "Imprimir", "b", 14, fill=BG, anchor="lm")


def menu(p):
    p.topo("Menu", "Pronta  ·  192.168.1.100")
    tiles = (("filamento", "spool", "Filamento", "Carregar / Descarregar"),
             ("calibracao", "level", "Calibração", "Malha, z-offset, shaper"),
             ("ventoinhas", "fan", "Ventoinhas", "Peça e placa"),
             ("luz", "light", "Luz", "Topo e cabeçote"),
             ("rede", "wifi", "Rede", "Wi-Fi e IP"),
             ("macros", "bolt", "Macros", "Comandos prontos"),
             ("motores", "motor_off", "Motores", "Desligar motores"),
             ("sistema", "gear", "Sistema", "Versões, reiniciar"))
    tw, th = (W - 16 - 8) / 2, 98
    for k, (n, icon, label, sub) in enumerate(tiles):
        x, y = 8 + (k % 2) * (tw + 8), 52 + (k // 2) * (th + 8)
        p.b(n, x, y, tw, th, sel=n == "luz")
        p.icone(icon, x + tw / 2, y + 30, 24, A)
        p.label(x + tw / 2, y + 54, label, "s", 12, anchor="ma")
        p.label(x + tw / 2, y + 74, sub, "r", 8.5, fill=MUTED, anchor="ma")


def linha_ajuste(p, n, icon, label, y, val, x=8, w=256, h=50):
    p.box(x, y, w, h)
    p.icone(icon, x + 18, y + h / 2, 16, A)
    p.label(x + 34, y + 9, label, "m", 10, fill=MUTED)
    p.t(n, x + 34, y + 22, 76, 24, 2, TEXT, "esq", val)
    p.menos_mais(n, (x + w - 98, x + w - 50), y + 6, 42, 38)


def ajustes(p):
    p.topo("Ajustes", "Imprimindo  ·  camada 45/210")
    p.box(8, 52, 256, 210, outline=A)
    p.ic_nozzle_z(28, 70, 16, A)
    p.label(46, 62, "Altura do bico", "s", 13)
    p.label(46, 78, "Z-offset ao vivo", "r", 9.5, fill=MUTED)
    p.t("zoffset", 18, 96, 236, 40, 3, TEXT, "centro", "+0,050")
    p.t("zsalvo", 18, 138, 236, 16, 0, MUTED, "centro", "Salvo: 1,340 mm")
    for x, icon, label, n in ((18, "minus", "Baixar", "z_baixar"), (140, "plus", "Subir", "z_subir")):
        p.b(n, x, 160, 114, 44, fill=PANEL2)
        p.icone(icon, x + 28, 182, 20, A)
        p.label(x + 48, 182, label, "s", 12, anchor="lm")
    p.label(18, 212, "Passo", "m", 10, fill=MUTED)
    p.chips("passo", 18, 228, 236, ("0,01", "0,025", "0,05", "0,1"), 1, h=26)
    for k, (n, icon, label, val) in enumerate((("velocidade", "speed", "Velocidade", "100%"),
                                               ("fluxo", "spool", "Fluxo", "100%"),
                                               ("ventoinha", "fan", "Ventoinha", "100%"))):
        linha_ajuste(p, n, icon, label, 270 + k * 56, val)
    p.b("salvar_z", 8, 438, 256, 38, fill=CIANO_ESCURO)
    p.label(136, 450, "Salvar altura", "s", 12, fill=A, anchor="mm")
    p.label(136, 466, "Disponível ao fim da impressão", "r", 8.5, fill=MUTED, anchor="mm")


def temperaturas(p):
    p.topo("Temperaturas", "Pronta")
    for y, icon, label, n, cur, alvo in ((52, "nozzle", "Bico", "bico", "23°", "200°"),
                                         (182, "bed", "Mesa", "mesa", "25°", "60°")):
        p.box(8, y, 256, 122)
        p.icone(icon, 30, y + 20, 18, HOT)
        p.label(48, y + 13, label, "m", 12, fill=MUTED)
        p.t(n, 22, y + 32, 150, 40, 3, TEXT, "esq", cur)
        p.label(250, y + 52, "Atual", "m", 10, fill=MUTED, anchor="rm")
        p.box(18, y + 76, 236, 40, fill=PANEL2, r=8)
        p.label(28, y + 80, "Alvo", "m", 9.5, fill=MUTED)
        p.t(n + "_alvo", 28, y + 91, 100, 24, 2, TEXT, "esq", alvo)
        p.menos_mais(n + "_alvo", (162, 208), y + 80, 40, 32, cor=A, fill=PANEL, t=14)
    p.label(8, 316, "Predefinições", "m", 10, fill=MUTED)
    bw = (W - 16 - 8) / 2
    for k, (n, name, val) in enumerate((("pla", "PLA", "200° / 60°"), ("petg", "PETG", "240° / 80°"),
                                        ("abs", "ABS", "250° / 100°"), ("desligar", "Desligar", "0° / 0°"))):
        x, y = 8 + (k % 2) * (bw + 8), 332 + (k // 2) * 76
        off = n == "desligar"
        p.b(n, x, y, bw, 68, fill=VERMELHO_ESCURO if off else PANEL)
        p.label(x + bw / 2, y + 26, name, "b", 15, fill=DANGER if off else TEXT, anchor="mm")
        p.label(x + bw / 2, y + 50, val, "m", 10, fill=MUTED, anchor="mm")


def mover(p):
    p.topo("Mover", "X 128,0   Y 128,0   Z 10,00")
    cx, cy, k = 136, 146, 62
    p.box(8, 52, 256, 188)
    for n, dx, dy, lab in (("y_mais", 0, -1, "Y+"), ("y_menos", 0, 1, "Y−"), ("x_menos", -1, 0, "X−"),
                           ("x_mais", 1, 0, "X+")):
        bx, by = cx + dx * k - 26, cy + dy * k - 26
        p.b(n, bx, by, 52, 52, fill=PANEL2, r=10)
        p.label(bx + 26, by + 26, lab, "b", 13, anchor="mm")
    p.b("home_xy", cx - 26, cy - 26, 52, 52, fill=CIANO_ESCURO, r=26)
    p.label(cx, cy - 5, "XY", "s", 10, fill=A, anchor="mm")
    p.label(cx, cy + 9, "Home", "r", 8, fill=A, anchor="mm")
    p.box(8, 248, 256, 70)
    p.b("z_menos", 18, 256, 74, 54, fill=PANEL2, r=10)
    p.label(55, 276, "Z−", "b", 15, anchor="mm")
    p.label(55, 296, "Desce", "r", 8.5, fill=MUTED, anchor="mm")
    p.b("z_mais", 180, 256, 74, 54, fill=PANEL2, r=10)
    p.label(217, 276, "Z+", "b", 15, anchor="mm")
    p.label(217, 296, "Sobe", "r", 8.5, fill=MUTED, anchor="mm")
    p.label(136, 268, "Z (mm)", "m", 9.5, fill=MUTED, anchor="mm")
    p.t("z", 96, 278, 80, 16, 0, TEXT, "centro", "10,00")
    p.label(8, 334, "Passo (mm)", "m", 10, fill=MUTED, anchor="lm")
    p.chips("passo", 8, 346, 256, ("0,1", "1", "10", "50"), 2, h=30)
    for n, ic, lab, x, y, w in (("home_tudo", "move", "Home tudo", 8, 384, 124),
                                ("home_z", "level", "Home Z", 140, 384, 124),
                                ("motores", "motor_off", "Desligar motores", 8, 434, 256)):
        p.b(n, x, y, w, 42)
        p.icone(ic, x + 22, y + 21, 18, A)
        p.label(x + 40, y + 21, lab, "s", 12, anchor="lm")


def filamento(p):
    p.topo("Filamento", "Sensor: filamento presente")
    p.box(8, 52, 256, 70)
    p.ic_nozzle(30, 87, 22, HOT)
    p.label(50, 60, "Temperatura do bico", "m", 10, fill=MUTED)
    p.t("bico", 50, 74, 200, 24, 2, TEXT, "esq", "238° / 240°")
    p.barra("bico_barra", 50, 106, 200, 5, HOT, .97)
    p.chips("material", 8, 130, 256, ("PLA 200°", "PETG 240°", "ABS 250°"), 1, h=34)
    for y, n, ic, lab, sub in ((172, "carregar", "spool", "Carregar", "Aquece, empurra 20 mm e purga"),
                               (264, "descarregar", "back", "Descarregar", "Aquece, purga e recolhe 70 mm")):
        p.b(n, 8, y, 256, 84)
        p.icone(ic, 42, y + 42, 30, A)
        p.label(74, y + 40, lab, "b", 17, anchor="ls")
        p.label(74, y + 50, sub, "r", 9, fill=MUTED)
    p.label(8, 358, "Extrusão manual", "m", 10, fill=MUTED)
    p.chips("extrudar", 8, 374, 256, ("−20", "−10", "+10", "+20"), -1, h=38)
    p.b("sensor", 8, 424, 256, 46, fill=PANEL2, r=8)
    p.t("sensor_txt", 12, 439, 248, 16, 0, OK, "centro", "Sensor: ligado")


def calibracao(p):
    p.topo("Calibração", "Pronta")
    tiles = (("malha", "menu", "Malha da mesa", "9×9, sonda", "9×9 · 0,197 mm"),
             ("zoffset", "nozzle_z", "Z-offset", "Com papel", "1,340 mm"),
             ("shaper", "speed", "Input shaper", "2 acelerômetros", "X 57 · Y 26 Hz"),
             ("velocidade", "bolt", "Velocidade", "TEST_SPEED", "—"),
             ("pid_bico", "nozzle", "PID do bico", "A 200°", "Calibrado"),
             ("pid_mesa", "bed", "PID da mesa", "A 60°", "Calibrado"))
    tw, th = (W - 16 - 8) / 2, 130
    for k, (n, ic, lab, sub, st) in enumerate(tiles):
        x, y = 8 + (k % 2) * (tw + 8), 52 + (k // 2) * (th + 8)
        p.b(n, x, y, tw, th)
        p.icone(ic, x + 24, y + 26, 14 if ic == "nozzle_z" else 20, A)
        p.label(x + 12, y + 48, lab, "s", 12)
        p.label(x + 12, y + 68, sub, "r", 9, fill=MUTED)
        p.box(x + 8, y + 92, tw - 16, 28, fill=PANEL2, r=8)
        p.t(n + "_st", x + 10, y + 98, tw - 20, 16, 0, OK if "Calibrado" in st else TEXT, "centro", st)


def rede(p):
    p.topo("Rede", "IP 192.168.1.100")
    exemplos = (("MinhaRede", "Conectada", OK), ("Visitantes", "Protegida", MUTED), ("Vizinho_5G", "Protegida", MUTED),
                ("Rede_aberta", "Aberta", MUTED), ("Casa", "Protegida", MUTED))
    for k, (nome, st, cor) in enumerate(exemplos):
        y = 52 + k * 54
        p.b(f"rede{k}", 8, y, 256, 48, sel=k == 0)
        p.sinal(f"sinal{k}", 20, y + 17)
        p.t(f"nome{k}", 50, y + 7, 200, 16, 0, TEXT, "esq", nome)
        p.t(f"st{k}", 50, y + 25, 200, 16, 0, cor, "esq", st)
    p.b("buscar", 8, 326, 124, 70)
    p.ic_level(70, 350, 22, A)
    p.label(70, 380, "Buscar", "s", 11, anchor="mm")
    p.b("outra", 140, 326, 124, 70)
    p.ic_wifi(202, 344, 22, A)
    p.label(202, 380, "Outra", "s", 11, anchor="mm")
    p.t("cabo", 8, 408, 256, 16, 0, MUTED, "esq", "Cabo: conectado (10.0.0.5)")
    p.label(8, 440, "Ao conectar, a rede fica salva", "r", 9, fill=MUTED, anchor="lm")
    p.label(8, 456, "e volta a ser usada ao reiniciar.", "r", 9, fill=MUTED, anchor="lm")


TECLAS = ("qwertyuiop", "asdfghjkl", "zxcvbnm")


def teclado(p):
    p.topo('Senha de "Visitantes"', titulo_dinamico=True)
    p.box(8, 34, 256, 40, fill=PANEL2, r=8, outline=A)
    p.t("senha", 18, 42, 236, 24, 2, TEXT, "esq", "••••••••")
    p.b("conectar", 8, 82, 256, 40, fill=A, r=8)
    p.label(136, 102, "Conectar", "s", 12, fill=BG, anchor="mm")
    kw, kh, g = (256 - 9 * 2.6) / 10, 60, 2.6
    for r, keys in enumerate(TECLAS):
        off = (10 - len(keys)) * (kw + g) / 2
        for c, ch in enumerate(keys):
            x, y = 8 + off + c * (kw + g), 132 + r * (kh + 6)
            p.b(f"k{r}{c}", x, y, kw, kh, r=5)
            p.t(f"t{r}{c}", x + 1, y + 22, kw - 2, 16, 0, TEXT, "centro", ch)
    y = 132 + 3 * (kh + 6)
    for n, x, w, lab in (("shift", 8, 50, "⇧"), ("modo", 62, 50, None), ("espaco", 116, 88, "Espaço"),
                         ("apagar", 208, 56, None)):
        p.b(n, x, y, w, kh, fill=PANEL2, r=5)
        if n == "apagar":
            ic_backspace(p, x + w / 2, y + kh / 2, 24, TEXT)
        elif lab:
            p.text(x + w / 2, y + kh / 2, lab, e.font("m", 11) if lab != "⇧" else e.font("m", 16), anchor="mm")
        else:
            p.t("modo_txt", x + 4, y + 22, w - 8, 16, 0, TEXT, "centro", "123")


def ic_backspace(p, cx, cy, t, c):
    """Tecla apagar: etiqueta com ponta à esquerda e um X dentro."""
    w, h = t, t * .66
    pts = [(cx - w * .5, cy), (cx - w * .22, cy - h / 2), (cx + w * .5, cy - h / 2),
           (cx + w * .5, cy + h / 2), (cx - w * .22, cy + h / 2), (cx - w * .5, cy)]
    p.line(pts, c, w=1.8)
    xc, k = cx + w * .1, h * .22
    p.line([(xc - k, cy - k), (xc + k, cy + k)], c, w=1.8)
    p.line([(xc - k, cy + k), (xc + k, cy - k)], c, w=1.8)


def sistema(p):
    p.topo("Sistema", "Ligada há 3 h 12 min")
    info = (("klipper", "Klipper", "v0.14.0-8"), ("moonraker", "Moonraker", "v0.11.0"),
            ("voyager", "Voyager UI", "v0.38.78"), ("tela", "Tela", "N4 Max - Tela v1.0"),
            ("so", "Sistema", "Armbian 26.11 · Debian 13"), ("temps", "Processadores", "RK3328 · STM32F401"))
    p.box(8, 52, 256, 226)
    for k, (n, lab, val) in enumerate(info):
        y = 60 + k * 36
        p.label(20, y, lab, "m", 10, fill=MUTED)
        p.t(n, 20, y + 13, 236, 16, 0, TEXT, "esq", val)
    bw = (W - 16 - 8) / 2
    for k, (n, ic, lab, col, fill) in enumerate((("reiniciar_klipper", "level", "Reiniciar Klipper", TEXT, PANEL),
                                                 ("reiniciar_firmware", "bolt", "Reiniciar firmware", TEXT, PANEL),
                                                 ("reiniciar_host", "gear", "Reiniciar impressora", TEXT, PANEL),
                                                 ("desligar", "power", "Desligar", DANGER, VERMELHO_ESCURO))):
        x, y = 8 + (k % 2) * (bw + 8), 286 + (k // 2) * 96
        p.b(n, x, y, bw, 88, fill=fill)
        p.icone(ic, x + bw / 2, y + 32, 22, col if col == DANGER else A)
        p.label(x + bw / 2, y + 64, lab, "s", 10.5, fill=col, anchor="mm")


def ventoinhas(p):
    p.topo("Ventoinhas", "O G-code pode mudar ao imprimir")
    p.box(8, 52, 256, 112)
    p.ic_fan(30, 76, 22, A)
    p.label(52, 62, "Peça", "s", 12.5)
    p.label(52, 82, "Resfriamento (M106)", "r", 9, fill=MUTED)
    p.t("peca", 180, 66, 74, 24, 2, TEXT, "dir", "100%")
    bw = (236 - 3 * 6) / 4
    for j, (sn, lab) in enumerate((("desl", "0%"), ("menos", None), ("mais", None), ("max", "100%"))):
        bx = 18 + j * (bw + 6)
        p.b(f"peca_{sn}", bx, 110, bw, 44, fill=PANEL2, r=8)
        if lab:
            p.label(bx + bw / 2, 132, lab, "s", 10.5, anchor="mm")
        else:
            p.icone("minus" if sn == "menos" else "plus", bx + bw / 2, 132, 14, TEXT)
    p.box(8, 172, 256, 112)
    p.ic_fan(30, 196, 22, A)
    p.label(52, 182, "Placa", "s", 12.5)
    p.label(52, 202, "De 30% a 100%", "r", 9, fill=MUTED)
    p.t("placa", 136, 186, 118, 24, 2, TEXT, "dir", "47° · 100%")
    for j, (sn, lab) in enumerate((("auto", "Automática"), ("max", "Sempre ligada"))):
        bx = 18 + j * 121
        p.b(f"placa_{sn}", bx, 230, 115, 44, fill=PANEL2, r=8, sel=sn == "auto")
        p.label(bx + 57.5, 252, lab, "s", 10.5, anchor="mm")
    p.b("desligar_todas", 8, 296, 256, 44, fill=VERMELHO_ESCURO)
    p.label(136, 318, "Desligar ventoinha de peça", "s", 12, fill=DANGER, anchor="mm")


def macros(p):
    p.topo("Macros", "1/2  ·  deslize para ver mais")
    exemplos = ("CLEAN_NOZZLE", "CALIBRAR_INPUT_SHAPER", "PARK_PRINT", "PA_TORRE", "TEST_SPEED",
                "QUERY_PROBE", "M600", "G29")
    for k, m in enumerate(exemplos):
        y = 52 + k * 52
        p.b(f"macro{k}", 8, y, 256, 46)
        p.ic_bolt(28, y + 23, 16, A)
        p.t(f"nome{k}", 46, y + 15, 210, 16, 0, TEXT, "esq", m)


def dialogo(p, base, titulo, corpo, botoes, cor):
    """Alerta sobre uma página escurecida: título fixo, até 6 linhas de texto e botões empilhados."""
    q = P(base.__name__)
    base(q)
    p.im = Image.blend(q.im, Image.new("RGB", q.im.size, (0, 0, 0)), .6)
    p.d = e.ImageDraw.Draw(p.im)
    p.box(16, 90, 240, 300, fill=PANEL, outline=cor)
    p.box(16, 90, 240, 6, fill=cor, r=3)
    p.label(136, 120, titulo, "b", 15, fill=cor, anchor="mm")
    for k, linha in enumerate(corpo):
        p.t(f"linha{k}", 28, 140 + k * 19, 216, 16, 0, TEXT, "centro", linha)
    for k, (n, lab, fill, fg) in enumerate(botoes):
        y = 284 + k * 50
        p.b(n, 32, y, 208, 42, fill=fill)
        p.label(136, y + 21, lab, "s", 12.5, fill=fg, anchor="mm")


def alerta_cancelar(p):
    dialogo(p, imprimindo, "Cancelar a impressão?",
            ("Suporte_celular_PETG", "62% concluído", "A mesa vem para a frente", "e o aquecimento desliga.", "", ""),
            (("nao", "Continuar imprimindo", PANEL2, TEXT), ("sim", "Sim, cancelar", DANGER, TEXT)), DANGER)


def alerta_filamento(p):
    dialogo(p, imprimindo, "Fim de filamento",
            ("A impressão foi pausada", "na camada 45.", "Troque o filamento e", "toque em Retomar.", "", ""),
            (("carregar", "Carregar filamento", PANEL2, TEXT), ("retomar", "Retomar", A, BG)), (255, 170, 60))


def alerta_erro(p):
    dialogo(p, inicio, "Parada de emergência",
            ("O Klipper desligou os motores", "e o aquecimento.", "Motivo: o bico não aquece",
             "como esperado (Heater", "extruder not heating at", "expected rate)"),
            (("detalhes", "Ver detalhes", PANEL2, TEXT), ("reiniciar", "Reiniciar firmware", DANGER, TEXT)), DANGER)


PAGINAS = (("inicio", inicio), ("imprimindo", imprimindo), ("arquivos", arquivos), ("confirmar", confirmar),
           ("menu", menu), ("ajustes", ajustes), ("temperaturas", temperaturas), ("mover", mover),
           ("filamento", filamento), ("calibracao", calibracao), ("rede", rede), ("teclado", teclado),
           ("sistema", sistema), ("ventoinhas", ventoinhas), ("macros", macros),
           ("alerta_cancelar", alerta_cancelar), ("alerta_filamento", alerta_filamento), ("alerta_erro", alerta_erro))


def splash(p):
    """Tela de abertura: é a imagem da page0 no editor, aparece assim que a tela liga."""
    cx, cy = W / 2, 170
    for k in range(24, 0, -1):                     # brilho suave do ciano atrás do logo
        r = 30 + k * 9
        p.d.ellipse([(cx - r * 1.6) * e.S, (cy - r) * e.S, (cx + r * 1.6) * e.S, (cy + r) * e.S],
                    fill=mix(BG, A, .10 * (1 - k / 24) ** 1.5))
    impressora_cartesiana(p, cx, 150, 40)
    f = e.font("b", 34)
    w1, w2 = f.getlength("N4 ") / e.S, f.getlength("MAX") / e.S
    x0 = cx - (w1 + w2) / 2
    p.text(x0, 236, "N4 ", f, anchor="lm")
    p.text(x0 + w1, 236, "MAX", f, fill=A, anchor="lm")
    p.label(cx, 266, "Klipper  ·  Moonraker  ·  Voyager", "m", 10, fill=MUTED, anchor="mm")
    # a barra de carregamento é desenhada (animada) pelo cliente: não vai na imagem
    p.t("msg", 16, 330, W - 32, 16, 0, MUTED, "centro", "Iniciando…")
    p.label(W / 2, 460, "By Sander Ethx", "s", 10, fill=mix(MUTED, A, .35), anchor="mm")


def impressora_cartesiana(p, cx, cy, s):
    """Impressora de mesa móvel (Neptune) isométrica: base, pórtico em U invertido com
    o eixo X e o cabeçote, mesa sobre o trilho Y e uma peça com a camada de cima quente."""
    def iso(x, y, z):
        return cx + (x - y) * .866 * s, cy + (x + y) * .5 * s - z * s

    def seg(a, b, cor, w=1.6):
        p.line([iso(*a), iso(*b)], cor, w=w)

    def face(pts, cor):
        p.poly([iso(*q) for q in pts], cor)

    fraco, medio = mix(BG, A, .30), mix(BG, A, .62)
    # base
    face([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], mix(BG, A, .12))
    for a, b in (((-1, -1, 0), (1, -1, 0)), ((1, -1, 0), (1, 1, 0)), ((1, 1, 0), (-1, 1, 0)), ((-1, 1, 0), (-1, -1, 0))):
        seg(a, b, fraco)
    # mesa (desliza em Y)
    face([(-.8, -.55, .12), (.8, -.55, .12), (.8, .75, .12), (-.8, .75, .12)], mix(BG, A, .35))
    # peça impressa
    face([(-.2, -.05, .12), (.2, -.05, .12), (.2, .3, .12), (-.2, .3, .12)], medio)
    face([(-.2, .3, .12), (.2, .3, .12), (.2, .3, .45), (-.2, .3, .45)], mix(BG, A, .5))
    face([(.2, -.05, .12), (.2, .3, .12), (.2, .3, .45), (.2, -.05, .45)], mix(BG, A, .42))
    face([(-.2, -.05, .45), (.2, -.05, .45), (.2, .3, .45), (-.2, .3, .45)], HOT)
    # pórtico: dois montantes e a viga do X
    for x in (-1, 1):
        seg((x, .1, 0), (x, .1, 1.7), A, w=2.4)
    seg((-1, .1, 1.7), (1, .1, 1.7), A, w=2.4)
    seg((-1, .1, 1.15), (1, .1, 1.15), medio, w=2)
    # cabeçote no eixo X
    hx = .05
    face([(hx - .16, .0, 1.25), (hx + .16, .0, 1.25), (hx + .16, .0, .95), (hx - .16, .0, .95)], A)
    seg((hx, .0, .95), (hx, .0, .6), A, w=2)


def icone_splash(p, cx, cy, r):
    """Impressão 3D + engenharia reversa: peça impressa (cubo com camadas) sob uma lupa."""
    k = r * .62                                    # cubo isométrico
    top = [(cx, cy - k), (cx + k, cy - k / 2), (cx, cy), (cx - k, cy - k / 2)]
    p.poly(top, mix(BG, A, .55))
    p.poly([(cx - k, cy - k / 2), (cx, cy), (cx, cy + k), (cx - k, cy + k / 2)], mix(BG, A, .30))
    p.poly([(cx, cy), (cx + k, cy - k / 2), (cx + k, cy + k / 2), (cx, cy + k)], mix(BG, A, .42))
    for j in range(1, 5):                          # linhas de camada nas laterais
        dy = k * j / 5
        p.line([(cx - k, cy - k / 2 + dy), (cx, cy + dy)], BG, w=1.1)
        p.line([(cx, cy + dy), (cx + k, cy - k / 2 + dy)], BG, w=1.1)
    lx, ly, lr = cx + k * .75, cy + k * .55, r * .48   # lupa
    p.circle(lx, ly, lr + 2.5, fill=BG)
    p.circle(lx, ly, lr, fill=mix(BG, A, .18), outline=A, w=2.4)
    p.line([(lx - lr * .45, ly - lr * .15), (lx - lr * .1, ly - lr * .5)], A, w=1.6)   # brilho
    a = lr * .72
    p.line([(lx + a, ly + a), (lx + a + r * .42, ly + a + r * .42)], A, w=4)


def zoffset(p):
    """Assistente de z-offset com papel (PROBE_CALIBRATE / TESTZ / ACCEPT)."""
    p.topo("Z-offset com papel", "Bico sobre o centro da mesa")
    p.box(8, 52, 256, 210)
    p.ic_nozzle_z(28, 70, 16, A)
    p.label(46, 70, "Ajuste com papel", "s", 13, anchor="lm")
    for k, linha in enumerate(("1. Coloque uma folha sob o bico.", "2. Suba ou baixe até o papel",
                               "    raspar levemente ao puxar.", "3. Toque em Aceitar.")):
        p.label(20, 94 + k * 16, linha, "r", 9.5, fill=MUTED, anchor="lm")
    p.label(136, 166, "Z atual (mm)", "m", 10, fill=MUTED, anchor="mm")
    p.t("z", 18, 176, 236, 40, 3, TEXT, "centro", "1,340")
    p.t("zsalvo", 18, 218, 236, 16, 0, MUTED, "centro", "Salvo: 1,340 mm")
    p.t("msg", 18, 238, 236, 16, 0, MUTED, "centro", "Aguardando o probe…")
    for x, n, icon, label in ((8, "z_baixar", "minus", "Baixar"), (140, "z_subir", "plus", "Subir")):
        p.b(n, x, 270, 124, 58, fill=PANEL2)
        p.icone(icon, x + 32, 299, 22, A)
        p.label(x + 54, 299, label, "s", 13, anchor="lm")
    p.label(8, 344, "Passo (mm)", "m", 10, fill=MUTED, anchor="lm")
    p.chips("passo", 8, 356, 256, ("0,01", "0,05", "0,1", "1"), 1, h=34)
    p.b("cancelar", 8, 404, 124, 66, fill=VERMELHO_ESCURO)
    p.label(70, 437, "Cancelar", "s", 12, fill=DANGER, anchor="mm")
    p.b("aceitar", 140, 404, 124, 66, fill=A)
    p.label(202, 437, "Aceitar", "b", 13, fill=BG, anchor="mm")


def alerta_z(p):
    """Depois da impressão (ou ao ligar): salvar o ajuste de altura feito durante a impressão."""
    dialogo(p, inicio, "Salvar altura do bico?",
            ("Durante a impressão o bico", "foi ajustado em +0,050 mm.", "Z-offset passa de 1,340",
             "para 1,290 mm.", "Salvar reinicia o Klipper", "por alguns segundos."),
            (("descartar", "Descartar", PANEL2, TEXT), ("salvar", "Salvar", A, BG)), A)


def alerta_retomar(p):
    """Ao ligar, depois de travamento/erro/queda de energia: o n4max-retomada gerou o RETOMAR_*."""
    dialogo(p, inicio, "Impressão interrompida",
            ("Grow Light for the Rail", "parou na camada 775 de 851", "(Z 108,56 mm).",
             "Confira se a peça está", "firme na mesa antes de", "retomar."),
            (("descartar", "Descartar", PANEL2, TEXT), ("retomar", "Retomar impressão", A, BG)), (255, 170, 60))


PAGINAS_EXTRAS = (("zoffset", zoffset), ("alerta_z", alerta_z), ("alerta_retomar", alerta_retomar))


def extras():
    """Imagem com variações de botões, recortadas com xpic (origem != destino)."""
    sprites = {}
    for press in (False, True):
        p = P("extras", press)
        p.b("retomar", 0, 0, IMP_BW, IMP_BH)
        botao_pausa(p, 0, 0, IMP_BW, IMP_BH, retomar=True)
        sprites[press] = p
    im = Image.new("RGB", (W * e.S, H * e.S), BG)
    bw, bh = math.ceil(IMP_BW) + 1, IMP_BH + 1
    im.paste(sprites[False].im.crop((0, 0, (bw + 1) * e.S, (bh + 1) * e.S)), (0, 0))
    im.paste(sprites[True].im.crop((0, 0, (bw + 1) * e.S, (bh + 1) * e.S)), (0, 60 * e.S))
    return im, {"retomar": dict(x=0, y=0, w=bw, h=bh), "retomar_press": dict(x=0, y=60, w=bw, h=bh)}


# ---------------------------------------------------------------- saída

def desenha_textos(p, textos):
    for c in textos:
        f = tela_font(c["f"])
        ax, x = {"esq": ("l", c["x"]), "centro": ("m", c["x"] + c["w"] / 2), "dir": ("r", c["x"] + c["w"])}[c["al"]]
        p.text(x, c["y"] + c["h"] / 2, c["ex"], f, fill=c["cor"], anchor=ax + "m")


def previa(fundo, press):
    p = P("previa")
    p.im = fundo.im.copy()
    p.d = e.ImageDraw.Draw(p.im)
    for b in fundo.botoes:
        if b["sel"]:
            box = tuple(v * e.S for v in (b["x"], b["y"], b["x"] + b["w"] + 1, b["y"] + b["h"] + 1))
            p.im.paste(press.im.crop(box), box[:2])
    for bar in fundo.barras:
        vertical = bar["h"] > bar["w"]
        p.box(bar["x"], bar["y"], bar["w"], bar["h"], fill=bar["fundo"], r=0)
        p.box(bar["x"], bar["y"], bar["w"] if vertical else bar["w"] * bar["frac"],
              bar["h"] * bar["frac"] if vertical else bar["h"], fill=bar["cor"], r=0)
    for s in fundo.sinais:
        for k in range(4):
            h = 4 + k * 3
            p.box(s["x"] + k * 5, s["y"] + 14 - h, 3, h, fill=A if k < 3 else LINE, r=0)
    desenha_textos(p, fundo.textos)
    return p


def checa(nome, textos):
    avisos = []
    # textos que se sobrepõem: redesenhar um apaga parte do outro
    for i, a in enumerate(textos):
        for b in textos[i + 1:]:
            if a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]:
                avisos.append(f"  {nome}: {a['n']} e {b['n']} se sobrepõem")
    for c in textos:
        w = largura(c["f"], c["ex"])
        if w > c["w"]:
            avisos.append(f"  {nome}.{c['n']}: '{c['ex']}' tem {w:.0f}px, cabe {c['w']}px")
        falta = set(c["ex"]) - set(FONTES[c["f"]]["chars"])
        if falta:
            avisos.append(f"  {nome}.{c['n']}: fonte {c['f']} não tem {''.join(sorted(falta))}")
    return avisos


def main():
    os.makedirs(os.path.join(OUT, "previa"), exist_ok=True)
    for fn in os.listdir(OUT):
        if fn.endswith(".png") or fn == "inicio.md":
            os.remove(os.path.join(OUT, fn))
    layout = {"tela": [W, H], "paginas": {}, "fontes": {}, "cores": {}}
    previas, avisos = [], []
    nomes = [f"{k}  {n}  (imagens {2 * k} e {2 * k + 1})" for k, (n, _) in enumerate(PAGINAS)]
    for k, (nome, fn) in enumerate(PAGINAS):
        fundo, press = P(nome), P(nome, press=True)
        fn(fundo)
        fn(press)
        fundo.save(os.path.join(OUT, f"{2 * k:02d}-{nome}-fundo.png"))
        press.save(os.path.join(OUT, f"{2 * k + 1:02d}-{nome}-press.png"))
        pv = previa(fundo, press)
        previas.append(Image.open(pv.save(os.path.join(OUT, "previa", f"{nome}.png"))))
        avisos += checa(nome, fundo.textos)

        # texto sobre um botão: quando o botão está pressionado ou selecionado, o
        # fundo do texto tem de ser recortado da imagem "press"
        for t in fundo.textos:
            cx, cy = t["x"] + t["w"] / 2, t["y"] + t["h"] / 2
            t["botao"] = next((b["n"] for b in fundo.botoes if b["x"] <= cx < b["x"] + b["w"]
                               and b["y"] <= cy < b["y"] + b["h"]), None)

        def cor(lst):
            return [dict(d, cor=rgb565(d["cor"]), **({"fundo": rgb565(d["fundo"])} if "fundo" in d else {}))
                    for d in lst]
        layout["paginas"][nome] = dict(fundo=2 * k, press=2 * k + 1, textos=cor(fundo.textos),
                                       botoes=fundo.botoes, barras=cor(fundo.barras), miniaturas=fundo.minis,
                                       sinais=fundo.sinais)
    im, sprites = extras()
    n_extras = 2 * len(PAGINAS)
    im.resize((W, H), Image.LANCZOS).save(os.path.join(OUT, f"{n_extras:02d}-extras.png"))
    layout["extras"] = dict(imagem=n_extras, sprites=sprites)
    # abertura: imagem logo após a extras, para não renumerar as outras
    sp = P("splash")
    splash(sp)
    sp.save(os.path.join(OUT, f"{n_extras + 1:02d}-splash.png"))
    previas.append(Image.open(previa(sp, sp).save(os.path.join(OUT, "previa", "splash.png"))))
    nomes.append(f"splash  (imagem {n_extras + 1}: pic da page0 no editor)")
    avisos += checa("splash", sp.textos)
    for t in sp.textos:
        t["botao"] = None
    layout["paginas"]["splash"] = dict(fundo=n_extras + 1, press=n_extras + 1, textos=cor(sp.textos), botoes=[],
                                       barras=[], miniaturas=[], sinais=[])
    # páginas acrescentadas depois: imagens no fim, para não renumerar as anteriores
    for k, (nome, fn) in enumerate(PAGINAS_EXTRAS):
        i = n_extras + 2 + 2 * k
        fundo, press = P(nome), P(nome, press=True)
        fn(fundo)
        fn(press)
        fundo.save(os.path.join(OUT, f"{i:02d}-{nome}-fundo.png"))
        press.save(os.path.join(OUT, f"{i + 1:02d}-{nome}-press.png"))
        previas.append(Image.open(previa(fundo, press).save(os.path.join(OUT, "previa", f"{nome}.png"))))
        nomes.append(f"{nome}  (imagens {i} e {i + 1})")
        avisos += checa(nome, fundo.textos)
        for t in fundo.textos:
            cx, cy = t["x"] + t["w"] / 2, t["y"] + t["h"] / 2
            t["botao"] = next((b["n"] for b in fundo.botoes if b["x"] <= cx < b["x"] + b["w"]
                               and b["y"] <= cy < b["y"] + b["h"]), None)
        layout["paginas"][nome] = dict(fundo=i, press=i + 1, textos=cor(fundo.textos), botoes=fundo.botoes,
                                       barras=cor(fundo.barras), miniaturas=fundo.minis, sinais=fundo.sinais)
    for fid, f in FONTES.items():
        fonte = tela_font(fid)
        layout["fontes"][fid] = dict(altura=f["altura"],
                                     larguras={ch: round(fonte.getlength(ch) / e.S, 2) for ch in f["chars"]})
        with open(os.path.join(OUT, f"fonte{fid}-caracteres.txt"), "w", encoding="utf-8") as fh:
            fh.write(f["chars"])
    layout["cores"] = {n: rgb565(c) for n, c in (("texto", TEXT), ("apagado", MUTED), ("ok", OK), ("quente", HOT),
                                                 ("ciano", A), ("perigo", DANGER), ("aviso", AMARELO),
                                                 ("painel", PANEL), ("painel2", PANEL2), ("fundo", BG),
                                                 ("linha", LINE))}
    with open(os.path.join(OUT, "layout.json"), "w", encoding="utf-8") as fh:
        json.dump(layout, fh, ensure_ascii=False, indent=1)
    # prancha para conferência: 3 colunas
    cols, pad = 3, 16
    rows = (len(previas) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * W + (cols + 1) * pad, rows * (H + 22) + (rows + 1) * pad), (40, 42, 48))
    d = e.ImageDraw.Draw(sheet)
    lab = e.font("s", 4.5)
    for k, im in enumerate(previas):
        x, y = pad + (k % cols) * (W + pad), pad + (k // cols) * (H + 22 + pad)
        rot = f"{k}  {PAGINAS[k][0]}  (imagens {2 * k} e {2 * k + 1})" if k < len(PAGINAS) else \
            f"splash  (imagem {n_extras + 1}: pic da page0 no editor)"
        d.text((x, y), rot, font=lab, fill=TEXT)
        sheet.paste(im, (x, y + 22))
    sheet.save(os.path.join(OUT, "previa", "prancha.png"))
    print(f"{len(PAGINAS) + len(PAGINAS_EXTRAS)} páginas + abertura, {n_extras + 2 + 2 * len(PAGINAS_EXTRAS)} imagens")
    avisos += sorted({f"  minúscula: {m}" for m in MINUSCULAS})
    avisos += [f"  minúscula: {p}.{t['n']}: '{t['ex']}'" for p, v in layout["paginas"].items()
               for t in v["textos"] if t["ex"][:1].islower() and p != "teclado"
               and t["n"] not in ("klipper", "moonraker", "voyager")
               and not t["n"].startswith("linha")]   # continuação de frase nos alertas
    print("\n".join(avisos) if avisos else "todos os textos cabem")


if __name__ == "__main__":
    main()
