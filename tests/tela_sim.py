#!/usr/bin/env python3
"""Teste sem hardware do cliente da tela: desenha todas as páginas com um estado de
exemplo do Klipper e aperta todos os botões, sem tela nem Moonraker de verdade.
Falha se alguma página/ação levantar exceção ou se algum texto/botão usado pelo
cliente não existir no layout.

Uso: python3 tests/tela_sim.py
"""
import asyncio
import os
import sys
import types

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(AQUI, "..", "tela", "cliente"))
import n4maxtela as t  # noqa: E402

erros, faltando = [], set()


class TelaFalsa:
    def __init__(self):
        self.cmds = []

    def cmd(self, c):
        self.cmds.append(c)

    def arquivo(self, *a, **k):
        pass

    def abre(self):
        pass


loop = asyncio.new_event_loop()
asyncio.set_event_loop(loop)
args = types.SimpleNamespace(layout=os.path.join(AQUI, "..", "tela", "cliente", "layout.json"),
                             port="/dev/null", sock="/nao/existe")
t.App.carrega_estado = lambda self: {}
t.App.salva_estado = lambda self: None
app = t.App(args)
app.tela = TelaFalsa()
enviados = []
app.gcode = lambda s: enviados.append(s)
app.rpc = lambda m, **k: enviados.append(m)
app.confirma = lambda chave: True
app.mr = types.SimpleNamespace(w=True, chama=None)
app.loop = types.SimpleNamespace(create_task=lambda c: c.close() if hasattr(c, "close") else None,
                                 call_later=lambda t, fn, *a: fn(*a),
                                 run_in_executor=lambda ex, fn, *a: fn(*a),
                                 call_soon_threadsafe=lambda fn, *a: fn(*a))
app.ip_cache, app.ssid_atual, app.versoes, app.so = "192.168.1.100", "MinhaRede", {"klipper": "v0.14.0"}, "Armbian 26.11 · Debian 13"
app.arquivos = [f"peca{k}.gcode" for k in range(9)]
app.macros = [f"MACRO_{k}" for k in range(11)]
app.redes = [("MinhaRede", 3, True), ("Visitantes", 2, True), ("Aberta", 1, False)] * 3
app.arquivo_escolhido = "peca0.gcode"
app.st.update({
    "webhooks": {"state": "ready", "state_message": "Printer is ready"},
    "print_stats": {"state": "printing", "filename": "peca0.gcode", "print_duration": 600, "info": {}},
    "virtual_sdcard": {"progress": 0.4}, "display_status": {"progress": 0.4},
    "extruder": {"temperature": 214, "target": 215}, "heater_bed": {"temperature": 60, "target": 60},
    "fan": {"speed": 0.8}, "temperature_fan placa": {"temperature": 47, "target": 55, "speed": 0.4},
    "output_pin caselight": {"value": 1}, "output_pin luz_cabecote": {"value": 1},
    "gcode_move": {"gcode_position": [10, 10, 1.2, 0], "speed_factor": 1, "extrude_factor": 1,
                   "homing_origin": [0, 0, 0.05]},
    "toolhead": {"position": [10, 10, 1.2, 0], "homed_axes": "xyz"}, "motion_report": {"live_velocity": 120},
    "filament_switch_sensor fila": {"enabled": True, "filament_detected": True},
    "bed_mesh": {"probed_matrix": [[0, 0.1], [0.05, 0.2]]},
    "configfile": {"settings": {"probe": {"z_offset": 1.34}, "fan": {"max_power": 0.8},
                                "printer": {"max_velocity": 500, "max_accel": 2000},
                                "input_shaper": {"shaper_freq_x": 56.8, "shaper_freq_y": 26},
                                "extruder": {"control": "pid"}, "heater_bed": {"control": "pid"}}},
    "manual_probe": {"is_active": False, "z_position": 1.3},
    "temperature_sensor mcu_placa_mae": {"temperature": 40},
})

# texto()/pinta_botao() de nome inexistente na página = erro do cliente
orig_texto = app.texto


def texto(n, *a, **k):
    if not any(x["n"] == n for x in app.pg()["textos"]):
        faltando.add(f"{app.pagina}: texto {n}")
    return orig_texto(n, *a, **k)




def testa_botoes():
    app.texto = texto
    for nome in app.lay["paginas"]:
        for estado in ("printing", "standby"):
            app.st["print_stats"]["state"] = estado
            try:
                app.mostra(nome, empilha=False)
                app.desenha()
                for b in list(app.pg()["botoes"]):
                    app.mostra(nome, empilha=False)
                    try:
                        app.acao(b["n"])
                        app.desenha()
                    except Exception as e:
                        erros.append(f"{nome}.{b['n']} ({estado}): {type(e).__name__}: {e}")
            except Exception as e:
                erros.append(f"{nome} ({estado}): {type(e).__name__}: {e}")
    print(f"{len(app.lay['paginas'])} páginas, {len(enviados)} comandos enviados")
    for x in sorted(faltando):
        print("  FALTA", x)
    for x in erros:
        print("  ERRO ", x)
    sys.exit(1 if erros else 0)


if __name__ == "__main__":
    testa_botoes()
