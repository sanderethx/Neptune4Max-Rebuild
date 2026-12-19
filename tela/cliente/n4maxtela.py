#!/usr/bin/env python3
"""n4max-tela: programa aberto da tela TJC da Neptune 4 Max (retrato, 272x480).

Derivado do sk1-tela (TwoTrees SK1); substitui o cliente fechado da Elegoo.

- Moonraker pelo socket unix (JSON-RPC terminado em 0x03), só biblioteca padrão.
- Tela TJC pela serial: as páginas são imagens; textos com xstr, botões com xpic,
  barras com fill; toque com sendxy (0x67 x y estado). Posições em layout.json,
  gerado por tela/assets.py junto com as imagens.

Uso: python3 n4maxtela.py [--layout layout.json] [--port /dev/ttyS1] [--sock moonraker.sock]
"""
import argparse
import asyncio
import json
import logging
import math
import os
import queue
import re
import struct
import subprocess
import threading
import time

import serial

VERSAO = "n4max-tela 1.0"
END = b"\xff\xff\xff"
TW_CAB = bytes.fromhex("3aa1bb447ffffe")      # cabeçalho dos pacotes do twfile
# textos com dados do usuário ou versões, que ficam como vieram (nome de arquivo, rede,
# macro, IP, senha, teclas, versões)
LIVRE = re.compile(r"^(ip|arquivo|nome\d?|senha|titulo|modo_txt|t\d\d|klipper|moonraker|voyager|linha[1-9])$")
GCODES = os.path.expanduser("~/printer_data/gcodes")
ESTADO = os.path.expanduser("~/printer_data/n4max-tela.json")   # ajuste de Z ainda não salvo
RETOMADA = os.path.expanduser("~/printer_data/retomada/estado.json")   # do serviço n4max-retomada
LETREIRO_PAUSA, LETREIRO_PASSO, LETREIRO_TICK = 1.5, 0.2, 0.125   # textos que não cabem (s)
FUNDO_MINI = {"ep0": (20, 22, 27), "ep1": (14, 16, 20)}   # cor em volta da miniatura; as demais: (26, 29, 35)
log = logging.getLogger("n4maxtela")
AQUI = os.path.dirname(os.path.abspath(__file__))

STATUS = {  # rótulo, cor (nome em layout["cores"])
    "standby": ("Pronta", "ok"), "printing": ("Imprimindo", "ciano"), "paused": ("Pausada", "aviso"),
    "complete": ("Concluída", "ok"), "cancelled": ("Cancelada", "apagado"), "error": ("Erro", "perigo"),
}
WPA = "/usr/sbin/wpa_cli"            # /usr/sbin não está no PATH do usuário mks
MATERIAIS = (("PLA", 200, 60), ("PETG", 240, 80), ("ABS", 250, 100))
MATERIAL_SEM_USO = 300   # s: aquecimento da página Filamento desliga sozinho sem uso
TECLAS = {"abc": ("qwertyuiop", "asdfghjkl", "zxcvbnm"),
          "123": ("1234567890", "@#$%&*-+=", "!?_.,:/")}
# macros que não fazem sentido tocar à mão (usadas pelo fatiador ou por outras macros)
MACROS_OCULTAS = {"G29", "M701", "M702", "PAUSE", "RESUME", "CANCEL_PRINT", "START_PRINT", "END_PRINT",
                  "INVERT", "M106", "M107", "M600", "ADAPTIVE_PURGE", "PARK_PRINT"}
TRADUCOES = (  # trechos de mensagens do Klipper -> português
    ("not heating at expected rate", "o aquecedor não esquenta como esperado"),
    ("Heater extruder", "bico"), ("Heater heater_bed", "mesa"),
    ("Lost communication with MCU", "perdeu comunicação com a placa"),
    ("Must home axis first", "faça o home dos eixos primeiro"),
    ("Move out of range", "movimento fora dos limites"),
    ("Extrude below minimum temp", "bico frio demais para extrudar"),
    ("Timer too close", "atraso de comunicação (Timer too close)"),
    ("Probe triggered prior to movement", "sensor da mesa acionado antes de descer"),
)
OBJETOS = {o: None for o in (
    "webhooks", "print_stats", "virtual_sdcard", "display_status", "pause_resume", "idle_timeout",
    "extruder", "heater_bed", "fan", "temperature_fan placa", "output_pin caselight", "output_pin luz_cabecote",
    "gcode_move", "toolhead", "motion_report", "filament_switch_sensor fila", "bed_mesh",
    "configfile", "manual_probe", "temperature_sensor mcu_placa_mae")}
PLACA_AUTO = 55          # alvo da ventoinha da placa no modo automático (n4max/mainboard.cfg)


def num(v, casas=1):
    return f"{v:.{casas}f}".replace(".", ",")


def traduz(msg):
    for en, pt in TRADUCOES:
        msg = msg.replace(en, pt)
    return msg


def gera_jpg(caminho, cl, lado, fundo):
    """Miniatura do fatiador -> JPG baseline de cl x cl (múltiplo de 16: o decodificador da TJC
    listra outros tamanhos), com a moldura do slot (lado x lado) centrada e a peça dentro."""
    import io
    from PIL import Image, ImageDraw
    k = 3                                          # desenha em 3x e reduz (cantos suaves)
    tela = Image.new("RGB", (cl * k, cl * k), fundo)
    o = (cl - lado) * k // 2                       # negativo quando a moldura é maior que o JPG
    ImageDraw.Draw(tela).rounded_rectangle([o, o, o + lado * k - 1, o + lado * k - 1], 8 * k, fill=(20, 22, 27))
    im = Image.open(caminho).convert("RGBA")
    util = min(cl, lado) * k
    m = max(3, lado // 16) * k
    im.thumbnail((util - 2 * m, util - 2 * m), Image.LANCZOS)
    tela.paste(im, ((cl * k - im.width) // 2, (cl * k - im.height) // 2), im)
    out = io.BytesIO()
    tela.resize((cl, cl), Image.LANCZOS).save(out, "JPEG", quality=88, progressive=False)
    return out.getvalue()


def duracao(s):
    s = int(max(0, s))
    h, m = divmod(s // 60, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m {s % 60:02d}s"


def sh(*cmd, timeout=10):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


# ------------------------------------------------------------------ tela (serial)

class Tela:
    """Serial com a TJC: escrita por fila (não trava o asyncio) e leitura em thread."""

    def __init__(self, port, loop, on_msg):
        self.port, self.loop, self.on_msg = port, loop, on_msg
        self.fila = queue.Queue()
        self.s = None
        self.tw = None
        self.trava = threading.Lock()        # abre() não fecha a porta no meio de uma escrita
        self.ultima_resposta = time.monotonic()
        threading.Thread(target=self._escritor, daemon=True).start()

    def abre(self):
        with self.trava:
            if self.s:
                self.s.close()
            self.s = serial.Serial(self.port, 9600, timeout=0.05)
            # o projeto inicia a 9600; "baud=" vale até a tela desligar
            self.s.write(END + b"baud=115200" + END)
            self.s.flush()
            time.sleep(0.6)
            self.s.baudrate = 115200
            self.s.reset_input_buffer()
        for c in ("bkcmd=2", "sendxy=1", "thup=1", "dim=100"):
            self.cmd(c)
        threading.Thread(target=self._leitor, args=(self.s,), daemon=True).start()

    def cmd(self, c):
        self.fila.put(c.encode("utf-8") + END)

    def arquivo(self, caminho, dados, depois=(), fim=None):
        """Envia um arquivo para a tela (twfile) na ordem da fila; 'depois' só vai se der certo."""
        self.fila.put(lambda: self._transfere(caminho, dados, depois, fim))

    def _escritor(self):
        while True:
            dado = self.fila.get()
            try:
                with self.trava:
                    if callable(dado):
                        dado()
                    elif self.s:
                        self.s.write(dado)
            except Exception as e:           # nunca deixar a thread morrer: a tela congelaria
                log.warning("serial: %r", e)
                time.sleep(1)

    def _espera(self, q, cond, timeout):
        buf, fim = b"", time.monotonic() + timeout
        while time.monotonic() < fim and not cond(buf):
            try:
                buf += q.get(timeout=max(0.01, fim - time.monotonic()))
            except queue.Empty:
                break
        return buf

    def _transfere(self, caminho, dados, depois, fim=None):
        """Protocolo twfile da TJC: 0xFE pronto, pacotes de até 4096 bytes com cabeçalho
        de 12 bytes (ID e tamanho little-endian), 0x05 por pacote, 0xFD no fim."""
        s = self.s
        if not s:
            return
        q = queue.Queue()
        self.tw = q                          # o leitor passa os bytes crus para cá
        ok = False
        try:
            s.write(f'twfile "{caminho}",{len(dados)}'.encode() + END)
            r = self._espera(q, lambda b: b"\xfe" + END in b or b"\x06" + END in b, 1.0)
            if b"\xfe" + END not in r:
                log.warning("twfile %s: tela recusou (%s)", caminho, r.hex(" "))
                return
            pid, i = 0, 0
            while i < len(dados):
                bloco = dados[i:i + 4096]
                for _ in range(3):
                    s.write(TW_CAB + struct.pack("<BHH", 0, pid, len(bloco)) + bloco)
                    r = self._espera(q, lambda b: len(b) > 0, 0.6)
                    if r[:1] in (b"\x05", b"\xfd"):
                        break
                    time.sleep(0.03)        # pausa >20 ms antes de reenviar o pacote
                else:
                    time.sleep(0.03)
                    s.write(TW_CAB + bytes.fromhex("00ffff0000"))   # aborta a transferência
                    log.warning("twfile %s: sem confirmação no pacote %d", caminho, pid)
                    return
                pid, i = pid + 1, i + len(bloco)
            if r[:1] != b"\xfd":
                self._espera(q, lambda b: b"\xfd" in b, 1.0)
            ok = True
        finally:
            time.sleep(0.05)
            self.tw = None
        if ok:
            for c in depois:
                s.write(c.encode("utf-8") + END)
            if fim:
                self.loop.call_soon_threadsafe(fim)

    def _leitor(self, s):
        buf = b""
        while s is self.s:
            try:
                dado = s.read(64)
            except (serial.SerialException, TypeError, AttributeError, OSError):
                return                       # porta fechada por abre() (reabertura): esta leitura acabou
            if self.tw is not None:
                if dado:
                    self.tw.put(dado)
                continue
            buf += dado
            while END in buf:
                msg, buf = buf.split(END, 1)
                if msg:
                    self.ultima_resposta = time.monotonic()
                    self.loop.call_soon_threadsafe(self.on_msg, msg)


# ------------------------------------------------------------------ moonraker

class Moonraker:
    def __init__(self, sock, on_status, on_evento):
        self.sock, self.on_status, self.on_evento = sock, on_status, on_evento
        self.w, self.ids, self.prox = None, {}, 1

    async def conecta(self):
        r, self.w = await asyncio.open_unix_connection(self.sock, limit=2 ** 22)
        asyncio.get_running_loop().create_task(self._le(r))
        await self.chama("server.connection.identify", client_name="n4max-tela", version=VERSAO,
                         type="display", url="https://github.com/")

    async def _le(self, r):
        try:
            while True:
                dado = await r.readuntil(b"\x03")
                m = json.loads(dado[:-1])
                if "id" in m and m["id"] in self.ids:
                    fut = self.ids.pop(m["id"])
                    if not fut.done():
                        fut.set_result(m)
                elif m.get("method") == "notify_status_update":
                    self.on_status(m["params"][0])
                elif "method" in m:
                    self.on_evento(m["method"], m.get("params") or [])
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        self.w = None
        for fut in self.ids.values():
            if not fut.done():
                fut.set_exception(ConnectionError("moonraker caiu"))
        self.ids.clear()
        self.on_evento("desconectado", [])

    async def chama(self, metodo, timeout=15, **params):
        if not self.w:
            raise ConnectionError("sem moonraker")
        i, self.prox = self.prox, self.prox + 1
        fut = asyncio.get_running_loop().create_future()
        self.ids[i] = fut
        self.w.write(json.dumps({"jsonrpc": "2.0", "method": metodo, "params": params, "id": i}).encode() + b"\x03")
        m = await asyncio.wait_for(fut, timeout)
        if "error" in m:
            raise RuntimeError(m["error"].get("message", str(m["error"])))
        return m.get("result")


# ------------------------------------------------------------------ aplicativo

class App:
    def __init__(self, a):
        self.lay = json.load(open(a.layout, encoding="utf-8"))
        self.cores = self.lay["cores"]
        self.st = {}                    # estado do Klipper (objetos assinados)
        self.pagina, self.pilha = None, []
        self.cache, self.sel, self.apertado = {}, set(), None
        self.rola = {}                  # slot -> letreiro do texto que não cabe (rolar())
        self.toque_ini = None
        self.passo_z, self.passo_mov = 0.025, 10
        self.material, self.mat_uso = None, 0.0    # material aquecido pela página Filamento
        self.z_hist = []                              # (tempo, Z) para calcular a camada
        self.passo_cal = 0.05
        self.ep_vis, self.ep_quer, self.jpg_cache = set(), {}, {}
        self.arquivos, self.meta, self.off_arq = [], {}, 0
        self.macros, self.off_mac = [], 0
        self.off_rede = 0
        self.rede_vis = []
        self.redes, self.rede_escolhida, self.senha, self.tec_modo, self.tec_shift = [], None, "", "abc", False
        self.tec_etapa, self.oculta = "senha", False   # "ssid": digitando o nome de uma rede oculta
        self.confirmar_em, self.aviso = {}, None
        self.ultimo_toque, self.apagada = time.monotonic(), False
        self.ja_alertou_filamento = False
        self.z_ajuste = float(self.carrega_estado().get("z_ajuste", 0) or 0)
        self.estava_imprimindo = False
        self.retomada_cache = (None, None)  # (mtime do estado.json do n4max-retomada, conteúdo)
        self.retomada_vista = None          # RETOMAR_* já oferecido nesta sessão
        self.args = a
        self.loop = asyncio.get_event_loop()
        self.tela = Tela(a.port, self.loop, self.msg_tela)
        self.mr = Moonraker(a.sock, self.status, self.evento)
        self.sujo = asyncio.Event()

    # ---------------- desenho

    def pg(self, nome=None):
        return self.lay["paginas"][nome or self.pagina]

    def mostra(self, nome, empilha=True):
        if empilha and self.pagina and self.pagina != nome and not self.pagina.startswith("alerta") \
                and self.pagina != "splash":
            self.pilha.append(self.pagina)
        for comp in self.ep_vis:            # miniaturas (componentes da page0) somem antes do fundo novo
            self.tela.cmd(f"vis {comp},0")
        self.ep_vis, self.ep_quer = set(), {}
        log.info("página %s", nome)
        self.pagina, self.cache, self.apertado, self.rola = nome, {}, None, {}
        p = self.pg()
        # fundo pela própria page0: quando a tela redesenha a página sozinha (vis de
        # componente), ela usa este fundo, e não a abertura
        self.tela.cmd(f"page0.pic={p['fundo']}")
        if nome == "splash":
            self.loop.create_task(self.anima_splash())
        self.sel = set()                    # o fundo novo apagou as seleções; desenha() refaz
        self.desenha()
        # Em retrato a TJC termina de pintar o fundo novo depois de já ter recebido os
        # textos e apaga parte deles; como o cache acha que já estão na tela, os valores
        # só voltavam quando mudavam (segundos depois). Repinta com os últimos valores
        # conhecidos logo após a troca de página.
        if nome != "splash":
            for atraso in (0.35, 1.2):
                self.loop.call_later(atraso, self._refaz_pagina, nome)

    def _refaz_pagina(self, nome):
        if self.pagina == nome and not self.toque_ini:
            self.refaz()

    def volta(self):
        destino = self.pilha.pop() if self.pilha else self.home()
        if destino in ("inicio", "imprimindo"):
            destino, self.pilha = self.home(), []
        self.mostra(destino, empilha=False)

    def home(self):
        return "imprimindo" if self.imprimindo() else "inicio"

    def botao(self, n):
        return next((b for b in self.pg()["botoes"] if b["n"] == n), None)

    def pinta_botao(self, n, estado):
        """estado: 'normal', 'press' (pressionado ou selecionado)."""
        b = self.botao(n)
        if not b:
            return
        p = self.pg()
        spr = self.sprite_de(n, estado)
        if spr:
            s = self.lay["extras"]["sprites"][spr]
            self.tela.cmd(f"xpic {b['x']},{b['y']},{s['w']},{s['h']},{s['x']},{s['y']},{self.lay['extras']['imagem']}")
        else:
            img = p["press"] if estado == "press" else p["fundo"]
            self.tela.cmd(f"xpic {b['x']},{b['y']},{b['w']},{b['h']},{b['x']},{b['y']},{img}")
        for t in p["textos"]:               # textos sobre o botão precisam ser refeitos
            if t["botao"] == n:
                self.cache.pop(("t", t["n"]), None)
        for g in p["sinais"]:                # e as barrinhas de sinal também
            if b["x"] <= g["x"] < b["x"] + b["w"] and b["y"] <= g["y"] < b["y"] + b["h"]:
                self.cache.pop(("s", g["n"]), None)

    def refaz(self):
        """Redesenha tudo que o cliente pinta (textos, seleções, barras, linhas vazias):
        a tela apaga isso quando redesenha a página sozinha."""
        self.cache, self.sel = {}, set()
        self.desenha()

    def minis_em(self, b):
        return [m for m in self.pg()["miniaturas"]
                if b["x"] <= m["x"] < b["x"] + b["w"] and b["y"] <= m["y"] < b["y"] + b["h"]]

    def mini(self, slot, arquivo):
        """Mostra a miniatura do G-code no componente de imagem externa (ep0..ep5) do slot."""
        m = next((m for m in self.pg()["miniaturas"] if m["n"] == slot), None)
        if not m or self.ep_quer.get(m["comp"], "") == arquivo:
            return
        comp = m["comp"]
        self.ep_quer[comp] = arquivo
        if comp in self.ep_vis:              # tira a anterior (a tela redesenha a página toda)
            self.ep_vis.discard(comp)
            self.tela.cmd(f"vis {comp},0")
            self.loop.call_soon(self.refaz)
        if arquivo:
            self.loop.create_task(self._carrega_mini(comp, m, arquivo, self.pagina))

    async def _carrega_mini(self, comp, m, arquivo, pagina):
        if not self.meta.get(arquivo):
            await self.carrega_meta(arquivo)
        thumbs = [t for t in (self.meta.get(arquivo) or {}).get("thumbnails") or [] if t.get("relative_path")]
        if not thumbs:
            return
        t = max(thumbs, key=lambda t: t.get("width", 0))
        caminho = os.path.join(GCODES, os.path.dirname(arquivo), t["relative_path"])
        chave = (caminho, m["cl"], m["w"], comp in FUNDO_MINI)
        dados = self.jpg_cache.get(chave)
        if dados is None:
            try:
                dados = await self.loop.run_in_executor(None, gera_jpg, caminho, m["cl"], m["w"],
                                                        FUNDO_MINI.get(comp, (26, 29, 35)))
            except Exception as e:
                log.info("miniatura %s: %s", arquivo, e)
                return
            self.jpg_cache[chave] = dados
        if self.pagina != pagina or self.ep_quer.get(comp) != arquivo:
            return                           # o usuário já saiu da página ou rolou a lista
        ram = f"ram/{comp}.jpg"
        self.tela.cmd(f'delfile "{ram}"')
        # mostrar o componente faz a tela redesenhar a página toda: depois refaz os textos
        self.tela.arquivo(ram, dados, (f'{comp}.path="{ram}"', f"vis {comp},1"), fim=self.refaz)
        self.ep_vis.add(comp)

    def sprite_de(self, n, estado):
        if self.pagina == "imprimindo" and n == "pausar" and self.pausado():
            return "retomar_press" if estado == "press" else "retomar"
        return None

    def seleciona(self, nomes):
        """Atualiza o conjunto de botões selecionados da página."""
        nomes = set(nomes)
        for n in self.sel - nomes:
            if n != self.apertado:
                self.pinta_botao(n, "normal")
        for n in nomes - self.sel:
            self.pinta_botao(n, "press")
        self.sel = nomes

    def largura(self, f, txt):
        w = self.lay["fontes"][str(f)]["larguras"]
        return sum(w.get(c, w.get("?", 8)) for c in txt)

    def texto(self, n, txt, cor=None):
        t = next((t for t in self.pg()["textos"] if t["n"] == n), None)
        if not t:
            return
        txt = str(txt)
        if not LIVRE.match(n):               # textos da tela começam com maiúscula
            txt = txt[:1].upper() + txt[1:]
        cor = self.cores[cor] if isinstance(cor, str) else (cor if cor is not None else t["cor"])
        chave = ("t", n)
        if self.cache.get(chave) == (txt, cor):
            return
        self.cache[chave] = (txt, cor)
        r = self.rola.get(n)
        if self.largura(t["f"], txt) <= t["w"]:
            self.rola.pop(n, None)
            self.xstr(t, txt, cor)
        elif r and (r["txt"], r["cor"]) == (txt, cor):
            self.xstr(t, self.janela(t, txt, r["i"]), cor, 0)   # cache limpo: refaz onde parou
        else:                                # não cabe: letreiro (rolar() avança a janela)
            self.rola[n] = {"txt": txt, "cor": cor, "i": 0, "prox": time.monotonic() + LETREIRO_PAUSA}
            self.xstr(t, self.janela(t, txt, 0), cor, 0)

    def xstr(self, t, txt, cor, al=None):
        p = self.pg()
        img = p["press"] if t["botao"] and (t["botao"] in self.sel or t["botao"] == self.apertado) else p["fundo"]
        if al is None:
            al = {"esq": 0, "centro": 1, "dir": 2}[t["al"]]
        esc = txt.replace("\\", "\\\\").replace('"', '\\"')
        self.tela.cmd(f'xstr {t["x"]},{t["y"]},{t["w"]},{t["h"]},{t["f"]},{cor},{img},{al},1,0,"{esc}"')

    def janela(self, t, txt, i):
        """Maior trecho de txt a partir do caractere i que cabe no slot."""
        j = i
        while j < len(txt) and self.largura(t["f"], txt[i:j + 1]) <= t["w"]:
            j += 1
        return txt[i:j]

    async def rolar(self):
        """Letreiro dos textos que não cabem: início parado, desliza 1 caractere por passo até
        mostrar o fim, para e volta ao começo. Um slot por vez, no máximo 1/LETREIRO_TICK
        comandos por segundo somando todos; parado durante twfile, toque e tela apagada."""
        while True:
            await asyncio.sleep(LETREIRO_TICK)
            if self.tela.tw is not None or self.toque_ini or self.apagada or not self.rola:
                continue
            try:
                self._rola_um()
            except Exception:
                log.exception("letreiro")
                self.rola = {}

    def _rola_um(self):
        """Avança o letreiro que está esperando há mais tempo (um xstr no máximo)."""
        agora = time.monotonic()
        n, r = min(self.rola.items(), key=lambda kv: kv[1]["prox"])
        if r["prox"] > agora:
            return
        t = next((t for t in self.pg()["textos"] if t["n"] == n), None)
        if not t or self.cache.get(("t", n)) != (r["txt"], r["cor"]):
            r["prox"] = agora + LETREIRO_PASSO   # slot apagado/escondido: espera o desenho refazer
            return
        txt = r["txt"]
        if self.largura(t["f"], txt[r["i"]:]) <= t["w"]:
            r["i"], r["prox"] = 0, agora + LETREIRO_PAUSA    # pausa no fim acabou: começo
        else:
            r["i"] += 1
            fim = self.largura(t["f"], txt[r["i"]:]) <= t["w"]
            r["prox"] = agora + (LETREIRO_PAUSA if fim else LETREIRO_PASSO)
        self.xstr(t, self.janela(t, txt, r["i"]), r["cor"], 0)

    def barra(self, n, frac, pos=None):
        b = next((b for b in self.pg()["barras"] if b["n"] == n), None)
        if not b:
            return
        frac = max(0.0, min(1.0, frac))
        chave = ("b", n)
        if self.cache.get(chave) == (round(frac, 3), pos):
            return
        self.cache[chave] = (round(frac, 3), pos)
        self.tela.cmd(f"fill {b['x']},{b['y']},{b['w']},{b['h']},{b['fundo']}")
        if b["h"] > b["w"]:             # rolagem: frac = tamanho visível, pos = início
            h = max(12, round(b["h"] * frac))
            y = b["y"] + round((b["h"] - h) * (pos or 0))
            self.tela.cmd(f"fill {b['x']},{y},{b['w']},{h},{b['cor']}")
        elif frac > 0:
            self.tela.cmd(f"fill {b['x']},{b['y']},{max(1, round(b['w'] * frac))},{b['h']},{b['cor']}")

    def n_linhas(self, prefixo):
        """Quantas linhas (prefixo0, prefixo1, ...) a página atual tem no layout."""
        nomes = {b["n"] for b in self.pg()["botoes"]}
        k = 0
        while f"{prefixo}{k}" in nomes:
            k += 1
        return k

    def paragrafo(self, frases, primeira=0):
        """Quebra as frases nas linhas linhaN dos alertas (largura vinda do layout)."""
        ts = sorted((t for t in self.pg()["textos"] if re.fullmatch(r"linha\d", t["n"])), key=lambda t: t["n"])
        linhas = []
        for fr in frases:
            atual = ""
            for p in fr.split():
                w = ts[min(len(linhas), len(ts) - 1)]["w"] if ts else 216
                if atual and self.largura(0, atual + " " + p) > w:
                    linhas.append(atual)
                    atual = p
                else:
                    atual = (atual + " " + p).strip()
            if atual:
                linhas.append(atual)
        for k in range(primeira, len(ts)):
            self.texto(f"linha{k}", linhas[k - primeira] if k - primeira < len(linhas) else "")

    def esconde(self, n):
        """Cobre um botão (linha vazia de lista) com a cor do fundo."""
        b = self.botao(n)
        chave = ("x", n)
        if b and not self.cache.get(chave):
            self.cache[chave] = True
            for m in self.minis_em(b):
                self.ep_quer[m["comp"]] = None
                if m["comp"] in self.ep_vis:
                    self.ep_vis.discard(m["comp"])
                    self.tela.cmd(f"vis {m['comp']},0")
                    self.loop.call_soon(self.refaz)
            self.tela.cmd(f"fill {b['x']},{b['y']},{b['w']},{b['h']},{self.cores['fundo']}")
            for t in self.pg()["textos"]:
                if t["botao"] == n:
                    self.cache[("t", t["n"])] = ("", None)
                    self.rola.pop(t["n"], None)

    def mostra_linha(self, n):
        if self.cache.pop(("x", n), None):
            self.pinta_botao(n, "press" if n in self.sel else "normal")

    def sinal(self, n, nivel):
        g = next((g for g in self.pg()["sinais"] if g["n"] == n), None)
        if not g or self.cache.get(("s", n)) == nivel:
            return
        self.cache[("s", n)] = nivel
        p = self.pg()
        img = p["press"] if f"rede{n[-1]}" in self.sel else p["fundo"]
        self.tela.cmd(f"xpic {g['x']},{g['y']},20,15,{g['x']},{g['y']},{img}")
        for k in range(4):
            if nivel < 0:
                break
            h = 4 + k * 3
            cor = self.cores["ciano"] if k < nivel else self.cores["linha"]
            self.tela.cmd(f"fill {g['x'] + k * 5},{g['y'] + 14 - h},3,{h},{cor}")

    # ---------------- estado

    def o(self, nome):
        return self.st.get(nome) or {}

    def klippy_ok(self):
        return self.o("webhooks").get("state") == "ready"

    def estado(self):
        return self.o("print_stats").get("state", "standby")

    def imprimindo(self):
        return self.estado() in ("printing", "paused")

    def pausado(self):
        return self.estado() == "paused"

    def status(self, dados):
        for obj, val in dados.items():
            self.st.setdefault(obj, {}).update(val)
        if self.imprimindo():                # guarda o ajuste de altura feito na impressão
            z = (self.o("gcode_move").get("homing_origin") or [0, 0, 0])[2]
            if abs(z - self.z_ajuste) > 1e-6:
                self.z_ajuste = z
                self.salva_estado()
        self.automatico()
        self.sujo.set()

    def carrega_estado(self):
        try:
            return json.load(open(ESTADO, encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def salva_estado(self):
        """O ajuste de Z é temporário no Klipper (some ao reiniciar): fica num arquivo até
        o usuário salvar ou descartar."""
        try:
            with open(ESTADO + ".tmp", "w", encoding="utf-8") as fh:
                json.dump({"z_ajuste": round(self.z_ajuste, 4)}, fh)
            os.replace(ESTADO + ".tmp", ESTADO)
        except OSError as e:
            log.warning("estado: %s", e)

    def retomada(self):
        """Retomada pendente (RETOMAR_*.gcode gerado pelo n4max-retomada e ainda na lista)."""
        try:
            mt = os.stat(RETOMADA).st_mtime
        except OSError:
            return None
        if self.retomada_cache[0] != mt:
            try:
                est = json.load(open(RETOMADA, encoding="utf-8"))
            except (OSError, ValueError):
                est = {}
            self.retomada_cache = (mt, est)
        est = self.retomada_cache[1]
        if est.get("ativo") and est.get("gerado") and os.path.exists(os.path.join(GCODES, est["gerado"])):
            return est
        return None

    def pergunta_z(self):
        return abs(self.z_ajuste) >= 0.0005 and not self.imprimindo() and self.klippy_ok()

    def evento(self, metodo, params):
        if metodo in ("notify_klippy_ready", "notify_klippy_shutdown", "notify_klippy_disconnected", "desconectado"):
            self.loop.create_task(self.reassina())
        elif metodo == "notify_gcode_response" and params:
            msg = str(params[0])
            if msg.startswith("!!") or msg.startswith("Error"):
                self.aviso = (traduz(msg.lstrip("!").strip()), time.monotonic() + 6)
                self.sujo.set()
        elif metodo == "notify_filelist_changed" and self.pagina == "arquivos":
            self.loop.create_task(self.carrega_arquivos())

    def automatico(self):
        """Troca de página por eventos: início/fim de impressão, erro, fim de filamento."""
        if not self.pagina:
            return
        wh = self.o("webhooks").get("state")
        if self.pagina == "splash" and wh == "ready":
            self.mostra(self.home(), empilha=False)
            if self.pergunta_z():            # ajuste de Z de uma impressão anterior, ainda não salvo
                self.mostra("alerta_z")
            return
        if self.estava_imprimindo and not self.imprimindo() and self.pergunta_z() \
                and self.pagina != "alerta_z":
            self.estava_imprimindo = False
            self.mostra("alerta_z")
            return
        self.estava_imprimindo = self.imprimindo()
        if wh in ("shutdown", "error") and self.pagina != "alerta_erro":
            self.mostra("alerta_erro")
            return
        if wh == "ready" and self.pagina == "alerta_erro":
            self.pilha = []
            self.mostra(self.home(), empilha=False)
            return
        if wh == "ready" and self.pagina == "inicio" and not self.imprimindo():
            r = self.retomada()
            if r and r["gerado"] != self.retomada_vista:   # oferece uma vez por arquivo gerado
                self.retomada_vista = r["gerado"]
                self.mostra("alerta_retomar")
                return
        ativo = self.o("manual_probe").get("is_active")
        if ativo and self.pagina != "zoffset":
            self.mostra("zoffset")
            return
        if not ativo and self.pagina == "zoffset":
            self.volta()
            return
        if self.pagina == "inicio" and self.imprimindo():
            self.mostra("imprimindo", empilha=False)
        elif self.pagina == "imprimindo" and not self.imprimindo():
            self.mostra("inicio", empilha=False)
        sensor = self.o("filament_switch_sensor fila")
        sem_fil = sensor.get("enabled") and sensor.get("filament_detected") is False
        if self.pausado() and sem_fil and not self.ja_alertou_filamento:
            self.ja_alertou_filamento = True
            self.mostra("alerta_filamento")
        if not self.pausado():
            self.ja_alertou_filamento = False

    async def reassina(self):
        await asyncio.sleep(1)
        try:
            info = await self.mr.chama("server.info")
            if info.get("klippy_state") == "ready":
                r = await self.mr.chama("printer.objects.subscribe", objects=OBJETOS)
                self.st = {}
                self.status(r["status"])
                lista = await self.mr.chama("printer.objects.list")
                self.macros = sorted(o.split(" ", 1)[1] for o in lista["objects"] if o.startswith("gcode_macro ")
                                     and not o.split(" ", 1)[1].startswith("_")
                                     and o.split(" ", 1)[1].upper() not in MACROS_OCULTAS)
            else:
                self.st.setdefault("webhooks", {})["state"] = info.get("klippy_state", "startup")
                self.st["webhooks"]["state_message"] = info.get("state_message", "")
                self.automatico()
                self.loop.call_later(3, lambda: self.loop.create_task(self.reassina()))
        except Exception as e:     # moonraker reiniciando
            log.info("aguardando moonraker: %s", e)
            self.st.setdefault("webhooks", {})["state"] = "startup"
            self.loop.call_later(3, lambda: self.loop.create_task(self.reconecta()))
        self.sujo.set()

    async def reconecta(self):
        if not self.mr.w:
            try:
                await self.mr.conecta()
            except OSError:
                self.loop.call_later(3, lambda: self.loop.create_task(self.reconecta()))
                return
        await self.reassina()

    def gcode(self, script):
        log.info("gcode: %s", script.replace("\n", " | "))
        self.loop.create_task(self._chama("printer.gcode.script", timeout=3600, script=script))

    def rpc(self, metodo, **kw):
        self.loop.create_task(self._chama(metodo, **kw))

    async def _chama(self, metodo, **kw):
        try:
            return await self.mr.chama(metodo, **kw)
        except Exception as e:
            log.info("%s: %s", metodo, e)
            self.aviso = (traduz(str(e)), time.monotonic() + 6)
            self.sujo.set()

    def confirma(self, chave):
        """Ações perigosas pedem um segundo toque em até 4 s."""
        if time.monotonic() < self.confirmar_em.get(chave, 0):
            self.confirmar_em.pop(chave)
            return True
        self.confirmar_em = {chave: time.monotonic() + 4}
        self.aviso = ("toque de novo para confirmar", time.monotonic() + 4)
        self.sujo.set()
        return False

    # ---------------- valores comuns

    def ip(self):
        for dev in ("wlan0", "eth0"):
            m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", sh("ip", "-4", "addr", "show", dev))
            if m:
                return m.group(1)
        return "sem rede"

    def pilula(self):
        wh = self.o("webhooks").get("state")
        if wh != "ready":
            return ("● Erro", "perigo") if wh in ("shutdown", "error") else ("● Iniciando", "apagado")
        est = self.estado()
        rot, cor = STATUS.get(est, ("Pronta", "ok"))
        ex = self.o("extruder")
        if est == "printing" and ex.get("target", 0) > 0 and ex.get("temperature", 0) < ex["target"] - 5:
            rot, cor = "Aquecendo", "quente"
        return "● " + rot, cor

    def info(self, padrao):
        if self.aviso and time.monotonic() < self.aviso[1]:
            msg = self.aviso[0]
            return msg[:1].upper() + msg[1:], "aviso"      # avisos sempre com inicial maiúscula
        return padrao, None

    def temp(self, obj):
        o = self.o(obj)
        return o.get("temperature", 0), o.get("target", 0)

    # ---------------- páginas

    def desenha(self):
        if not self.pagina:
            return
        getattr(self, "p_" + self.pagina)()

    def barra_status(self):
        txt, cor = self.pilula()
        self.texto("status", txt, cor)
        self.texto("hora", time.strftime("%H:%M"))

    def p_inicio(self):
        self.barra_status()
        for n, obj in (("bico", "extruder"), ("mesa", "heater_bed")):
            cur, alvo = self.temp(obj)
            self.texto(n, f"{cur:.0f}°")
            self.texto(n + "_alvo", f"alvo {alvo:.0f}°" if alvo else "desligado")
            self.barra(n + "_barra", cur / alvo if alvo else 0)
        self.seleciona(())

    def p_imprimindo(self):
        self.barra_status()
        ps, vs = self.o("print_stats"), self.o("virtual_sdcard")
        nome = ps.get("filename", "")
        if nome and nome not in self.meta:
            self.meta[nome] = {}
            self.loop.create_task(self.carrega_meta(nome))
        md = self.meta.get(nome, {})
        prog = self.o("display_status").get("progress") or vs.get("progress", 0)
        self.texto("arquivo", nome)
        self.mini("mini", nome or None)
        self.texto("pct", f"{prog * 100:.0f}%")
        self.barra("progresso", prog)
        dur = ps.get("print_duration", 0)
        est = md.get("estimated_time")
        rest = est * (1 - prog) if est else (dur / prog - dur if prog > 0.01 else 0)
        self.texto("restante", duracao(rest) if rest else "—")
        self.texto("fim", "Fim " + time.strftime("%H:%M", time.localtime(time.time() + rest)) if rest else "")
        total = est or (dur / prog if prog > 0.01 else 0)
        self.texto("restante_sub", f"Total {duracao(total)}" if total else "")
        info = ps.get("info") or {}
        cl, tl = self.camada()
        self.texto("camada", f"{cl or 0}/{tl}" if tl else "—")
        z = (self.o("gcode_move").get("gcode_position") or [0, 0, 0])[2]
        self.texto("camada_sub", f"Z {num(z, 2)} mm")
        self.texto("veloc", f"{self.o('gcode_move').get('speed_factor', 1) * 100:.0f}%")
        self.texto("veloc_sub", f"{self.o('motion_report').get('live_velocity', 0):.0f} mm/s")
        for n, obj in (("bico", "extruder"), ("mesa", "heater_bed")):
            cur, alvo = self.temp(obj)
            self.texto(n, f"{cur:.0f}°")
            self.texto(n + "_alvo", f"/{alvo:.0f}°")
        if self.cache.get(("pausa",)) != self.pausado():
            self.cache[("pausa",)] = self.pausado()
            self.pinta_botao("pausar", "normal")
        self.seleciona(["luz"] if self.o("output_pin caselight").get("value") else [])

    def camada(self):
        """(camada atual, total). Sem SET_PRINT_STATS_INFO no G-code o Klipper não
        sabe a camada: calcula pela altura Z e pela altura de camada do arquivo,
        usando o menor Z dos últimos 4 s (ignora os z-hops dos deslocamentos)."""
        info = self.o("print_stats").get("info") or {}
        md = self.meta.get(self.o("print_stats").get("filename", ""), {}) or {}
        tl = info.get("total_layer") or md.get("layer_count")
        cl = info.get("current_layer")
        lh = md.get("layer_height")
        if cl is None and lh and self.imprimindo():
            agora = time.monotonic()
            z = (self.o("gcode_move").get("gcode_position") or [0, 0, 0])[2]
            self.z_hist = [(t, v) for t, v in self.z_hist if agora - t < 4] + [(agora, z)]
            zmin = min(v for _, v in self.z_hist)
            fl = md.get("first_layer_height") or lh
            cl = 1 + max(0, round((zmin - fl) / lh))
            if tl:
                cl = min(cl, tl)
        return cl, tl

    async def carrega_meta(self, nome):
        try:
            self.meta[nome] = await self.mr.chama("server.files.metadata", filename=nome) or {}
        except Exception:
            pass
        self.sujo.set()

    async def carrega_arquivos(self):
        try:
            lista = await self.mr.chama("server.files.list", root="gcodes")
            self.arquivos = [f["path"] for f in sorted(lista, key=lambda f: -f.get("modified", 0))]
        except Exception as e:
            self.aviso = (str(e), time.monotonic() + 6)
        self.sujo.set()

    def p_arquivos(self):
        n = len(self.arquivos)
        self.texto("info", *self.info(f"{n} arquivo{'s' if n != 1 else ''}"))
        nl = self.n_linhas("linha")
        self.off_arq = max(0, min(self.off_arq, n - nl))
        for k in range(nl):
            i = self.off_arq + k
            if i >= n:
                self.esconde(f"linha{k}")
                continue
            self.mostra_linha(f"linha{k}")
            nome = self.arquivos[i]
            if nome not in self.meta:
                self.meta[nome] = {}
                self.loop.create_task(self.carrega_meta(nome))
            md = self.meta[nome]
            self.texto(f"nome{k}", re.sub(r"\.gcode$", "", os.path.basename(nome)))
            self.mini(f"mini{k}", nome)
            det = []
            if md.get("estimated_time"):
                det.append(duracao(md["estimated_time"]))
            if md.get("filament_type"):
                det.append(md["filament_type"].split(";")[0])
            if md.get("filament_total"):
                det.append(f"{num(md['filament_total'] / 1000)} m")
            self.texto(f"det{k}", "  ·  ".join(det) or os.path.dirname(nome) or " ")
        self.barra("rolagem", min(1, nl / n) if n else 1, self.off_arq / (n - nl) if n > nl else 0)
        self.seleciona(())

    def p_confirmar(self):
        nome = self.arquivo_escolhido
        self.mini("mini", nome)
        md = self.meta.get(nome, {})
        self.texto("nome", re.sub(r"\.gcode$", "", os.path.basename(nome)))
        self.texto("tempo", duracao(md["estimated_time"]) if md.get("estimated_time") else "—")
        fil = [x for x in (md.get("filament_type", "").split(";")[0],
                           f"{num(md['filament_total'] / 1000)} m" if md.get("filament_total") else "",
                           f"{md['filament_weight_total']:.0f} g" if md.get("filament_weight_total") else "") if x]
        self.texto("filamento", " · ".join(fil) or "—")
        alt = [f"{num(md['object_height'])} mm" if md.get("object_height") else "",
               f"{md['layer_count']} camadas" if md.get("layer_count") else ""]
        self.texto("altura", " · ".join(x for x in alt if x) or "—")
        self.texto("fatiador", " ".join(x for x in (md.get("slicer"), md.get("slicer_version")) if x) or "—")
        self.seleciona(())

    def p_menu(self):
        est, _ = self.pilula()
        self.texto("info", *self.info(f"{est[2:]}  ·  {self.ip_cache}"))
        self.seleciona(["luz"] if self.o("output_pin caselight").get("value") else [])

    def p_ajustes(self):
        info = self.o("print_stats").get("info") or {}
        rot = STATUS.get(self.estado(), ("Pronta",))[0]
        cl, tl = self.camada()
        cam = f"  ·  camada {cl}/{tl}" if tl and cl else ""
        self.texto("info", *self.info(rot + cam))
        gm = self.o("gcode_move")
        z = (gm.get("homing_origin") or [0, 0, 0])[2]
        self.texto("zoffset", ("+" if z >= 0 else "−") + num(abs(z), 3))
        salvo = self.o("configfile").get("settings", {}).get("probe", {}).get("z_offset")
        self.texto("zsalvo", f"Salvo: {num(salvo, 3)} mm" if salvo is not None else "")
        self.texto("velocidade", f"{gm.get('speed_factor', 1) * 100:.0f}%")
        self.texto("fluxo", f"{gm.get('extrude_factor', 1) * 100:.0f}%")
        self.texto("ventoinha", f"{self.o('fan').get('speed', 0) / self.cfg_fan_max() * 100:.0f}%")
        passos = (0.01, 0.025, 0.05, 0.1)
        self.seleciona([f"passo{passos.index(self.passo_z)}"])

    def p_temperaturas(self):
        self.texto("info", *self.info(self.pilula()[0][2:]))
        for n, obj in (("bico", "extruder"), ("mesa", "heater_bed")):
            cur, alvo = self.temp(obj)
            self.texto(n, f"{cur:.0f}°")
            self.texto(n + "_alvo", f"{alvo:.0f}°" if alvo else "desligado")
        self.seleciona(())

    def p_mover(self):
        pos = self.o("toolhead").get("position") or [0, 0, 0]
        homed = self.o("toolhead").get("homed_axes", "")
        txt = f"X {num(pos[0])}   Y {num(pos[1])}   Z {num(pos[2], 2)}" if homed else "eixos sem home"
        self.texto("info", *self.info(txt))
        self.texto("z", num(pos[2], 2) if "z" in homed else "—")
        self.seleciona([f"passo{(0.1, 1, 10, 50).index(self.passo_mov)}"])

    def p_filamento(self):
        s = self.o("filament_switch_sensor fila")
        if not s.get("enabled"):
            txt = "Sensor: desligado"
        else:
            txt = "Sensor: filamento presente" if s.get("filament_detected") else "Sensor: sem filamento"
        self.texto("info", *self.info(txt))
        cur, alvo = self.temp("extruder")
        self.texto("bico", f"{cur:.0f}° / {alvo:.0f}°" if alvo else f"{cur:.0f}° (desligado)")
        self.barra("bico_barra", cur / alvo if alvo else 0)
        self.texto("sensor_txt", "Sensor: ligado" if s.get("enabled") else "Sensor: desligado",
                   "ok" if s.get("enabled") else "apagado")
        # aquecimento escolhido aqui foi mudado por fora (Temperaturas, interface web, macro):
        # a página deixa de considerar o material ativo
        if self.material is not None and abs(alvo - MATERIAIS[self.material][1]) > 0.5 \
                and time.monotonic() - self.mat_uso > 3:      # 3 s: o Klipper ainda não informou o alvo novo
            self.material = None
        self.seleciona([f"material{self.material}"] if self.material is not None else [])

    def p_calibracao(self):
        self.texto("info", *self.info(self.pilula()[0][2:]))
        cfg = self.o("configfile").get("settings", {})
        pr = cfg.get("printer", {})
        self.texto("velocidade_st", f"{pr.get('max_velocity', 0):.0f} · {pr.get('max_accel', 0):.0f}")
        bm = self.o("bed_mesh")
        mat = bm.get("probed_matrix") or [[]]
        if mat and mat[0]:
            vals = [v for linha in mat for v in linha]
            self.texto("malha_st", f"{len(mat[0])}×{len(mat)} · {num(max(vals) - min(vals), 3)} mm")
        else:
            self.texto("malha_st", "sem malha")
        zo = cfg.get("probe", {}).get("z_offset")
        self.texto("zoffset_st", f"{num(zo, 3)} mm" if zo is not None else "—")
        sh_ = cfg.get("input_shaper", {})
        self.texto("shaper_st", f"X {sh_.get('shaper_freq_x', 0):.0f} · Y {sh_.get('shaper_freq_y', 0):.0f} Hz"
                   if sh_ else "não calibrado")
        for n, sec in (("pid_bico", "extruder"), ("pid_mesa", "heater_bed")):
            ok = cfg.get(sec, {}).get("control") == "pid"
            self.texto(n + "_st", "calibrado" if ok else "não calibrado", "ok" if ok else None)
        self.seleciona(())

    def p_sistema(self):
        up = float((open("/proc/uptime").read().split() or [0])[0])
        h, m = divmod(int(up) // 60, 60)
        self.texto("info", *self.info(f"ligada há {h} h {m} min"))
        v = self.versoes
        for n in ("klipper", "moonraker", "voyager"):
            self.texto(n, v.get(n, "—"))
        self.texto("tela", "N4 Max - Tela v1.0")
        self.texto("so", self.so)
        self.texto("temps", "RK3328 · STM32F401")      # host, placa-mãe
        self.seleciona(())

    async def carrega_versoes(self):
        self.versoes = {}
        try:
            r = await self.mr.chama("machine.update.status")
            # slot da tela -> nome no update_manager do Moonraker
            for n, um in (("klipper", "klipper"), ("moonraker", "moonraker"), ("voyager", "voyager-ui")):
                vi = r.get("version_info", {}).get(um, {})
                self.versoes[n] = re.sub(r"-0$", "", vi.get("version") or vi.get("full_version_string", "—"))
        except Exception:
            pass
        self.sujo.set()

    def p_ventoinhas(self):
        self.texto("info", *self.info("o G-code pode mudar ao imprimir"))
        self.texto("peca", f"{self.o('fan').get('speed', 0) / self.cfg_fan_max() * 100:.0f}%")
        pl = self.o("temperature_fan placa")
        self.texto("placa", f"{pl.get('temperature', 0):.0f}° · {pl.get('speed', 0) * 100:.0f}%")
        auto = abs(pl.get("target", PLACA_AUTO) - PLACA_AUTO) < 0.5
        self.seleciona(["placa_auto"] if auto else ["placa_max"])

    def p_macros(self):
        n, nl = len(self.macros), self.n_linhas("macro")
        pags = max(1, math.ceil(n / nl))
        self.off_mac = max(0, min(self.off_mac, (pags - 1) * nl))
        self.texto("info", *self.info(f"{self.off_mac // nl + 1}/{pags}" + ("  ·  deslize para ver mais" if pags > 1 else "")))
        for k in range(nl):
            i = self.off_mac + k
            if i >= n:
                self.esconde(f"macro{k}")
            else:
                self.mostra_linha(f"macro{k}")
                self.texto(f"nome{k}", self.macros[i])
        self.seleciona(())

    def p_rede(self):
        # lista normal, 4 por página, com a rede conectada em primeiro (reordena a cada
        # desenho: a conectada muda depois de uma conexão, sem nova busca)
        atual = self.ssid_atual
        self.redes.sort(key=lambda r: (r[0] != atual, -r[1]))
        nl = self.n_linhas("rede")
        pags = max(1, math.ceil(len(self.redes) / nl))
        self.off_rede = max(0, min(self.off_rede, (pags - 1) * nl))
        pag = f"  ·  {self.off_rede // nl + 1}/{pags} deslize" if pags > 1 else ""
        self.texto("info", *self.info(f"IP {self.ip_cache}{pag}"))
        vis = self.rede_vis = self.redes[self.off_rede:self.off_rede + nl]
        for k in range(nl):
            if k >= len(vis):
                self.esconde(f"rede{k}")
                continue
            self.mostra_linha(f"rede{k}")
            ssid, nivel, prot = vis[k]
            self.texto(f"nome{k}", ssid)
            self.texto(f"st{k}", "conectada" if ssid == atual else ("protegida" if prot else "aberta"),
                       "ok" if ssid == atual else "apagado")
            self.sinal(f"sinal{k}", nivel)
        eth = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", sh("ip", "-4", "addr", "show", "eth0"))
        self.texto("cabo", f"Cabo: conectado ({eth.group(1)})" if eth else "Cabo: desconectado")
        self.seleciona([f"rede{k}" for k, r in enumerate(vis) if r[0] == atual])

    def busca_redes(self):
        sh(WPA, "-i", "wlan0", "scan")
        time.sleep(3)
        redes = {}
        for linha in sh(WPA, "-i", "wlan0", "scan_results").splitlines()[1:]:
            c = linha.split("\t")
            if len(c) >= 5 and c[4] and "\\x00" not in c[4]:
                dbm = int(c[2])
                nivel = 4 if dbm > -55 else 3 if dbm > -67 else 2 if dbm > -75 else 1
                if c[4] not in redes or redes[c[4]][1] < nivel:
                    redes[c[4]] = (c[4], nivel, "WPA" in c[3] or "WEP" in c[3])
        self.redes = sorted(redes.values(), key=lambda r: (r[0] != self.ssid_atual, -r[1]))

    def p_teclado(self):
        if self.tec_etapa == "ssid":
            self.texto("titulo", "Nome da rede oculta")
            vis = self.senha
        else:
            self.texto("titulo", f'Senha de "{self.rede_escolhida}"')
            vis = "•" * max(0, len(self.senha) - 1) + self.senha[-1:]
        self.texto("senha", vis or " ")
        linhas = TECLAS[self.tec_modo]
        for r in range(3):
            for c in range(10):
                if self.botao(f"k{r}{c}") is None:
                    continue
                ch = linhas[r][c] if c < len(linhas[r]) else ""
                if not ch:
                    self.esconde(f"k{r}{c}")
                    continue
                self.mostra_linha(f"k{r}{c}")
                self.texto(f"t{r}{c}", ch.upper() if self.tec_shift else ch)
        self.texto("modo_txt", "abc" if self.tec_modo == "123" else "123")
        self.seleciona(["shift"] if self.tec_shift else [])

    def conecta_wifi(self, ssid, senha, oculta=False):
        def wpa(*a):
            return sh(WPA, "-i", "wlan0", *a).strip()
        i = wpa("add_network")
        if not i.isdigit():
            return "sem acesso ao Wi-Fi"
        wpa("set_network", i, "ssid", json.dumps(ssid))
        if oculta:
            wpa("set_network", i, "scan_ssid", "1")
        if senha:
            wpa("set_network", i, "psk", json.dumps(senha))
        else:
            wpa("set_network", i, "key_mgmt", "NONE")
        wpa("enable_network", i)
        wpa("select_network", i)
        for _ in range(20):
            time.sleep(1)
            if f"ssid={ssid}" in sh(WPA, "-i", "wlan0", "status"):
                # remove as outras redes salvas e grava a configuração
                for linha in wpa("list_networks").splitlines()[1:]:
                    nid = linha.split("\t")[0]
                    if nid != i:
                        wpa("remove_network", nid)
                wpa("save_config")
                for _ in range(20):             # espera o DHCP entregar o IP
                    if re.search(r"inet \d", sh("ip", "-4", "addr", "show", "wlan0")):
                        return None
                    time.sleep(1)
                return "conectada, mas a rede não entregou IP (DHCP)"
        wpa("remove_network", i)
        wpa("reconfigure")
        return "não conectou (senha?)"

    async def anima_splash(self):
        """Barra de carregamento animada (cobre a barra fina e parada da imagem)."""
        # tela em retrato 272x480: centrada, entre "Klipper · Moonraker · Voyager" (y 266) e a mensagem (y 330)
        w, h, seg = 160, 6, 50
        x0, y0 = (272 - w) // 2, 294
        fundo, cor = self.cores["painel2"], self.cores["ciano"]
        self.tela.cmd(f"fill {x0},{y0},{w},{h},{fundo}")
        t = 0.0
        while self.pagina == "splash":
            x = x0 + round((w - seg) * (1 - math.cos(t)) / 2)
            # só repinta as sobras do trilho dos dois lados: sem piscar
            if x > x0:
                self.tela.cmd(f"fill {x0},{y0},{x - x0},{h},{fundo}")
            self.tela.cmd(f"fill {x},{y0},{seg},{h},{cor}")
            if x + seg < x0 + w:
                self.tela.cmd(f"fill {x + seg},{y0},{x0 + w - x - seg},{h},{fundo}")
            t += 0.12
            await asyncio.sleep(0.05)

    def p_splash(self):
        if not self.mr.w:
            msg = "Aguardando o Moonraker…"
        elif self.o("webhooks").get("state") == "startup":
            msg = "Iniciando o Klipper…"
        else:
            msg = "Conectando…"
        self.texto("msg", msg)

    def p_alerta_cancelar(self):
        ps = self.o("print_stats")
        prog = self.o("display_status").get("progress", 0)
        self.paragrafo((re.sub(r'.gcode$', '', ps.get('filename', '')), f"{prog * 100:.0f}% concluído.",
                        "A mesa vem para a frente e o aquecimento desliga."))

    def p_alerta_filamento(self):
        cl = self.camada()[0]
        self.paragrafo((f"A impressão foi pausada na camada {cl}." if cl else "A impressão foi pausada.",
                        "Troque o filamento e toque em Retomar."))

    def p_alerta_z(self):
        z = self.z_ajuste
        salvo = self.o("configfile").get("settings", {}).get("probe", {}).get("z_offset")
        self.paragrafo((f"Durante a impressão o bico foi ajustado em {'+' if z >= 0 else '−'}{num(abs(z), 3)} mm.",
                        f"Z-offset passa de {num(salvo, 3)} para {num(salvo - z, 3)} mm." if salvo is not None else "",
                        "Salvar reinicia o Klipper por alguns segundos."))

    def p_alerta_retomar(self):
        r = self.retomada() or {}
        nome = re.sub(r"\.gcode$", "", os.path.basename(r.get("arquivo", "")))
        cl, tl, z = r.get("camada"), r.get("total"), r.get("z")
        onde = f"Parou na camada {cl} de {tl}" if cl and tl else f"Parou na camada {cl}" if cl else "Parou"
        altura = f"(Z {num(z, 2)} mm)." if z is not None else ""
        self.paragrafo((nome, onde, altura, "Confira se a peça está firme na mesa antes de retomar."))

    def p_alerta_erro(self):
        wh = self.o("webhooks")
        msg = traduz((wh.get("state_message") or "Klipper parado").strip().splitlines()[0])
        self.paragrafo(("O Klipper desligou os motores e o aquecimento.", "Motivo: " + msg))

    # ---------------- toque

    def msg_tela(self, msg):
        if len(msg) == 5 and msg[0] == 0x71 and self.toque_ini:
            y = int.from_bytes(msg[1:5], "little")      # resposta do "get tch1" durante o toque
            if y:
                self.toque_y = y
            return
        if len(msg) == 6 and msg[0] == 0x67:
            x, y, ev = msg[1] << 8 | msg[2], msg[3] << 8 | msg[4], msg[5]
            self.toque(x, y, ev)
        elif msg[:1] == b"\x88" or msg == b"\x00\x00\x00":
            log.info("tela reiniciou")           # liga a 9600 de novo: reabre tudo
            self.loop.call_later(1, self.reinicia_tela)

    def reinicia_tela(self):
        self.tela.abre()
        self.mostra(self.pagina or self.home(), empilha=False)

    def acha_botao(self, x, y):
        melhor, dist = None, 9
        for b in self.pg()["botoes"]:
            if self.cache.get(("x", b["n"])):
                continue
            dx = max(b["x"] - x, 0, x - (b["x"] + b["w"]))
            dy = max(b["y"] - y, 0, y - (b["y"] + b["h"]))
            d = max(dx, dy)
            if d < dist:
                melhor, dist = b["n"], d
        return melhor

    def toque(self, x, y, ev):
        self.ultimo_toque = time.monotonic()
        if self.apagada:
            if not ev:
                self.apagada = False
                self.tela.cmd("dim=100")
            return
        if ev:
            self.toque_ini = (x, y)
            self.toque_y = y
            self.loop.create_task(self.acompanha_toque())
            n = self.acha_botao(x, y)
            if n:
                self.apertado = n
                self.pinta_botao(n, "press")
                self.desenha()
            return
        n, self.apertado = self.apertado, None
        ini, self.toque_ini = self.toque_ini, None
        if ini and self.pagina in ("arquivos", "macros", "rede"):
            dy = self.toque_y - ini[1]
            if abs(dy) > 40:                    # deslizar
                if n:
                    self.pinta_botao(n, "press" if n in self.sel else "normal")
                passo = self.n_linhas({"arquivos": "linha", "macros": "macro", "rede": "rede"}[self.pagina])
                attr = {"arquivos": "off_arq", "macros": "off_mac", "rede": "off_rede"}[self.pagina]
                setattr(self, attr, max(0, getattr(self, attr) + (-passo if dy > 0 else passo)))
                self.cache = {k: v for k, v in self.cache.items() if k[0] == "x"}
                self.desenha()
                return
        if not n:
            return
        self.pinta_botao(n, "press" if n in self.sel else "normal")
        try:
            self.acao(n)
        except Exception:
            log.exception("ação %s", n)
        self.desenha()

    async def acompanha_toque(self):
        """A tela só manda a coordenada do aperto; para saber se o dedo deslizou,
        pergunta a posição atual (tch1) enquanto o dedo está na tela."""
        if self.pagina not in ("arquivos", "macros", "rede"):
            return
        while self.toque_ini:
            self.tela.cmd("get tch1")
            await asyncio.sleep(0.06)

    def acao(self, n):
        pg = self.pagina
        if pg == "zoffset":
            return self.a_zoffset(n)
        if n in ("voltar", "voltar2"):
            return self.volta()
        if pg == "inicio":
            destino = {"card_bico": "temperaturas", "card_mesa": "temperaturas", "temperatura": "temperaturas",
                       "imprimir": "arquivos", "mover": "mover", "menu": "menu"}[n]
            if destino == "arquivos":
                self.off_arq = 0
                self.loop.create_task(self.carrega_arquivos())
            self.mostra(destino)
        elif pg == "imprimindo":
            if n == "pausar":
                self.gcode("RESUME" if self.pausado() else "PAUSE")
            elif n == "ajustes":
                self.mostra("ajustes")
            elif n == "luz":
                self.luz()
            elif n == "cancelar":
                self.mostra("alerta_cancelar")
            elif n.startswith("card_"):
                self.mostra("temperaturas")
        elif pg == "arquivos" and n.startswith("linha"):
            i = self.off_arq + int(n[-1])
            if i < len(self.arquivos):
                self.arquivo_escolhido = self.arquivos[i]
                self.mostra("confirmar")
        elif pg == "confirmar" and n == "imprimir":
            self.rpc("printer.print.start", filename=self.arquivo_escolhido)
            self.pilha = []
            self.mostra("imprimindo", empilha=False)
        elif pg == "menu":
            if n == "luz":
                self.luz()
            elif n == "motores":
                self.gcode("M84")
                self.aviso = ("motores desligados", time.monotonic() + 3)
            elif n == "rede":
                self.ssid_atual = self.ssid()
                self.mostra("rede")
                self.loop.run_in_executor(None, self._busca_e_redesenha)
            elif n == "sistema":
                self.loop.create_task(self.carrega_versoes())
                self.mostra("sistema")
            else:
                self.mostra(n)
        elif pg == "ajustes":
            self.a_ajustes(n)
        elif pg == "temperaturas":
            self.a_temperaturas(n)
        elif pg == "mover":
            self.a_mover(n)
        elif pg == "filamento":
            self.a_filamento(n)
        elif pg == "calibracao":
            self.a_calibracao(n)
        elif pg == "rede":
            self.a_rede(n)
        elif pg == "teclado":
            self.a_teclado(n)
        elif pg == "sistema":
            self.a_sistema(n)
        elif pg == "ventoinhas":
            self.a_ventoinhas(n)
        elif pg == "macros" and n.startswith("macro"):
            i = self.off_mac + int(n[-1])
            if i < len(self.macros):
                self.gcode(self.macros[i])
                self.aviso = (f"{self.macros[i]} enviado", time.monotonic() + 3)
        elif pg == "alerta_cancelar":
            if n == "sim":
                self.gcode("CANCEL_PRINT")
            self.volta()
        elif pg == "alerta_filamento":
            if n == "retomar":
                self.gcode("RESUME")
                self.volta()
            else:
                self.mostra("filamento")
        elif pg == "alerta_z":
            z = self.z_ajuste
            if n == "salvar":
                if self.imprimindo():
                    self.aviso = ("Indisponível durante a impressão", time.monotonic() + 4)
                    return
                # reaplica o ajuste (some se o Klipper reiniciou) e grava no z_offset do probe
                self.gcode(f"SET_GCODE_OFFSET Z={z:.4f}\nZ_OFFSET_APPLY_PROBE\nSAVE_CONFIG")
            else:
                self.gcode("SET_GCODE_OFFSET Z=0")
            self.z_ajuste = 0.0
            self.salva_estado()
            self.volta()
        elif pg == "alerta_retomar":
            r = self.retomada()
            if not r:
                self.volta()
            elif n == "retomar":
                self.rpc("printer.print.start", filename=r["gerado"])
                self.volta()
            elif n == "descartar" and self.confirma("descartar_retomada"):
                self.rpc("server.files.delete_file", path="gcodes/" + r["gerado"])
                self.volta()
        elif pg == "alerta_erro":
            if n == "reiniciar":
                self.rpc("printer.firmware_restart")
            else:
                self.pilha = []
                self.mostra("sistema", empilha=False)

    def luz(self):
        on = self.o("output_pin caselight").get("value")
        self.gcode(f"SET_PIN PIN=caselight VALUE={0 if on else 1}")

    def a_ajustes(self, n):
        gm = self.o("gcode_move")
        if n in ("z_baixar", "z_subir"):
            d = self.passo_z if n == "z_subir" else -self.passo_z
            self.gcode(f"SET_GCODE_OFFSET Z_ADJUST={d:+.3f} MOVE=1")
        elif n.startswith("passo"):
            self.passo_z = (0.01, 0.025, 0.05, 0.1)[int(n[-1])]
        elif n.startswith("velocidade_"):
            v = gm.get("speed_factor", 1) * 100 + (10 if n.endswith("mais") else -10)
            self.gcode(f"M220 S{max(10, min(300, v)):.0f}")
        elif n.startswith("fluxo_"):
            v = gm.get("extrude_factor", 1) * 100 + (1 if n.endswith("mais") else -1)
            self.gcode(f"M221 S{max(50, min(150, v)):.0f}")
        elif n.startswith("ventoinha_"):
            v = self.o("fan").get("speed", 0) / self.cfg_fan_max() * 100 + (10 if n.endswith("mais") else -10)
            self.gcode(f"M106 S{max(0, min(100, v)) * 2.55:.0f}")
        elif n == "salvar_z":
            if self.imprimindo():
                self.aviso = ("Ao terminar, a tela pergunta se quer salvar", time.monotonic() + 5)
            elif abs((gm.get("homing_origin") or [0, 0, 0])[2]) < 0.0005:
                self.aviso = ("nada para salvar", time.monotonic() + 3)
            elif self.confirma("salvar_z"):
                self.gcode("Z_OFFSET_APPLY_PROBE\nSAVE_CONFIG")

    def a_temperaturas(self, n):
        presets = {"pla": (200, 60), "petg": (240, 80), "abs": (250, 100), "desligar": (0, 0)}
        if n in presets:
            b, m = presets[n]
            self.gcode(f"SET_HEATER_TEMPERATURE HEATER=extruder TARGET={b}\n"
                       f"SET_HEATER_TEMPERATURE HEATER=heater_bed TARGET={m}")
            return
        obj, heater, maxt = ("extruder", "extruder", 300) if n.startswith("bico") else ("heater_bed", "heater_bed", 110)
        _, alvo = self.temp(obj)
        alvo = max(0, min(maxt, alvo + (5 if n.endswith("mais") else -5)))
        self.gcode(f"SET_HEATER_TEMPERATURE HEATER={heater} TARGET={alvo:.0f}")

    def a_mover(self, n):
        if n.startswith("passo"):
            self.passo_mov = (0.1, 1, 10, 50)[int(n[-1])]
            return
        mov = {"x_mais": ("X", 1), "x_menos": ("X", -1), "y_mais": ("Y", 1), "y_menos": ("Y", -1),
               "z_mais": ("Z", 1), "z_menos": ("Z", -1)}
        if n in mov:
            eixo, s = mov[n]
            f = 600 if eixo == "Z" else 6000
            self.gcode(f"SAVE_GCODE_STATE NAME=n4maxtela\nG91\nG1 {eixo}{s * self.passo_mov:g} F{f}\n"
                       f"RESTORE_GCODE_STATE NAME=n4maxtela")
        elif n == "home_xy":
            self.gcode("G28 X Y")
        elif n == "home_tudo":
            self.gcode("G28")
        elif n == "home_z":
            self.gcode("G28 Z")
        elif n == "motores":
            self.gcode("M84")

    def a_filamento(self, n):
        if self.estado() == "printing" and n != "sensor":
            # trocar a temperatura no meio da impressão estraga a peça; pausada pode
            self.aviso = ("Indisponível durante a impressão (pause antes)", time.monotonic() + 4)
            return
        if n.startswith("material"):
            k = int(n[-1])
            if self.material == k:               # ativo: 1 toque cancela
                self.gcode("SET_HEATER_TEMPERATURE HEATER=extruder TARGET=0")
                self.material = None
                self.aviso = ("Aquecimento cancelado", time.monotonic() + 3)
            elif self.confirma(n):               # inativo: 2 toques ativam
                self.material, self.mat_uso = k, time.monotonic()
                nome, temp, _ = MATERIAIS[k]
                self.gcode(f"SET_HEATER_TEMPERATURE HEATER=extruder TARGET={temp}")
                self.aviso = (f"Aquecendo para {nome} ({temp}°)", time.monotonic() + 3)
            return
        if n in ("carregar", "descarregar") and self.material is None:
            self.aviso = ("Escolha o material antes (dois toques)", time.monotonic() + 4)
            return
        if self.material is not None:
            self.mat_uso = time.monotonic()
        if n == "carregar":
            self.gcode(f"LOAD_MATERIAL TEMP={MATERIAIS[self.material][1]}")
        elif n == "descarregar":
            self.gcode(f"UNLOAD_MATERIAL TEMP={MATERIAIS[self.material][1]}")
        elif n.startswith("extrudar"):
            mm = (-20, -10, 10, 20)[int(n[-1])]
            self.gcode(f"SAVE_GCODE_STATE NAME=n4maxtela\nM83\nG1 E{mm} F300\nRESTORE_GCODE_STATE NAME=n4maxtela")
        elif n == "sensor":
            on = self.o("filament_switch_sensor fila").get("enabled")
            self.gcode(f"SET_FILAMENT_SENSOR SENSOR=fila ENABLE={0 if on else 1}")

    def a_calibracao(self, n):
        if self.imprimindo():
            self.aviso = ("indisponível durante a impressão", time.monotonic() + 4)
            return
        cmds = {"velocidade": "TEST_SPEED",
                "malha": "G28\nBED_MESH_CALIBRATE\nBED_MESH_PROFILE SAVE=default\nSAVE_CONFIG",
                "shaper": "CALIBRAR_INPUT_SHAPER",
                "pid_bico": "PID_CALIBRATE HEATER=extruder TARGET=200\nSAVE_CONFIG",
                "pid_mesa": "PID_CALIBRATE HEATER=heater_bed TARGET=60\nSAVE_CONFIG"}
        if n == "zoffset":
            if self.confirma(n):
                # calibra nas condições da impressão: o sensor da mesa (indutivo) muda a
                # altura de disparo com a temperatura; medido com a mesa fria, o bico
                # ficava ~0,6 mm alto na impressão. A página do assistente abre sozinha.
                self.gcode("M140 S60\nM104 S150\nM190 S60\nM109 S150\nG28\nPROBE_CALIBRATE")
                self.aviso = ("Aquecendo a mesa (60°) e o bico (150°), depois home e medição…",
                              time.monotonic() + 240)
        elif n in cmds and self.confirma(n):
            self.gcode(cmds[n])
            self.aviso = ("executando…", time.monotonic() + 5)

    PASSOS_CAL = (0.01, 0.05, 0.1, 1)

    def p_zoffset(self):
        """Assistente do PROBE_CALIBRATE: o Klipper deixa o bico parado esperando TESTZ/ACCEPT."""
        mp = self.o("manual_probe")
        self.texto("info", *self.info("Bico sobre o centro da mesa"))
        z = mp.get("z_position")
        self.texto("z", num(z, 3) if z is not None else "--")      # a fonte 3 só tem números
        salvo = self.o("configfile").get("settings", {}).get("probe", {}).get("z_offset")
        self.texto("zsalvo", f"salvo: {num(salvo, 3)} mm" if salvo is not None else "")
        self.texto("msg", "Ajuste até o papel raspar levemente")
        self.seleciona([f"passo{self.PASSOS_CAL.index(self.passo_cal)}"])

    def a_zoffset(self, n):
        if n in ("voltar", "cancelar"):
            self.gcode("ABORT")                # a página fecha sozinha quando o probe termina
        elif n in ("z_subir", "z_baixar"):
            d = self.passo_cal if n == "z_subir" else -self.passo_cal
            self.gcode(f"TESTZ Z={d:+g}")
        elif n.startswith("passo"):
            self.passo_cal = self.PASSOS_CAL[int(n[-1])]
        elif n == "aceitar" and self.confirma("aceitar_z"):
            self.gcode("ACCEPT\nSAVE_CONFIG")   # SAVE_CONFIG grava o z_offset e reinicia o Klipper

    def a_rede(self, n):
        if n == "buscar":
            self.off_rede = 0
            self.aviso = ("buscando redes…", time.monotonic() + 4)
            self.loop.run_in_executor(None, self._busca_e_redesenha)
        elif n == "outra":
            self.rede_escolhida, self.senha, self.tec_modo, self.tec_shift = "", "", "abc", False
            self.tec_etapa, self.oculta = "ssid", True
            self.mostra("teclado")
        elif n.startswith("rede"):
            k = int(n[-1])
            if k < len(self.rede_vis):
                ssid, _, prot = self.rede_vis[k]
                if ssid == self.ssid_atual:
                    return
                self.rede_escolhida, self.senha, self.tec_modo, self.tec_shift = ssid, "", "abc", False
                self.tec_etapa, self.oculta = "senha", False
                if prot:
                    self.mostra("teclado")
                else:
                    self._conecta(ssid, "")

    def _busca_e_redesenha(self):
        self.busca_redes()
        self.loop.call_soon_threadsafe(self._redesenha_rede)

    def _redesenha_rede(self):
        if self.pagina == "rede":
            self.cache = {}
            self.mostra("rede", empilha=False)

    def a_teclado(self, n):
        if n == "conectar":
            if self.tec_etapa == "ssid":           # nome digitado: agora a senha
                if self.senha.strip():
                    self.rede_escolhida, self.senha, self.tec_etapa = self.senha.strip(), "", "senha"
                    self.cache = {}
                    self.mostra("teclado", empilha=False)
                return
            self._conecta(self.rede_escolhida, self.senha, self.oculta)
            self.volta()
        elif n == "shift":
            self.tec_shift = not self.tec_shift
            self.cache = {k: v for k, v in self.cache.items() if k[0] == "x"}
        elif n == "modo":
            self.tec_modo = "123" if self.tec_modo == "abc" else "abc"
            self.cache = {}
            self.mostra("teclado", empilha=False)
        elif n == "espaco":
            self.senha += " "
        elif n == "apagar":
            self.senha = self.senha[:-1]
        elif n.startswith("k"):
            r, c = int(n[1]), int(n[2])
            linha = TECLAS[self.tec_modo][r]
            if c < len(linha) and len(self.senha) < 63:
                self.senha += linha[c].upper() if self.tec_shift else linha[c]

    def _conecta(self, ssid, senha, oculta=False):
        self.aviso = (f"conectando a {ssid}…", time.monotonic() + 25)

        def tarefa():
            erro = self.conecta_wifi(ssid, senha, oculta)
            self.ip_cache = self.ip()
            self.ssid_atual = self.ssid()
            self.off_rede = 0
            self.aviso = (erro, time.monotonic() + 6) if erro else (f"conectada a {ssid}", time.monotonic() + 4)
            self.loop.call_soon_threadsafe(self._redesenha_rede)
        self.loop.run_in_executor(None, tarefa)

    def ssid(self):
        m = re.search(r"^ssid=(.*)$", sh(WPA, "-i", "wlan0", "status"), re.M)
        return m.group(1) if m else None

    def a_sistema(self, n):
        acoes = {"reiniciar_klipper": "printer.restart", "reiniciar_firmware": "printer.firmware_restart",
                 "reiniciar_host": "machine.reboot", "desligar": "machine.shutdown"}
        if n in acoes:
            if self.imprimindo() and n != "reiniciar_klipper":
                self.aviso = ("indisponível durante a impressão", time.monotonic() + 4)
            elif self.confirma(n):
                self.rpc(acoes[n])

    def a_ventoinhas(self, n):
        alvo, _, op = n.partition("_")
        if n == "desligar_todas":
            self.gcode("M107")
            return
        if alvo == "placa":
            # a da placa segue a temperatura do RK3328; "Sempre ligada" = alvo 1 °C
            # (alvo 0 DESLIGA a ventoinha no temperature_fan do Klipper)
            alvo_t = PLACA_AUTO if op == "auto" else 1
            self.gcode(f"SET_TEMPERATURE_FAN_TARGET TEMPERATURE_FAN=placa TARGET={alvo_t}")
            return
        v = self.o("fan").get("speed", 0) / max(self.cfg_fan_max(), 0.01)
        v = {"desl": 0, "max": 1, "menos": v - .1, "mais": v + .1}[op]
        v = max(0, min(1, round(v, 2)))
        self.gcode(f"M106 S{v * 255:.0f}")

    def cfg_fan_max(self):
        """max_power da ventoinha de peça (0,8 na Neptune): a velocidade informada pelo
        Klipper já vem multiplicada por ele."""
        return float(self.o("configfile").get("settings", {}).get("fan", {}).get("max_power", 1))

    # ---------------- laços

    async def redesenho(self):
        while True:
            await self.sujo.wait()
            self.sujo.clear()
            try:
                self.desenha()
            except Exception:
                log.exception("desenho")
            await asyncio.sleep(0.25)       # no máximo 4 atualizações por segundo

    async def relogio(self):
        n = 0
        while True:
            await asyncio.sleep(2)
            n += 1
            if n % 5 == 0:
                self.ip_cache = await self.loop.run_in_executor(None, self.ip)
            # a cada 30 s reescreve tudo: se a tela redesenhar a página sozinha (e apagar os
            # textos), ela se recupera sem ninguém tocar
            if n % 15 == 0 and not self.toque_ini and self.pagina not in (None, "splash"):
                self.refaz()
            # aquecimento ligado pela página Filamento e esquecido: desliga em 5 min sem uso
            if self.material is not None and not self.imprimindo() \
                    and time.monotonic() - self.mat_uso > MATERIAL_SEM_USO:
                self.gcode("SET_HEATER_TEMPERATURE HEATER=extruder TARGET=0")
                self.material = None
                self.aviso = ("Bico desligado (5 min sem uso)", time.monotonic() + 8)
                log.info("filamento: bico desligado por falta de uso")
            # tela apaga após 10 min sem toque (fora de impressão); o 1º toque só acende
            if not self.apagada and not self.imprimindo() and time.monotonic() - self.ultimo_toque > 600:
                self.apagada = True
                self.tela.cmd("dim=8")
            # vigia: a tela responde ao "get dim"; se não responder, reabre (reinício, cabo)
            if not self.toque_ini:          # durante o toque as respostas 0x71 são do tch1
                self.tela.cmd("get dim")
            if time.monotonic() - self.tela.ultima_resposta > 12:
                log.warning("tela sem resposta; reabrindo")
                await self.loop.run_in_executor(None, self.tela.abre)
                self.tela.ultima_resposta = time.monotonic()
                self.mostra(self.pagina or self.home(), empilha=False)
            self.sujo.set()

    async def roda(self):
        self.ip_cache, self.ssid_atual, self.versoes, self.arquivo_escolhido = self.ip(), None, {}, ""
        rel = {}
        try:
            rel = dict(l.strip().split("=", 1) for l in open("/etc/armbian-release") if "=" in l)
        except OSError:
            pass
        deb = open("/etc/debian_version").read().strip() if os.path.exists("/etc/debian_version") else ""
        self.so = f"Armbian {rel.get('VERSION', '?').split('-')[0]} · Debian {deb.split('.')[0]}"
        await self.loop.run_in_executor(None, self.tela.abre)
        self.st["webhooks"] = {"state": "startup"}
        self.mostra("splash", empilha=False)      # mesma imagem que a tela mostra ao ligar
        await self.reconecta()
        await asyncio.gather(self.redesenho(), self.relogio(), self.rolar())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--layout", default=os.path.join(AQUI, "layout.json"))
    ap.add_argument("--port", default="/dev/ttyS1")
    ap.add_argument("--sock", default=os.path.expanduser("~/printer_data/comms/moonraker.sock"))
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if a.v else logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    # log próprio em printer_data/logs (aparece na interface web e sobrevive a reinícios)
    try:
        from logging.handlers import RotatingFileHandler
        fh = RotatingFileHandler(os.path.expanduser("~/printer_data/logs/n4max-tela.log"),
                                 maxBytes=1_000_000, backupCount=2, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logging.getLogger().addHandler(fh)
    except OSError:
        pass
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    app = App(a)
    loop.run_until_complete(app.roda())


if __name__ == "__main__":
    main()
