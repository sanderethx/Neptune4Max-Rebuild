#!/usr/bin/env python3
"""Atualiza o firmware das placas (placa-mãe STM32 e MCU Linux) quando o Klipper do host muda.

Serviço n4max-atualiza-mcus (usuário mks; o MCU Linux é instalado pelo serviço root
n4max-mcu-linux, liberado só para ele em /etc/sudoers.d). Roda firmware/atualiza_mcus.sh:
  - sozinho, quando a versão do Klipper do host fica diferente da das placas (depois de
    atualizar o Klipper pela Voyager) e a impressora está parada, sem aquecer;
  - quando pedido pela macro ATUALIZAR_PLACAS (config/macros/atualiza-placas.cfg).
Nunca grava com a impressão em andamento ou pausada. A gravação automática é tentada
uma vez por versão; se falhar, repete só pela macro. Registro na Voyager:
~/printer_data/logs/atualiza-mcus.log.

Uso:
  n4max_atualiza_mcus.py            serviço
  n4max_atualiza_mcus.py --status   mostra as versões e o que o serviço faria
"""
import json
import logging
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request

MOONRAKER = "http://127.0.0.1:7125"
AQUI = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(AQUI, "atualiza_mcus.sh")
KLIPPER = os.path.expanduser("~/klipper")
DADOS = os.path.expanduser("~/printer_data")
ESTADO = os.path.join(DADOS, "atualiza-mcus", "estado.json")
REGISTRO = os.path.join(DADOS, "logs", "atualiza-mcus.log")
MCUS = ("mcu", "mcu rpi")
PEDIDO = "n4max-atualiza: pedido"      # resposta escrita pela macro ATUALIZAR_PLACAS
INTERVALO = 3.0          # s entre consultas
ESTAVEL = 60.0           # s de diferença de versão (sem atualização em curso) antes de gravar

log = logging.getLogger("atualiza-mcus")


# ---------------------------------------------------------------- Moonraker

def _get(caminho):
    with urllib.request.urlopen(MOONRAKER + caminho, timeout=5) as r:
        return json.load(r)["result"]


def consulta(*objetos):
    q = "&".join(urllib.parse.quote(o, safe="=,") for o in objetos)
    return _get("/printer/objects/query?" + q)["status"]


def avisa(msg):
    """Mensagem no console da Voyager. Falha silenciosa: é só aviso."""
    try:
        dados = json.dumps({"script": f'RESPOND PREFIX="n4max-atualiza:" MSG="{msg}"'}).encode()
        req = urllib.request.Request(MOONRAKER + "/printer/gcode/script", data=dados,
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10).read()
    except Exception:
        pass


# ---------------------------------------------------------------- versões

def versao_host():
    """A mesma string que o Klipper usa (scripts/make_version.py)."""
    r = subprocess.run(["git", "-C", KLIPPER, "describe", "--always", "--tags", "--long", "--dirty"],
                       capture_output=True, text=True, timeout=30)
    return r.stdout.strip() or None


def le_estado():
    try:
        with open(ESTADO) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def grava_estado(est):
    os.makedirs(os.path.dirname(ESTADO), exist_ok=True)
    tmp = ESTADO + ".tmp"
    with open(tmp, "w") as f:
        json.dump(est, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, ESTADO)


def situacao(est):
    """Lê Klipper/Moonraker. Devolve dict com host, mcus, pronto, livre, motivo."""
    s = {"host": versao_host(), "mcus": None, "pronto": False, "livre": False, "motivo": ""}
    try:
        info = _get("/printer/info")
        s["pronto"] = info.get("state") == "ready"
    except Exception:
        s["motivo"] = "Moonraker/Klipper sem resposta"
        return s
    if s["pronto"]:
        st = consulta("print_stats=state", "idle_timeout=state", "extruder=target",
                      "heater_bed=target", *(m + "=mcu_version" for m in MCUS))
        s["mcus"] = {m: st.get(m, {}).get("mcu_version") for m in MCUS}
        imprimindo = st["print_stats"]["state"] in ("printing", "paused")
        ocupado = st["idle_timeout"]["state"] == "Printing"
        quente = st["extruder"]["target"] > 0 or st["heater_bed"]["target"] > 0
        s["livre"] = not (imprimindo or ocupado or quente)
        s["imprimindo"] = imprimindo
        if not s["livre"]:
            s["motivo"] = "imprimindo/pausada" if imprimindo else "ocupada ou aquecendo"
    else:
        # Klipper em erro (ex.: placas com protocolo antigo): vale a última versão lida.
        s["mcus"] = est.get("mcus")
        s["imprimindo"] = False
        s["livre"] = True
    try:
        if _get("/machine/update/status").get("busy"):
            s["livre"] = False
            s["motivo"] = "atualização em curso"
    except Exception:
        pass
    return s


def desatualizadas(s):
    return bool(s["host"] and s["mcus"]) and any(v != s["host"] for v in s["mcus"].values())


# ---------------------------------------------------------------- gravação

def grava(motivo, est):
    host = versao_host()
    log.info("gravando as placas (%s): Klipper %s", motivo, host)
    est["tentado"] = host
    grava_estado(est)
    with open(REGISTRO, "a") as reg:
        reg.write(f"\n===== {time.strftime('%F %T')} {motivo}: Klipper {host}\n")
        reg.flush()
        r = subprocess.run(["nice", "bash", SCRIPT], stdout=reg, stderr=subprocess.STDOUT)
    ok = r.returncode == 0
    # atualiza_mcus.sh religa o Klipper mesmo se falhar; espera ele voltar
    for _ in range(40):
        try:
            if _get("/printer/info").get("state") == "ready":
                break
        except Exception:
            pass
        time.sleep(3)
    s = situacao(est)
    if s["pronto"] and s["mcus"]:
        est["mcus"] = s["mcus"]
    ok = ok and s["pronto"] and not desatualizadas(s)
    est["ultimo"] = {"quando": time.strftime("%F %T"), "host": host, "ok": ok}
    grava_estado(est)
    msg = (f"placas gravadas com o Klipper {host}" if ok else
           "falha ao gravar as placas; veja logs/atualiza-mcus.log")
    log.info(msg)
    avisa(msg)
    return ok


def pedidos_novos(desde):
    """Pedidos da macro ATUALIZAR_PLACAS no console depois de 'desde'."""
    try:
        itens = _get("/server/gcode_store?count=50")["gcode_store"]
    except Exception:
        return desde, False
    novo = False
    for it in itens:
        if it["time"] > desde:
            desde = it["time"]
            if it.get("type") == "response" and PEDIDO in it.get("message", ""):
                novo = True
    return desde, novo


def servico():
    est = le_estado()
    desde = time.time()
    diferente_desde = None
    log.info("serviço iniciado; Klipper do host %s", versao_host())
    while True:
        time.sleep(INTERVALO)
        try:
            s = situacao(est)
        except Exception as e:
            log.warning("consulta falhou: %s", e)
            continue
        if s["pronto"] and s["mcus"] and s["mcus"] != est.get("mcus"):
            est["mcus"] = s["mcus"]
            grava_estado(est)
        desde, pedido = pedidos_novos(desde)
        if pedido:
            if s.get("imprimindo"):
                avisa("impressão em andamento: placas não gravadas")
            else:
                avisa("gravando as placas; o Klipper fica desligado por uns 3 min")
                grava("pedido pela macro", est)
            diferente_desde = None
            continue
        if not desatualizadas(s) or s["host"] == est.get("tentado"):
            diferente_desde = None
            continue
        if not s["livre"]:
            diferente_desde = None
            continue
        diferente_desde = diferente_desde or time.time()
        if time.time() - diferente_desde >= ESTAVEL:
            avisa(f"Klipper {s['host']} e placas {sorted(set(s['mcus'].values()))}: gravando")
            grava("automático", est)
            diferente_desde = None


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if "--status" in sys.argv:
        est = le_estado()
        s = situacao(est)
        print(json.dumps({"situacao": s, "estado": est, "desatualizadas": desatualizadas(s)},
                         indent=1, ensure_ascii=False))
        return
    servico()


if __name__ == "__main__":
    main()
