# Instalação do sistema novo (Neptune 4 Max, placa ZNP-K1 V2.0)

A imagem vai **direto no módulo eMMC** (como no OpenNept4une), gravado no PC
por um leitor USB de eMMC. Não há backup do eMMC de
fábrica (decisão do usuário): para voltar ao original, gravar a imagem oficial
da Elegoo. Configs e calibrações de fábrica estão em
`../Arquivos Originais/configs-fabrica/`.

## 1. Gravar a imagem no eMMC

Imagem: `n4max-armbian-trixie-AAAAMMDD.img` (+ `.sha256`), gerada por
`scripts/build_image.py` a partir da imagem oficial do Armbian `mkspi`
(Debian 13, kernel 6.18), com:

| Onde | O quê |
|---|---|
| `/boot/armbianEnv.txt` | `overlays=rk3328-mkspi-disable-lcd-spi` (UART1 da tela) e `user_overlays=n4max` |
| `/boot/overlay-user/n4max.dtbo` | Wi-Fi AP6212 na SDIO1 e SPI0 com 2 CS, como na fábrica (`system/n4max.dts`) |
| `/boot/n4max-wifi.txt` | nome e senha do Wi-Fi (você preenche) |
| `/usr/lib/firmware/brcm/` | calibração do AP6212 (igual à de fábrica) |
| serviço `n4max-wifi-setup` | aplica o `n4max-wifi.txt` no boot e apaga a senha do cartão |
| `/opt/n4max` | este repositório |

**Não grave a partir de uma pasta do OneDrive** (o balenaEtcher falha): copie
para `%USERPROFILE%\Downloads\n4max-imagem` e confira o SHA-256.

1. Desligue a impressora pela tela e tire da tomada.
2. Abra a tampa de baixo e retire o módulo eMMC da placa ZNP-K1.
3. Leitor USB de eMMC no PC → balenaEtcher → gravar a imagem.
4. Retire e recoloque o leitor: aparece a unidade **ARMBI_BOOT**. Abra
   `n4max-wifi.txt` no Bloco de Notas, preencha `SSID=` e `SENHA=`, salve, ejete.

## 2. Primeiro boot

1. Recoloque o eMMC, feche a tampa (o painel de baixo resfria o SoC) e ligue.
2. Aguarde ~2 minutos (o primeiro boot expande a partição). A tela fica sem UI
   até a etapa da tela.
3. Ache o IP no roteador. Se o Wi-Fi não subir, ligue um cabo de rede no conector RJ45 da placa (o Armbian usa DHCP no `eth0`).
4. `ssh root@IP` (senha inicial do Armbian: `1234`). O assistente pede uma
   senha nova para o root e cria um usuário: crie o **`mks`**.

## 3. Instalar

```bash
sudo /opt/n4max/scripts/install.sh
sudo reboot
```

O `install.sh` copia o repositório para `/home/mks/n4max` e instala Klipper
(master), MCU Linux (`klipper-mcu`), Moonraker (última tag), Voyager UI (porta 80), a config
provisória (`config/`), registros persistentes + watchdog e `harden.sh`
(SSH só por chave quando `keys/authorized_keys` existe).

## 4. Firmware do STM32

Até gravar o firmware novo, o Klipper não conecta ao STM32 (versões diferentes).
Ver `firmware.md`.

## Gerar a imagem de novo

Depois de mudar o repositório (e commitar), no Ubuntu/WSL com `pyfatfs`,
`e2fsprogs`, `dtc` e `git`:

```bash
python3 scripts/build_image.py Armbian_..._Mkspi_trixie_current_..._minimal.img n4max.img
```
