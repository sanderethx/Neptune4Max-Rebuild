#!/usr/bin/env python3
"""Testa a decisão do n4max_atualiza_mcus.py com um Moonraker falso (sem impressora).

Uso: python3 -B tests/teste_atualiza_mcus.py
"""
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "firmware"))
import n4max_atualiza_mcus as am  # noqa: E402

M = {"state": "ready", "print": "standby", "idle": "Idle", "ext": 0.0, "bed": 0.0,
     "mcu": "v1-8", "busy": False, "store": [], "scripts": []}


class Falso(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _ok(self, res):
        b = json.dumps({"result": res}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        p = self.path
        if p.startswith("/printer/info"):
            return self._ok({"state": M["state"]})
        if p.startswith("/printer/objects/query"):
            return self._ok({"status": {
                "print_stats": {"state": M["print"]}, "idle_timeout": {"state": M["idle"]},
                "extruder": {"target": M["ext"]}, "heater_bed": {"target": M["bed"]},
                "mcu": {"mcu_version": M["mcu"]}, "mcu rpi": {"mcu_version": M["mcu"]}}})
        if p.startswith("/machine/update/status"):
            return self._ok({"busy": M["busy"]})
        if p.startswith("/server/gcode_store"):
            return self._ok({"gcode_store": M["store"]})
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        M["scripts"].append(json.loads(self.rfile.read(n))["script"])
        self._ok("ok")


def main():
    srv = HTTPServer(("127.0.0.1", 0), Falso)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    am.MOONRAKER = f"http://127.0.0.1:{srv.server_port}"
    tmp = tempfile.mkdtemp()
    am.ESTADO = os.path.join(tmp, "estado.json")
    am.REGISTRO = os.path.join(tmp, "registro.log")
    host = {"v": "v1-11"}
    am.versao_host = lambda: host["v"]
    gravou = []

    def script_falso(*a, **k):
        gravou.append(host["v"])
        M["mcu"] = host["v"]

        class R:
            returncode = 0
        return R()
    am.subprocess.run = script_falso
    falhas = 0

    def caso(nome, cond):
        nonlocal falhas
        print(("ok   " if cond else "FALHA"), nome)
        falhas += 0 if cond else 1

    est = {}
    s = am.situacao(est)
    caso("desatualizadas quando host != placas", am.desatualizadas(s) and s["livre"])

    M["print"] = "printing"
    s = am.situacao(est)
    caso("imprimindo não é livre", not s["livre"] and s["imprimindo"])
    M["print"] = "standby"
    M["bed"] = 60.0
    caso("aquecendo não é livre", not am.situacao(est)["livre"])
    M["bed"] = 0.0
    M["busy"] = True
    caso("atualização em curso não é livre", not am.situacao(est)["livre"])
    M["busy"] = False

    # Klipper em erro: vale a última versão salva
    M["state"] = "error"
    caso("erro sem versão salva: não grava", not am.desatualizadas(am.situacao({})))
    caso("erro com versão salva antiga: grava",
         am.desatualizadas(am.situacao({"mcus": {"mcu": "v1-8", "mcu rpi": "v1-8"}})))
    M["state"] = "ready"

    # pedido da macro
    agora = time.time()
    M["store"] = [{"time": agora - 100, "type": "response", "message": "n4max-atualiza: pedido de gravar as placas"},
                  {"time": agora + 1, "type": "command", "message": "ATUALIZAR_PLACAS"},
                  {"time": agora + 2, "type": "response", "message": "n4max-atualiza: pedido de gravar as placas"}]
    d, novo = am.pedidos_novos(agora)
    caso("pedido novo detectado", novo and d == agora + 2)
    d, novo = am.pedidos_novos(d)
    caso("pedido não repete", not novo)
    M["store"] = [{"time": agora + 3, "type": "response", "message": "n4max-atualiza: placas gravadas"}]
    caso("aviso do próprio serviço não é pedido", not am.pedidos_novos(d)[1])
    M["store"] = []

    # gravação
    ok = am.grava("teste", est)
    caso("grava e confirma versões", ok and gravou == ["v1-11"] and est["mcus"]["mcu"] == "v1-11"
         and est["tentado"] == "v1-11")
    caso("aviso no console", any("placas gravadas" in x for x in M["scripts"]))
    caso("depois de gravar não há diferença", not am.desatualizadas(am.situacao(est)))

    # falha: não tenta de novo sozinho
    host["v"] = "v1-12"

    def script_falha(*a, **k):
        class R:
            returncode = 1
        return R()
    am.subprocess.run = script_falha
    ok = am.grava("teste", est)
    caso("falha detectada", not ok and est["tentado"] == "v1-12" and not est["ultimo"]["ok"])
    caso("falha avisada", any("falha" in x for x in M["scripts"]))
    s = am.situacao(est)
    caso("versão já tentada é ignorada no automático", am.desatualizadas(s) and s["host"] == est["tentado"])
    srv.shutdown()
    print("todos ok" if not falhas else f"{falhas} falha(s)")
    sys.exit(1 if falhas else 0)


if __name__ == "__main__":
    main()
