# Elegoo Neptune 4 Max — sistema modernizado

Tudo o que é preciso para reinstalar e manter a Neptune 4 Max (placa ZNP-K1
V2.0, cabeçote por cabo flat) com Armbian (Debian 13), Klipper, Moonraker e
a Voyager UI como interface web, e uma tela própria e aberta em retrato (`n4max-tela`). Só
componentes nativos do Klipper/Moonraker ou de código aberto: nada fechado de
fábrica e nenhuma extensão do Klipper fora do repositório oficial.

Irmão do [twotreesSk1-Rebuild](https://github.com/sanderethx/twotreesSk1-Rebuild):
mesma base (RK3328 "MKS PI"), mesmas macros e o mesmo método.

| Pasta | Conteúdo |
|---|---|
| `system/` | Overlay da placa (`n4max.dts`: Wi-Fi AP6212, SPI0 dos 2 acelerômetros), Wi-Fi do primeiro boot, logs persistentes + watchdog, CPU fixa |
| `scripts/` | `build_image.py` (imagem do eMMC), `install.sh`, `harden.sh`, `voyager-ui.sh` + nginx da Voyager UI |
| `firmware/` | Configs e `build_fw.sh`: STM32, MCU Linux (acelerômetros e luzes) e Katapult |
| `config/` | `printer.cfg` dividido por assunto (`n4max/`) + macros (`macros/`) + `moonraker.conf` |
| `tela/` | Gerador das imagens em retrato (`assets.py`), projeto do editor TJC, cliente `cliente/n4maxtela.py` (serviço `n4max-tela`), `tjc_upload.py` |
| `orca/` | `gera_perfis.py`: perfis do OrcaSlicer (máquina, processos por material, PLA/PLA+/PETG/ABS) |
| `tests/` | Klipper em simulação com a config e as macros; teste e emulador da tela |
| `docs/` | `instalacao.md`, `firmware.md` |

Começar por `docs/instalacao.md`.

## Hardware (levantado na máquina)

- **Placa ZNP-K1 V2.0:** RK3328 (base MKS PI, mesmo device tree da SK1) +
  STM32F401 (serigrafia STM32F402RCT6) na USART1 ↔ `/dev/ttyS0`, cristal 8 MHz.
- **Cabeçote:** placa passiva (cabo flat), sem microcontrolador.
- **Acelerômetros:** 2 × ADXL345 no SPI0 do RK3328 (`spidev0.0` cabeçote,
  `spidev0.1` mesa), lidos pelo MCU Linux do Klipper.
- **Tela:** TJC4827X243_011C (480×272, usada em retrato) em `/dev/ttyS1`.
- **Luzes:** GPIOs do RK3328 (`gpiochip2/gpio2` topo, `gpio15` cabeçote).
- **Ventoinha da placa:** FAN5 (PA15), controlada pela temperatura do RK3328.

## Decisões principais

- **Sistema:** Armbian oficial `mkspi` (Debian 13, kernel 6.18), gravado direto
  no eMMC; Wi-Fi configurado por arquivo no `/boot` (a senha é apagada no 1º boot).
- **Klipper/Moonraker:** upstream, sem modificações. Interface web: Voyager UI
  (versão fixa conferida pelo SHA-256, porta 80); Mainsail, Fluidd, câmera e a
  recuperação de queda de energia da Elegoo foram retirados.
- **STM32:** Katapult no lugar do bootloader da Elegoo (instalado uma vez pelo
  cartão SD da placa); depois o Klipper é atualizado pela serial, sem abrir a
  impressora. Ver `docs/firmware.md` (inclui a pegadinha do deployer).
- **Tela:** cliente próprio em Python (Moonraker pelo socket unix; imagens +
  `xstr`/`xpic` pela serial), 20 páginas desenhadas por script.
- **Calibração:** PID, input shaper (mzv; a mesa grande limita a aceleração a
  ~2000 mm/s²) e z-offset a quente pelo assistente da tela.

## Licença

GPL-3.0 (ver `LICENSE`). Fontes Inter sob a SIL Open Font License
(`tela/fontes/LICENSE-Inter-OFL.txt`).
