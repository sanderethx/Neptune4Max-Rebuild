#!/usr/bin/env python3
"""n4max-retomada: continuar uma impressão depois de travamento, erro ou queda de energia.

Durante a impressão, a cada poucos segundos, grava em disco (com fsync) a posição no
arquivo G-code e o estado da máquina. Se a impressão termina sem "complete" ou
"cancelled" (o Klipper deu erro, ou a placa travou/desligou e voltou), gera em
~/printer_data/gcodes um arquivo RETOMAR_<nome>.gcode que:

  1. aquece a mesa, sobe o Z 10 mm (sem descer nada) e faz o home só de X/Y;
  2. espera a mesa estabilizar e faz o home do Z pela sonda num ponto LIVRE da mesa,
     longe das peças (polígonos do EXCLUDE_OBJECT, ou o contorno do que foi impresso);
  3. compensa a diferença de altura entre esse ponto e o ponto onde o Z foi referenciado
     no início da impressão (malha da própria impressão ou a malha de referência
     "retomada", feita com CALIBRAR_RETOMADA);
  4. aquece o bico, faz uma linha de purga junto ao ponto livre, sobe acima da peça,
     vai ao último ponto do G-code e continua do byte exato em que parou.

Só usa a biblioteca padrão do Python (HTTP no Moonraker em 127.0.0.1:7125).

Uso:
  n4max_retomada.py                    serviço (monitora e gera quando preciso)
  n4max_retomada.py --gerar            gera agora a partir do estado salvo
  n4max_retomada.py --teste ARQ POS    gera a partir de ARQ/POS com dados de teste (sem Moonraker)
"""
import argparse
import json
import logging
import math
import os
import re
import sys
import time
import urllib.request

MOONRAKER = "http://127.0.0.1:7125"
DADOS = os.path.expanduser("~/printer_data")
GCODES = os.path.join(DADOS, "gcodes")
ESTADO = os.path.join(DADOS, "retomada", "estado.json")
PREFIXO = "RETOMAR_"
MARCA = "; n4max-retomada "

INTERVALO = 2.0          # s entre consultas
GRAVA_A_CADA = 5.0       # s entre gravações em disco durante a impressão
FOLGA = 60.0             # mm entre bico/sonda e qualquer peça no ponto de home do Z
FOLGA_BAIXA = 20.0       # idem quando a peça é mais baixa que o pórtico (PORTICO_ALT): só bico, sonda e purga
FAIXA_BORDA = 40.0       # home do Z e purga só nos 40 mm do fundo ou da frente do Y (fundo preferido)
# Pórtico do X: faixa de Y (rel. ao bico, + = fundo) e altura do bico até o ponto mais baixo.
# COOLER_X = True quando o cooler estiver preso no eixo X (mesma chave em orca/gera_perfis.py).
COOLER_X = False
if COOLER_X:
    PORTICO_Y = (-40.0, 110.0)  # cabeçote na frente, cooler de 35 mm atrás do eixo X
    PORTICO_ALT = 5.0           # cooler pende 50 mm do eixo X: conservador
else:
    PORTICO_Y = (20.0, 50.0)    # perfil do X de 25 a 45 mm atrás do bico (medido em 20/12/2026), +5 mm
    PORTICO_ALT = 50.0          # 55 mm do bico ao fundo do perfil (medido), -5 mm
ESPERA_MESA = 300        # s de mesa quente antes de descer a sonda
BICO_ESPERA = 150        # °C do bico enquanto a mesa aquece (não escorre)
PURGA_MM = 40.0
PURGA_E = 12.0
RETRAI = 0.8

log = logging.getLogger("retomada")


# ---------------------------------------------------------------- Moonraker

def consulta(objetos):
    q = "&".join(objetos)
    with urllib.request.urlopen(f"{MOONRAKER}/printer/objects/query?{q}", timeout=5) as r:
        return json.load(r)["result"]["status"]


def gcode_resposta(msg):
    """Mensagem no console (Voyager/tela). Falha silenciosa: é só aviso."""
    try:
        dados = json.dumps({"script": f"M118 {msg}"}).encode()
        req = urllib.request.Request(f"{MOONRAKER}/printer/gcode/script", data=dados,
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=5).read()
    except Exception:
        pass


# ---------------------------------------------------------------- estado em disco

def grava_json(caminho, dados):
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    tmp = caminho + ".tmp"
    with open(tmp, "w") as f:
        json.dump(dados, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, caminho)
    fd = os.open(os.path.dirname(caminho), os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def le_json(caminho):
    try:
        with open(caminho) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def origem_de(caminho):
    """Num arquivo RETOMAR_, devolve (arquivo de origem, deslocamento, tamanho do cabeçalho)."""
    try:
        with open(caminho, "rb") as f:
            linha = f.readline().decode("utf-8", "replace")
    except OSError:
        return None
    if not linha.startswith(MARCA):
        return None
    kv = dict(re.findall(r'(\w+)=("[^"]*"|\S+)', linha[len(MARCA):]))
    try:
        return (json.loads(kv["origem"]), int(kv["posicao"]), int(kv["cabecalho"]),
                float(kv.get("compensacao", 0)))
    except (KeyError, ValueError):
        return None


# ---------------------------------------------------------------- leitura do G-code

NUM = r"(-?\d*\.?\d+(?:[eE][-+]?\d+)?)"
RE_EIXO = re.compile(r"([XYZEFIJ])" + NUM)
RE_PARAM = re.compile(r"(\w+)=(\S+)")


def varre(caminho, ate):
    """Percorre o G-code do início até o byte `ate` (início de uma linha) e devolve o estado
    da máquina naquele ponto, como o Klipper o teria."""
    st = dict(x=None, y=None, z=None, f=None, e_abs=False, abs_xyz=True, e=0.0,
              retraido=False, bico=None, mesa=None, vent=None, vel={}, m204=None, pa=None,
              m220=None, m221=None, objetos=[], objeto=None, camada=None, total=None,
              z_camada=None, caixa=[math.inf, math.inf, -math.inf, -math.inf], z_imp=0.0,
              start_print={})
    with open(caminho, "rb") as f:
        lido = 0
        for bruto in f:
            lido += len(bruto)
            if lido > ate:
                break
            linha = bruto.decode("utf-8", "replace").split(";", 1)[0].strip() if not bruto.startswith(b";") else ""
            if not linha:
                if bruto.startswith(b";Z:"):
                    try:
                        st["z_camada"] = float(bruto[3:])
                    except ValueError:
                        pass
                continue
            cmd = linha.split(None, 1)[0].upper()
            if cmd in ("G0", "G1", "G2", "G3"):
                ax = dict((k, float(v)) for k, v in RE_EIXO.findall(linha[len(cmd):]))
                for k, n in (("X", "x"), ("Y", "y"), ("Z", "z")):
                    if k in ax:
                        st[n] = ax[k] if st["abs_xyz"] or st[n] is None else st[n] + ax[k]
                if "F" in ax:
                    st["f"] = ax["F"]
                if "E" in ax:
                    de = ax["E"] - st["e"] if st["e_abs"] else ax["E"]
                    if st["e_abs"]:
                        st["e"] = ax["E"]
                    if de < 0:
                        st["retraido"] = True
                    elif de > 0:
                        st["retraido"] = False
                        if st["z"] is not None:
                            st["z_imp"] = max(st["z_imp"], st["z"])
                        if st["x"] is not None and st["y"] is not None:
                            c = st["caixa"]
                            c[0], c[1] = min(c[0], st["x"]), min(c[1], st["y"])
                            c[2], c[3] = max(c[2], st["x"]), max(c[3], st["y"])
            elif cmd == "G10":
                st["retraido"] = "G10"
            elif cmd == "G11":
                st["retraido"] = False
            elif cmd == "G90":
                st["abs_xyz"] = True
            elif cmd == "G91":
                st["abs_xyz"] = False
            elif cmd == "M82":
                st["e_abs"] = True
            elif cmd == "M83":
                st["e_abs"] = False
            elif cmd == "G92":
                ax = dict((k, float(v)) for k, v in RE_EIXO.findall(linha[3:]))
                if "E" in ax:
                    st["e"] = ax["E"]
            elif cmd in ("M104", "M109", "M140", "M190", "M106", "M220", "M221", "M204"):
                m = re.search(r"S" + NUM, linha)
                v = float(m.group(1)) if m else 0.0
                chave = {"M104": "bico", "M109": "bico", "M140": "mesa", "M190": "mesa",
                         "M106": "vent", "M220": "m220", "M221": "m221", "M204": "m204"}[cmd]
                if cmd == "M106" and not m:
                    v = 255.0
                st[chave] = v
            elif cmd == "M107":
                st["vent"] = 0.0
            elif cmd == "SET_VELOCITY_LIMIT":
                st["vel"].update(RE_PARAM.findall(linha))
            elif cmd == "SET_PRESSURE_ADVANCE":
                st["pa"] = linha
            elif cmd == "EXCLUDE_OBJECT_DEFINE":
                st["objetos"].append(linha)
            elif cmd == "EXCLUDE_OBJECT_START":
                st["objeto"] = dict(RE_PARAM.findall(linha)).get("NAME")
            elif cmd == "EXCLUDE_OBJECT_END":
                st["objeto"] = None
            elif cmd == "SET_PRINT_STATS_INFO":
                p = dict(RE_PARAM.findall(linha))
                if "TOTAL_LAYER_COUNT" in p:
                    st["total"] = p["TOTAL_LAYER_COUNT"]
                if "CURRENT_LAYER" in p:
                    st["camada"] = p["CURRENT_LAYER"]
            elif cmd in ("START_PRINT", "PRINT_START"):
                st["start_print"] = {k.upper(): v for k, v in RE_PARAM.findall(linha)}
    return st


def inicio_de_linha(caminho, pos):
    """Recua `pos` até o início da linha (o Klipper informa a posição já lida)."""
    pos = max(0, int(pos))
    with open(caminho, "rb") as f:
        ini = max(0, pos - 4096)
        f.seek(ini)
        bloco = f.read(pos - ini)
    i = bloco.rfind(b"\n")
    return ini + i + 1 if i >= 0 else ini


# ---------------------------------------------------------------- geometria

def poligonos(st):
    """Contornos das peças: EXCLUDE_OBJECT_DEFINE POLYGON=..., ou a caixa do que já foi impresso."""
    res = []
    for linha in st["objetos"]:
        m = re.search(r"POLYGON=(\[\[.*\]\])", linha)
        if m:
            try:
                res.append([tuple(p) for p in json.loads(m.group(1))])
            except ValueError:
                pass
    if not res and st["caixa"][0] != math.inf:
        x0, y0, x1, y1 = st["caixa"]
        res.append([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
    return res


def dist_ponto_poligono(p, pol):
    px, py = p
    dentro = False
    d = math.inf
    n = len(pol)
    for i in range(n):
        (ax, ay), (bx, by) = pol[i], pol[(i + 1) % n]
        if (ay > py) != (by > py) and px < (bx - ax) * (py - ay) / ((by - ay) or 1e-12) + ax:
            dentro = not dentro
        vx, vy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / ((vx * vx + vy * vy) or 1e-12)))
        d = min(d, math.hypot(px - ax - t * vx, py - ay - t * vy))
    return 0.0 if dentro else d


def folga_de(pontos, pols):
    return min((dist_ponto_poligono(p, pol) for p in pontos for pol in pols), default=math.inf)


class Malha:
    """Malha (probed_matrix) em coordenadas da sonda = posição física na mesa."""

    def __init__(self, matriz, x0, y0, x1, y1):
        self.m, self.x0, self.y0, self.x1, self.y1 = matriz, x0, y0, x1, y1

    def contem(self, x, y):
        return self.x0 - 0.01 <= x <= self.x1 + 0.01 and self.y0 - 0.01 <= y <= self.y1 + 0.01

    def z(self, x, y):
        ny, nx = len(self.m), len(self.m[0])
        fx = (min(max(x, self.x0), self.x1) - self.x0) / ((self.x1 - self.x0) or 1) * (nx - 1)
        fy = (min(max(y, self.y0), self.y1) - self.y0) / ((self.y1 - self.y0) or 1) * (ny - 1)
        i, j = min(int(fx), nx - 2) if nx > 1 else 0, min(int(fy), ny - 2) if ny > 1 else 0
        tx, ty = fx - i, fy - j
        g = lambda a, b: self.m[min(b, ny - 1)][min(a, nx - 1)]
        return ((g(i, j) * (1 - tx) + g(i + 1, j) * tx) * (1 - ty)
                + (g(i, j + 1) * (1 - tx) + g(i + 1, j + 1) * tx) * ty)


def malha_da_impressao(est):
    bm = est.get("malha") or {}
    if bm.get("probed_matrix") and bm["probed_matrix"][0] and bm.get("mesh_min"):
        return Malha(bm["probed_matrix"], *bm["mesh_min"], *bm["mesh_max"])
    return None


def malha_referencia(maq):
    p = (maq.get("perfis") or {}).get("retomada")
    if not p:
        return None
    mp = p["mesh_params"]
    return Malha(p["points"], mp["min_x"], mp["min_y"], mp["max_x"], mp["max_y"])


def faixa_y(pol):
    ys = [p[1] for p in pol]
    return min(ys), max(ys)


def escolhe_ponto(maq, pols, malhas, altura=0.0):
    """Ponto livre para o home do Z e a purga, no FUNDO ou na FRENTE da mesa (fundo preferido).

    Na Neptune 4 Max a mesa anda em Y; o pórtico do X (e o cooler, se COOLER_X) ocupa todo o
    X numa faixa fixa em volta do bico (PORTICO_Y) e desce junto com o Z. Se a peça é mais
    alta que o ponto mais baixo dele (PORTICO_ALT), essa faixa não pode cruzar nenhuma
    peça. Além disso, bico, sonda e purga ficam a FOLGA mm do contorno das peças.
    Entre os pontos válidos: altura da mesa conhecida (malha), folga, mais à esquerda."""
    ox, oy = maq["sonda_off"]
    (xmin, ymin), (xmax, ymax) = maq["limites"]
    folga_min = FOLGA if altura > PORTICO_ALT else FOLGA_BAIXA
    m = 5.0
    y_tras = ymax - 10 - max(0.0, oy)             # bico mais ao fundo com a sonda 10 mm dentro da chapa
    y_frente = ymin + 5 + max(0.0, -oy)            # bico mais à frente com a sonda na chapa
    passos = range(int(FAIXA_BORDA / 5) + 1)
    linhas_y = [y_tras - i * 5 for i in passos] + [y_frente + i * 5 for i in passos]
    cands = []
    for bx in [xmin + m + i * 10 for i in range(int((xmax - xmin - 2 * m) / 10) + 1)]:
        for by in linhas_y:
            if altura > PORTICO_ALT and any(
                    a <= by + PORTICO_Y[1] and b >= by + PORTICO_Y[0] for a, b in map(faixa_y, pols)):
                continue                                    # o pórtico (ou o cooler) bateria na peça
            sx, sy = bx + ox, by + oy
            if not (xmin <= sx <= xmax and ymin <= sy <= ymax):
                continue
            if not (xmin + m <= sx <= xmax - m and ymin + m <= sy <= ymax - m):
                continue                                    # sonda fora da chapa
            dirx = 1 if bx < (xmin + xmax) / 2 else -1     # purga em direção ao centro
            px = bx + dirx * PURGA_MM
            if not xmin + 2 <= px <= xmax - 2:
                continue
            fol = folga_de([(bx, by), (sx, sy), (px, by)], pols)
            if fol < folga_min:
                continue
            na_malha = any(mm and mm.contem(sx, sy) for mm in malhas)
            # prioridade: altura conhecida; folga até FOLGA+30; mais ao fundo; mais à esquerda
            cands.append((na_malha, min(fol, FOLGA + 30), by, -bx, bx, by, px))
    if not cands:
        return None
    cands.sort(reverse=True)
    _, fol, _, _, bx, by, px = cands[0]
    return dict(bico=(bx, by), sonda=(bx + ox, by + oy), purga_x=px, folga=fol)


# ---------------------------------------------------------------- geração

def gera(est, maq, saida_dir=None):
    """Escreve o RETOMAR_*.gcode. `est` = estado salvo; `maq` = dados da configuração."""
    saida_dir = saida_dir or GCODES
    origem = est["arquivo"] if os.path.isabs(est["arquivo"]) else os.path.join(GCODES, est["arquivo"])
    if not os.path.exists(origem):
        raise RuntimeError(f"arquivo de origem não existe mais: {est['arquivo']}")
    pos = inicio_de_linha(origem, est["posicao"])
    st = varre(origem, pos)
    if st["x"] is None or st["z"] is None:
        raise RuntimeError("a impressão parou antes do primeiro movimento: comece de novo")

    pols = poligonos(st)
    m_imp, m_ref = malha_da_impressao(est), malha_referencia(maq)
    # altura da PEÇA = Z dos movimentos que extrudaram (z_max do estado inclui paradas:
    # PAUSE/M600 sobem 40 mm e fariam uma peça baixa parecer alta)
    altura = max(st["z_imp"], st["z_camada"] or 0)
    ponto = escolhe_ponto(maq, pols, [m_imp, m_ref], altura)
    if not ponto:
        raise RuntimeError("sem ponto livre no fundo nem na frente da mesa para o home do Z (o portico do X bateria na peca)")

    # Altura da mesa no ponto livre, no referencial da impressão (Z=0 = mesa onde o
    # safe_z_home referenciou). Acima do fade_end a malha não compensava nada.
    sx, sy = ponto["sonda"]
    cx, cy = maq["home_sonda"]
    avisos = []
    if m_imp and m_imp.contem(sx, sy):
        dz_ponto, fonte = m_imp.z(sx, sy), "malha da impressão"
    elif m_ref and m_ref.contem(sx, sy) and m_ref.contem(cx, cy):
        dz_ponto, fonte = m_ref.z(sx, sy) - m_ref.z(cx, cy), "malha de referência"
    elif m_ref:
        dz_ponto, fonte = m_ref.z(sx, sy) - m_ref.z(cx, cy), "malha de referência (borda)"
        avisos.append("ponto fora da malha de referencia: confira a primeira camada")
    elif m_imp:
        dz_ponto, fonte = m_imp.z(sx, sy), "malha da impressão (borda)"
        avisos.append("ponto fora da malha (rode CALIBRAR_RETOMADA): confira a primeira camada")
    else:
        dz_ponto, fonte = 0.0, "sem malha"
        avisos.append("sem malha de referencia (rode CALIBRAR_RETOMADA): confira a primeira camada")
    z_res = st["z"]
    fade_ini, fade_fim = maq["fade"]
    fade = 1.0 if z_res <= fade_ini else max(0.0, (fade_fim - z_res) / ((fade_fim - fade_ini) or 1))
    dz_peca = fade * m_imp.z(st["x"], st["y"]) if (m_imp and fade > 0) else 0.0
    if fade > 0 and not m_imp:
        avisos.append("retomada abaixo do fade_end sem a malha da impressao")
    # offset_z salvo inclui a compensação de uma retomada anterior: tira, fica só o ajuste do usuário
    compensacao = -dz_ponto + dz_peca
    offset = est.get("offset_z", 0.0) - est.get("comp_anterior", 0.0) + compensacao

    bico = est.get("alvo_bico") or st["bico"] or float(st["start_print"].get("EXTRUDER", 0) or 0)
    mesa = est.get("alvo_mesa") or st["mesa"] or float(st["start_print"].get("BED", 0) or 0)
    fria = str(st["start_print"].get("PLACA_FRIA", "0")) == "1"
    if fria:
        mesa = 0.0                               # Cool Plate: a mesa nunca aquece
    if not bico:
        raise RuntimeError("temperatura do bico desconhecida")
    z_topo = max(est.get("z_max", 0.0), z_res, st["z_camada"] or 0)
    (xmin, ymin), (xmax, ymax) = maq["limites"]
    zmax = maq["zmax"]
    sobe = max(0.0, min(10.0, zmax - z_topo - 2))
    bx, by = ponto["bico"]
    vent = est.get("ventilador")
    vent_s = round(vent * 255) if vent is not None else (st["vent"] if st["vent"] is not None else 0)

    c = []
    a = c.append
    a(f"; Retomada de {est['arquivo']}")
    a(f"; Parou no byte {pos} (camada {st['camada'] or '?'}/{st['total'] or '?'}, Z {z_res:.3f}),"
      f" em {est.get('hora', '?')}.")
    a(f"; Home do Z: bico em X{bx:.1f} Y{by:.1f}, sonda em X{sx:.1f} Y{sy:.1f}"
      f" (folga de {ponto['folga']:.0f} mm das peças).")
    a(f"; Altura da mesa nesse ponto: {dz_ponto:+.3f} mm ({fonte}); fade {fade:.2f};"
      f" SET_GCODE_OFFSET Z={offset:+.3f}.")
    for av in avisos:
        a(f"; AVISO: {av}")
    c.extend(st["objetos"])
    for nome in est.get("excluidos", []):
        a(f"EXCLUDE_OBJECT NAME={nome}")
    if st["total"]:
        a(f"SET_PRINT_STATS_INFO TOTAL_LAYER_COUNT={st['total']}")
    if st["camada"]:
        a(f"SET_PRINT_STATS_INFO CURRENT_LAYER={st['camada']}")
    if fria:
        # mesmo bloqueio do START_PRINT: M140/M190 do resto do arquivo ficam ignorados
        a("SET_GCODE_VARIABLE MACRO=_INICIO VARIABLE=placa_fria VALUE=1")
        a("M118 Retomada: placa fria, mesa desligada")
    else:
        a("M118 Retomada: aquecendo a mesa")
    a(f"M140 S{mesa:g}")
    a(f"M104 S{min(BICO_ESPERA, bico):g}")
    a(f"SET_KINEMATIC_POSITION Z={z_topo:.3f}")
    a("G90")
    a(f"G1 Z{z_topo + sobe:.3f} F300")
    a("G28 X Y")
    a(f"G1 X{bx:.2f} Y{by:.2f} F6000")
    if mesa > 0:
        a(f"M190 S{mesa:g}")
        a(f"M118 Retomada: mesa estabilizando {ESPERA_MESA // 60} min")
        a(f"G4 P{ESPERA_MESA * 1000}")
    a("PROBE SAMPLES=1")
    a(f"SET_KINEMATIC_POSITION Z={maq['z_offset']:.4f}")
    a("G1 Z10 F600")
    a(f"SET_GCODE_OFFSET Z={offset:.4f}")
    for av in avisos:
        a(f"M118 AVISO: {av}")
    a("M118 Retomada: aquecendo o bico")
    a(f"M109 S{bico:g}")
    a("M83")
    a("G1 Z0.3 F600")
    a(f"G1 X{ponto['purga_x']:.2f} E{PURGA_E:g} F600")
    a(f"G1 E-{RETRAI:g} F2400")
    a(f"G1 Z{z_topo + min(3.0, sobe):.3f} F600")
    if st["pa"]:
        a(st["pa"])
    elif est.get("pa") is not None:
        a(f"SET_PRESSURE_ADVANCE ADVANCE={est['pa']:.4f} SMOOTH_TIME={est.get('pa_smooth', 0.04):.4f}")
    if st["vel"]:
        a("SET_VELOCITY_LIMIT " + " ".join(f"{k}={v}" for k, v in st["vel"].items()))
    if st["m204"]:
        a(f"M204 S{st['m204']:g}")
    a(f"M106 S{vent_s:g}")
    a(f"M220 S{(est.get('velocidade') or 1.0) * 100:g}")
    a(f"M221 S{(est.get('fluxo') or 1.0) * 100:g}")
    a(f"G1 X{st['x']:.3f} Y{st['y']:.3f} F12000")
    a(f"G1 Z{st['z']:.3f} F600")
    if not st["abs_xyz"]:
        a("; o arquivo estava em G91 (relativo)")
    if st["retraido"] == "G10":
        a(f"G1 E{RETRAI:g} F1800")                  # desfaz a retração da purga…
        a("G10")                                     # …e deixa o firmware retraído, como estava
    elif not st["retraido"]:
        a(f"G1 E{RETRAI:g} F1800")                  # ainda em M83 (da purga)
    if st["e_abs"]:
        a("M82")
        a(f"G92 E{st['e']:.5f}")
    if st["objeto"]:
        a(f"EXCLUDE_OBJECT_START NAME={st['objeto']}")
    if st["f"]:
        a(f"G1 F{st['f']:g}")
    if not st["abs_xyz"]:
        a("G91")
    a(f"M118 Retomada: continuando de Z{st['z']:.2f}")

    corpo = ("\n".join(c) + "\n").encode()
    nome = PREFIXO + re.sub(r"^" + PREFIXO, "", os.path.basename(est["arquivo"]))
    destino = os.path.join(saida_dir, nome)
    # 1a linha: marca com a origem, para a retomada de uma retomada voltar ao arquivo original
    def marca_com(cab):
        return (f'{MARCA}origem={json.dumps(est["arquivo"])} posicao={pos} cabecalho={cab:010d}'
                f' compensacao={compensacao:+.4f}\n')
    cab = len(marca_com(0).encode()) + len(corpo)
    marca = marca_com(cab)
    tmp = destino + ".tmp"
    with open(tmp, "wb") as out, open(origem, "rb") as src:
        out.write(marca.encode())
        out.write(corpo)
        src.seek(pos)
        while True:
            b = src.read(1 << 20)
            if not b:
                break
            out.write(b)
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp, destino)
    return destino, dict(ponto=ponto, offset=offset, fonte=fonte, avisos=avisos, z=z_res,
                         camada=st["camada"], total=st["total"], xy=(st["x"], st["y"]))


# ---------------------------------------------------------------- dados da máquina

def dados_maquina():
    s = consulta(["configfile=settings", "toolhead=axis_minimum,axis_maximum", "bed_mesh=profiles"])
    cfg = s["configfile"]["settings"]
    pr = cfg.get("probe", {})
    th = s["toolhead"]
    sz = cfg.get("safe_z_home", {}).get("home_xy_position") or [
        (th["axis_minimum"][0] + th["axis_maximum"][0]) / 2, (th["axis_minimum"][1] + th["axis_maximum"][1]) / 2]
    bm = cfg.get("bed_mesh", {})
    off = (pr.get("x_offset", 0.0), pr.get("y_offset", 0.0))
    return dict(
        z_offset=pr["z_offset"], sonda_off=off,
        home_sonda=(sz[0] + off[0], sz[1] + off[1]),
        limites=((max(th["axis_minimum"][0], 0), max(th["axis_minimum"][1], 0)),
                 (th["axis_maximum"][0], th["axis_maximum"][1])),
        zmax=th["axis_maximum"][2],
        fade=(bm.get("fade_start", 1.0), bm.get("fade_end", 0.0) or 0.0),
        perfis=s["bed_mesh"].get("profiles", {}),
    )


# ---------------------------------------------------------------- serviço

OBJ = ["print_stats=state,filename", "virtual_sdcard=file_position,file_path", "webhooks=state",
       "gcode_move=homing_origin,speed_factor,extrude_factor,gcode_position",
       "extruder=target,pressure_advance,smooth_time", "heater_bed=target", "fan=speed",
       "exclude_object=excluded_objects"]


def gera_e_avisa(est):
    try:
        maq = dados_maquina()
        destino, info = gera(est, maq)
    except Exception as e:
        log.error("não gerou a retomada: %s", e)
        gcode_resposta(f"Retomada: nao foi possivel gerar ({e})")
        return False
    est.update(gerado=os.path.basename(destino), camada=info["camada"], total=info["total"],
               z=round(info["z"], 3))
    grava_json(ESTADO, est)
    log.info("gerado %s: %s", destino, info)
    gcode_resposta(f"Impressao interrompida: para continuar, imprima {os.path.basename(destino)}")
    return True


def servico():
    est = le_json(ESTADO) or {}
    pendente = est.get("ativo") and not est.get("gerado")
    ultimo = 0.0
    anterior = None
    tentou = False          # uma tentativa de gerar por queda (erro é avisado no console)
    while True:
        try:
            s = consulta(OBJ)
        except Exception as e:
            log.debug("moonraker: %s", e)
            time.sleep(5)
            continue
        ps = s["print_stats"]
        estado = ps.get("state")
        pronto = s["webhooks"]["state"] == "ready"
        if estado in ("printing", "paused"):
            pendente = False
            arq = ps.get("filename") or ""
            pos = s["virtual_sdcard"].get("file_position") or 0
            org = origem_de(os.path.join(GCODES, arq)) if arq.startswith(PREFIXO) else None
            comp = 0.0
            if org:
                arq_o, base, cab, comp = org
                pos = base + max(0, pos - cab)
            else:
                arq_o = arq
            if arq_o != est.get("arquivo") or not est.get("ativo"):
                est = dict(arquivo=arq_o, ativo=True, z_max=0.0)
            est["comp_anterior"] = comp
            tentou = False
            agora = time.monotonic()
            if pos != est.get("posicao") and agora - ultimo >= GRAVA_A_CADA:
                gm = s["gcode_move"]
                z = gm["gcode_position"][2]
                est.update(
                    posicao=pos, hora=time.strftime("%Y-%m-%d %H:%M:%S"),
                    z_max=max(est.get("z_max", 0.0), z),   # posição física (inclui a subida do PAUSE)
                    offset_z=gm["homing_origin"][2], velocidade=gm["speed_factor"],
                    fluxo=gm["extrude_factor"],
                    alvo_bico=s["extruder"]["target"] or est.get("alvo_bico"),
                    alvo_mesa=s["heater_bed"]["target"] or est.get("alvo_mesa"),
                    pa=s["extruder"].get("pressure_advance"), pa_smooth=s["extruder"].get("smooth_time"),
                    ventilador=s["fan"].get("speed"),
                    excluidos=s["exclude_object"].get("excluded_objects", []))
                est.pop("gerado", None)
                # malha da impressão: lida até o fim da 1ª camada (o START_PRINT acabou de medir)
                if not org and est.get("malha_z", -1.0) < 2.0:
                    try:
                        bm = consulta(["bed_mesh=probed_matrix,mesh_min,mesh_max"])["bed_mesh"]
                        if bm.get("probed_matrix"):
                            est["malha"] = bm
                        est["malha_z"] = z
                    except Exception:
                        pass
                grava_json(ESTADO, est)
                ultimo = agora
        elif estado in ("complete", "cancelled"):
            if est.get("ativo"):
                # terminou bem: a retomada não serve mais (cancelada, fica para nova tentativa)
                caminho = os.path.join(GCODES, PREFIXO + os.path.basename(est["arquivo"]))
                if estado == "complete" and os.path.exists(caminho):
                    os.remove(caminho)
                est = {"ativo": False}
                grava_json(ESTADO, est)
            pendente = False
        elif est.get("ativo") and not est.get("gerado") and not tentou:
            # erro do Klipper durante a impressão, ou placa reiniciada no meio dela
            if estado == "error" or anterior in ("printing", "paused") or pendente:
                if pronto or estado == "error":
                    gera_e_avisa(est)
                    pendente, tentou = False, True
                else:
                    pendente = True
        anterior = estado
        time.sleep(INTERVALO)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gerar", action="store_true")
    ap.add_argument("--teste", nargs=3, metavar=("ARQ", "POS", "MAQ_JSON"))
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if a.v else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    if a.teste:
        arq, pos, maqj = a.teste
        with open(maqj) as f:
            dados = json.load(f)
        est = dict(dados.get("estado", {}), arquivo=os.path.abspath(arq), posicao=int(pos))
        destino, info = gera(est, dados["maquina"], saida_dir=os.path.dirname(os.path.abspath(arq)))
        print(destino)
        print(json.dumps(info, indent=1, default=str))
        return
    if a.gerar:
        est = le_json(ESTADO)
        if not est or not est.get("arquivo"):
            sys.exit("sem estado salvo")
        sys.exit(0 if gera_e_avisa(est) else 1)
    servico()


if __name__ == "__main__":
    main()
