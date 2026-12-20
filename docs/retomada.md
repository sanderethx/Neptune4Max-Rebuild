# Retomada de impressão

Continua uma impressão interrompida por travamento da placa, erro do Klipper ou queda de
energia. Substitui a "recuperação de energia" da Elegoo, que foi retirada.

## Como funciona

O serviço `n4max-retomada` ([retomada/n4max_retomada.py](../retomada/n4max_retomada.py))
consulta o Moonraker a cada 2 s. Durante a impressão, grava a cada 5 s, com `fsync`, o
estado em `~/printer_data/retomada/estado.json`:

- o arquivo e o byte em que a impressão está;
- as temperaturas, o ventilador, o pressure advance e a velocidade/fluxo;
- o ajuste de Z feito durante a impressão;
- os objetos excluídos;
- a malha medida no início.

Se a impressão termina sem `complete`/`cancelled`, o serviço gera
`RETOMAR_<arquivo>.gcode` na lista de arquivos e avisa no console. Isso acontece quando o
Klipper entra em erro, ou quando a placa reinicia com uma impressão em andamento.

Para continuar, **imprima o `RETOMAR_…`**. Antes de iniciar, confira se a peça continua
firme na mesa. O arquivo faz, nesta ordem:

1. Aquece a mesa (o bico só a 150 °C), sobe o Z 10 mm e faz o home de X/Y.
2. Vai a um **ponto livre no fundo ou na frente da mesa** (o fundo tem preferência) e espera a
   mesa estabilizar por 5 min.
   - O ponto fica nos 40 mm do fundo ou da frente do Y.
   - O bico, a sonda e a purga ficam a pelo menos 60 mm do contorno das peças (o
     `EXCLUDE_OBJECT_DEFINE`, ou a área já impressa).
   - Como a mesa anda em Y, o pórtico do X ocupa todo o X e desce com o Z. Se a peça é mais
     alta que o ponto mais baixo dele, a faixa do pórtico (`PORTICO_Y` / `PORTICO_ALT`) não
     pode cruzar nenhuma peça.
   - Sem cooler no eixo X (`COOLER_X = False`), o perfil fica de 25 a 45 mm atrás do bico e
     a 55 mm de altura. Com o cooler (`COOLER_X = True`), a faixa vai de 40 mm à frente a
     110 mm atrás e desce até 5 mm do bico. A mesma chave existe em `orca/gera_perfis.py`.
   - Entre os pontos válidos, prefere o mais à esquerda.
3. Desce a sonda (`PROBE`) nesse ponto e referencia o Z.
4. Compensa a diferença de altura da mesa entre esse ponto e o centro, onde o Z foi
   referenciado no início da impressão. A diferença vem da malha da própria impressão ou da
   malha de referência `retomada`.
5. Aquece o bico e faz uma linha de purga junto ao ponto livre.
6. Sobe acima da peça e vai até a última posição do G-code. Lá, restaura o modo de
   extrusão, a retração, o objeto ativo e a velocidade.
7. Continua **do byte exato** onde parou.

Se a retomada também for interrompida, a próxima volta ao arquivo original, sem acumular
compensações. Quando a impressão termina, o `RETOMAR_…` é apagado. Se ela for cancelada, o
arquivo fica, para você tentar de novo.

## Calibração (uma vez)

Rode `CALIBRAR_RETOMADA` com a mesa vazia. A macro:

1. aquece a mesa a 70 °C (`BED=` para mudar);
2. mede a malha da mesa inteira e salva como perfil `retomada`;
3. reinicia o Klipper.

Sem essa malha a retomada ainda funciona: a altura do ponto livre vem da borda da malha da
impressão, e o arquivo avisa para conferir a primeira camada.

## Limites

- A posição gravada pode ter até ~5 s de atraso, e o Klipper lê o arquivo ~2 s à frente
  do movimento. Por isso, um trecho curto pode ser repetido ou pulado.
- Abaixo do `fade_end` (10 mm) a compensação da malha só vale no ponto da retomada. Em
  peças baixas, confira a primeira camada retomada.
- Se não houver ponto livre no fundo nem na frente (uma peça alta que ocupa quase todo o Y
  da mesa), o arquivo não é gerado e o console avisa.

## Comandos

```
sudo bash ~/n4max/retomada/instalar.sh              # instala o serviço e a macro
python3 ~/n4max/retomada/n4max_retomada.py --gerar  # gera de novo a partir do estado salvo
journalctl -u n4max-retomada -n 50                  # registro do serviço
```
