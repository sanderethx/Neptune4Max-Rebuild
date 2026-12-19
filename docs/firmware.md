# Firmware do STM32 (placa ZNP-K1 V2.0)

MCU STM32F401 (serigrafia STM32F402RCT6), cristal 8 MHz, USART1 (PA10/PA9)
ligada à `/dev/ttyS0` do RK3328 a 250000. Bootloader de fábrica da Elegoo
(32 KiB) grava o que estiver no cartão microSD **da placa-mãe** (não o da tela)
com o nome `elegoo_k1.bin` (o OpenNept4une também usa `X_4.bin`).

O slot do cartão só é acessível soltando a placa, então o cartão é usado **uma
única vez**, para trocar o bootloader da Elegoo pelo **Katapult**. Depois disso
o Klipper é gravado pela serial, sem abrir a impressora.

## 1. Katapult (uma vez, pelo cartão)

```bash
firmware/build_fw.sh katapult     # out/katapult/deployer.bin
```

1. Cartão microSD (até 32 GB) formatado em FAT32.
2. Copiar `deployer.bin` **duas vezes**, com os nomes `elegoo_k1.bin` e `X_4.bin`.
3. Impressora desligada: cartão no slot da placa-mãe; ligar e esperar 1 minuto.
4. O bootloader da Elegoo grava o deployer em `0x08008000` e o executa; o
   deployer troca o bootloader (`0x08000000`) pelo Katapult e reinicia nele.
   O arquivo gravado vira `.CUR`.
5. O cartão pode ficar na placa (o Katapult não lê cartão).

**Atenção (testado em 2026-12-07):** o Katapult é instalado, mas o deployer fica
na área da aplicação e trava depois de concluir (não volta ao Katapult): o STM32
não responde. A 1ª gravação do Klipper então precisa de um destes caminhos:
- **dois toques rápidos no RESET** da placa (entra no Katapult; `ENABLE_DOUBLE_RESET`)
  e depois a seção 2 sem o `-r`; ou
- bootloader de ROM da ST (foi o usado): ponte nos pads **BOOT0** (não há botão)
  + toque no **RESET** (não o HRST, que reinicia o RK3328), e então
  `stm32flash -b 115200 -w klipper.bin -v -S 0x08008000 -g 0x08000000 /dev/ttyS0`
  (o mks está no grupo dialout; parar o Klipper antes).

## 2. Klipper (pela serial, sempre que atualizar o Klipper)

### Automático: serviço n4max-atualiza-mcus

Um comando compila e grava as duas "placas" (STM32 pelo Katapult e o MCU Linux
`klipper_mcu`) e religa o Klipper: `bash ~/n4max/firmware/atualiza_mcus.sh`.
O serviço `n4max-atualiza-mcus` (`firmware/n4max_atualiza_mcus.py`, usuário mks) roda
esse script sozinho:

- **Depois de atualizar o Klipper pela Voyager**: quando a versão do host fica diferente
  da das placas por 1 min, ele grava as duas, mas só com a impressora parada, sem aquecer e
  sem outra atualização em curso.
- **Macro `ATUALIZAR_PLACAS`** (`config/macros/atualiza-placas.cfg`): pede a gravação na
  hora. Ela recusa se houver uma impressão em andamento ou pausada.

O `klipper_mcu` fica em `/usr/local/bin` (root): quem o instala é o serviço root
`n4max-mcu-linux`, e o mks só pode iniciá-lo (`/etc/sudoers.d/n4max-mcu-linux`, sem senha,
só esse comando). A gravação demora uns 3 min, com o Klipper desligado. O resultado
aparece no console (`n4max-atualiza: placas gravadas ...`) e em `logs/atualiza-mcus.log`.
Se falhar, ele não tenta de novo sozinho para a mesma versão: repita pela macro.
Instalação: `sudo bash ~/n4max/firmware/instalar_servico.sh`;
diagnóstico sem gravar: `python3 ~/n4max/firmware/n4max_atualiza_mcus.py --status`.

### Manual

```bash
~/n4max/firmware/build_fw.sh mainboard
sudo systemctl stop klipper
# só se o STM32 estiver rodando Klipper (na 1ª vez ele já está no Katapult):
python3 ~/katapult/scripts/flashtool.py -d /dev/ttyS0 -b 250000 -r
python3 ~/katapult/scripts/flashtool.py -d /dev/ttyS0 -b 250000 \
    -f ~/n4max/firmware/out/mainboard/klipper.bin
sudo systemctl start klipper
```

O `-r` pede ao Klipper do STM32 que reinicie no Katapult. Se não responder: dois
toques rápidos no botão RESET da placa também entram no Katapult.

Atualizar também o MCU Linux (`build_fw.sh linux` + copiar para
`/usr/local/bin/klipper_mcu` + `systemctl restart klipper-mcu`).

## Recuperação

- Katapult não responde: ponte nos pads **BOOT0** + toque no **RESET** (placa aberta)
  põe o STM32 no bootloader de ROM da ST, na mesma USART1. NÃO usar as linhas
  gpiochip1 14/15 do host (V1.0): na V2.0 derrubam o Wi-Fi.
  `stm32flash -w katapult.bin -v -S 0x08000000 /dev/ttyS0`.
- Voltar ao original: imagem oficial da Elegoo no eMMC e firmware da Elegoo
  pelo Katapult (o bootloader de cartão da Elegoo não volta).
