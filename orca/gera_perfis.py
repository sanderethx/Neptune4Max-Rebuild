#!/usr/bin/env python3
"""Gera os perfis do OrcaSlicer da Elegoo Neptune 4 Max ("- Sander-N4Max").

Cada perfil herda do perfil de sistema da Elegoo (Neptune 4 Max 0.4) ou da
biblioteca de filamentos do Orca e só guarda o que muda: limites reais do
Klipper (500 mm/s, 2000 mm/s²: o input shaper do Y, mesa grande, limita a
~2100), G-codes das macros (START_PRINT em etapas, END_PRINT, PAUSE, M600) e
ajustes por material. Igual ao gerador da TwoTrees SK1.

Processos em uma versão por material (PLA, PETG, ABS: suporte diferente); o
PLA+ usa os processos de PLA.

Uso: gera_perfis.py --importar PASTA [--host IP] [--cooler]
       (arquivos para Arquivo → Importar → Importar configurações)
       --cooler: cooler preso no eixo X (o padrão é COOLER_X abaixo)
"""
import json
import os
import sys

SUFIXO = " - Sander-N4Max"
VERSAO = "2.4.0.15"
MAQUINA = "Elegoo Neptune 4 Max 0.4" + SUFIXO

# Cooler preso no eixo X (mesma chave em retomada/n4max_retomada.py). Muda a folga do
# cabeçote para imprimir uma peça de cada vez (Sequência de impressão: por objeto).
COOLER_X = False
FOLGA_CABECOTE = {
    # raio em volta do bico; altura do bico até o pórtico (peças, menos a última, abaixo disso)
    False: {"extruder_clearance_radius": "55",          # medido em 20/12/2026
            "extruder_clearance_height_to_rod": "55"},  # bico ao fundo do perfil do X (medido)
    True:  {"extruder_clearance_radius": "55",
            "extruder_clearance_height_to_rod": "5"},   # o cooler pende até 5 mm do bico
}

# perfis de sistema da Elegoo (resources/profiles/Elegoo, Orca 2.4)
PROCESSOS = (
    "0.12mm Fine @Elegoo N4Max 0.4 nozzle",
    "0.16mm Optimal @Elegoo N4Max 0.4 nozzle",
    "0.20mm Standard @Elegoo N4Max 0.4 nozzle",
    "0.20mm Strength @Elegoo N4Max 0.4 nozzle",
    "0.24mm Draft @Elegoo N4Max 0.4 nozzle",
    "0.28mm Extra Draft @Elegoo N4Max 0.4 nozzle",
)


def maquina(host, cooler=COOLER_X):
    return {
        **FOLGA_CABECOTE[cooler],
        "extruder_clearance_height_to_lid": "430",   # sem tampa: o limite é a altura útil
        "inherits": "Elegoo Neptune 4 Max 0.4 nozzle",
        "printer_settings_id": MAQUINA,
        "host_type": "moonraker",
        "print_host": host,
        "default_print_profile": processo(PROCESSOS[2], "PLA"),
        "default_filament_profile": ["Elegoo PLA+" + SUFIXO],
        "machine_start_gcode": (
            "SET_PRINT_STATS_INFO TOTAL_LAYER_COUNT={total_layer_count}\n"
            "START_PRINT BED={bed_temperature_initial_layer_single} "
            "EXTRUDER={nozzle_temperature_initial_layer[0]} MATERIAL={filament_type[0]} ETAPAS=1 "
            # Cool Plate = placa fria (a Supertack aquece, com temperatura mais baixa): a impressora não aquece a mesa (macros M140/M190)
            "PLACA_FRIA={if curr_bed_type==\"Cool Plate\"}1{else}0{endif}\n"
            # uma etapa por linha: o Klipper atende o cancelamento entre elas
            "_INICIO_MESA\n" + "_INICIO_SOAK MAX=1\n" * 5 +
            "_INICIO_HOME\n_INICIO_MALHA\n_INICIO_BICO\n_INICIO_FIM"),
        "machine_end_gcode": "END_PRINT",
        "printable_height": "430",            # = position_max do stepper_z (n4max/mainboard.cfg)
        "before_layer_change_gcode": ";BEFORE_LAYER_CHANGE\n;[layer_z]",
        "layer_change_gcode": "SET_PRINT_STATS_INFO CURRENT_LAYER={layer_num + 1}\n;AFTER_LAYER_CHANGE\n;[layer_z]",
        "machine_pause_gcode": "PAUSE",
        "change_filament_gcode": "M600",      # troca de cor: pausa + descarrega (macro M600)
        # limites reais do Klipper (n4max/motion.cfg): sem isso a estimativa de tempo erra
        "machine_max_speed_x": ["500", "200"],
        "machine_max_speed_y": ["500", "200"],
        "machine_max_speed_z": ["10", "10"],
        "machine_max_acceleration_x": ["2000", "1000"],
        "machine_max_acceleration_y": ["2000", "1000"],
        "machine_max_acceleration_z": ["100", "100"],
        "machine_max_acceleration_extruding": ["2000", "1000"],
        "machine_max_acceleration_retracting": ["2000", "1000"],
        "machine_max_acceleration_travel": ["2000", "1000"],
        # escolha da placa no Orca (cada filamento tem a temperatura de cada placa);
        # o usuário usa placa fria (Cool Plate) na Neptune
        "support_multi_bed_types": "1",
        "default_bed_type": "Cool Plate",
        "auxiliary_fan": "0",                  # a Neptune não tem ventoinha lateral
        "support_air_filtration": "0",         # nem filtro
        "z_hop": ["0.4"],                      # lição da SK1: bico batendo na peça deslocava camadas
        "z_hop_types": ["Auto Lift"],
        "retract_lift_below": ["478"],
    }


# ajustes comuns a todos os processos
PROCESSO_COMUM = {
    "default_acceleration": "2000",
    "outer_wall_acceleration": "1500",
    "inner_wall_acceleration": "2000",
    "top_surface_acceleration": "1500",
    "initial_layer_acceleration": "500",
    "travel_acceleration": "2000",
    "travel_speed": "300",                    # mesa de 430 mm em Y: deslocamento mais calmo
    "exclude_object": "1",                    # EXCLUDE_OBJECT_DEFINE (purga e malha adaptativas)
    "gcode_label_objects": "1",
    "brim_type": "no_brim",
    "elefant_foot_compensation": "0.1",       # base da 1ª camada sem "pé de elefante"
    "seam_slope_type": "external",            # costura "scarf" nas paredes externas
}
# perfis de qualidade: Arachne (larguras variáveis)
QUALIDADE = {"wall_generator": "arachne"}
PROCESSO_EXTRA = {
    "0.12mm Fine @Elegoo N4Max 0.4 nozzle": QUALIDADE,
    "0.16mm Optimal @Elegoo N4Max 0.4 nozzle": QUALIDADE,
}

# Suporte por material (no Orca a folga e a interface ficam no processo): cada
# processo sai em uma versão por material, e cada filamento só aparece com os
# processos do seu material. Valores testados na SK1 (PETG soldava com o padrão).
MATERIAIS = {
    "PLA": {
        "support_top_z_distance": "0.2",
        "support_interface_top_layers": "2",
        "support_interface_spacing": "0.2",       # 0 = interface maciça, difícil de soltar
        "support_object_xy_distance": "0.35",
    },
    "PETG": {                                     # PETG gruda em si mesmo: mais folga
        "support_top_z_distance": "0.25",
        "support_bottom_z_distance": "0.25",
        "support_interface_top_layers": "2",
        "support_interface_spacing": "0.4",
        "support_object_xy_distance": "0.6",
    },
    "ABS": {
        "support_top_z_distance": "0.2",
        "support_interface_top_layers": "2",
        "support_interface_spacing": "0.3",
        "support_object_xy_distance": "0.4",
    },
}


def processo(base, material):
    """'0.20mm Standard @Elegoo N4Max 0.4 nozzle' + 'PETG' -> '0.20mm Standard @N4Max PETG - Sander-N4Max'"""
    curto = base.replace("@Elegoo N4Max 0.4 nozzle", "@N4Max")
    return f"{curto} {material}{SUFIXO}"


PLACAS = ("cool_plate_temp", "eng_plate_temp", "hot_plate_temp", "textured_plate_temp",
          "supertack_plate_temp", "textured_cool_plate_temp")


def placas(temp, inicial=None, fria=None, supertack=None):
    """Temperatura da mesa em todas as placas; fria = (temp, 1ª camada) da Cool Plate
    (0 = o Orca avisa que o material não serve nessa placa; com a Cool Plate a
    impressora não aquece a mesa, PLACA_FRIA=1); supertack = temperatura da
    Supertack (mais baixa, igual na 1ª camada)."""
    d = {}
    for k in PLACAS:
        d[k] = [str(temp)]
        d[k + "_initial_layer"] = [str(inicial if inicial is not None else temp)]
    if fria is not None:
        d["cool_plate_temp"], d["cool_plate_temp_initial_layer"] = [str(fria[0])], [str(fria[1])]
    if supertack is not None:
        d["supertack_plate_temp"] = d["supertack_plate_temp_initial_layer"] = [str(supertack)]
    return d


# nome -> (material dos processos, perfil pai)
FILAMENTOS = {
    # placa fria: PLA a 40 °C (45 na 1ª camada); a sonda é indutiva e o z-offset foi
    # medido com a mesa a 60 °C: conferir a 1ª camada nessa placa e ajustar ao vivo
    "Elegoo PLA": ("PLA", "Elegoo PLA @EN4 Series", dict(placas(60, fria=(40, 45), supertack=35), **{
        "filament_vendor": ["Elegoo"],
        "nozzle_temperature": ["210"],
        "nozzle_temperature_initial_layer": ["215"],
        "default_filament_colour": ["#FFFFFF"],
    })),
    "Elegoo PLA+": ("PLA", "Elegoo PLA+ @EN4 Series", dict(placas(60, fria=(40, 45), supertack=35), **{
        "filament_vendor": ["Elegoo"],
        "filament_type": ["PLA"],                 # START_PRINT MATERIAL=PLA
        "nozzle_temperature": ["220"],
        "nozzle_temperature_initial_layer": ["225"],
        # sistema: 20 mm³/s. Começa em 16 (na SK1 o PLA+ travava acima de 13);
        # subir depois do teste de fluxo volumétrico
        "filament_max_volumetric_speed": ["16"],
        "default_filament_colour": ["#FFFFFF"],
    })),
    "Elegoo PETG": ("PETG", "Elegoo PETG @EN4 Series", dict(placas(75, 75, fria=(0, 0), supertack=50), **{
        "filament_vendor": ["Elegoo"],
        "nozzle_temperature": ["240"],
        "nozzle_temperature_initial_layer": ["245"],
        "support_material_interface_fan_speed": ["100"],  # interface fria não funde na peça
        "default_filament_colour": ["#FFFFFF"],
    })),
    "ABS": ("ABS", "Generic ABS @System", dict(placas(100, fria=(0, 0)), **{
        # mesa da Neptune limitada a 110 °C no Klipper (heater_bed max_temp)
        "nozzle_temperature": ["245"],
        "nozzle_temperature_initial_layer": ["250"],
        "close_fan_the_first_x_layers": ["3"],
        "fan_max_speed": ["30"],                  # ABS empena com vento
        "fan_min_speed": ["10"],
        "filament_shrink": ["99.4%"],             # ABS encolhe ~0,6% ao esfriar
        "default_filament_colour": ["#FFFF00"],
    })),
}


def grava(pasta, nome, dados):
    os.makedirs(pasta, exist_ok=True)
    dados = dict(dados, type=os.path.basename(pasta))
    with open(os.path.join(pasta, nome + ".json"), "w", encoding="utf-8") as fh:
        json.dump(dados, fh, ensure_ascii=False, indent=4, sort_keys=True)
    print("criado:", nome)


def main():
    a = sys.argv[1:]
    if not a or a[0] != "--importar" or len(a) < 2:
        sys.exit(__doc__)
    raiz = a[1]
    host = a[a.index("--host") + 1] if "--host" in a else "192.168.1.100"
    cooler = "--cooler" in a or COOLER_X
    grava(os.path.join(raiz, "machine"), MAQUINA,
          dict(maquina(host, cooler), name=MAQUINA, **{"from": "User", "version": VERSAO}))
    for material, suporte in MATERIAIS.items():
        for base in PROCESSOS:
            nome = processo(base, material)
            dados = dict(PROCESSO_COMUM, **PROCESSO_EXTRA.get(base, {}), **suporte)
            dados.update({"name": nome, "inherits": base, "print_settings_id": nome,
                          "compatible_printers": [MAQUINA], "from": "User", "version": VERSAO})
            grava(os.path.join(raiz, "process"), nome, dados)
    for nome_base, (material, pai, ajustes) in FILAMENTOS.items():
        nome = nome_base + SUFIXO
        dados = dict(ajustes)
        dados.update({"name": nome, "inherits": pai, "filament_settings_id": [nome],
                      "compatible_printers": [MAQUINA],
                      # só com os processos do mesmo material (suporte certo)
                      "compatible_prints": [processo(b, material) for b in PROCESSOS],
                      "from": "User", "version": VERSAO})
        grava(os.path.join(raiz, "filament"), nome, dados)


if __name__ == "__main__":
    main()
