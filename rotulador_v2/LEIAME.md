# Rotulador de medidores (esquema v2.2)

App local para rotular fotos de medidor. Roda no seu computador, sem internet e sem instalar nada além do Python.

## 1. Abrir

- **Mac:** dê duplo clique em `ABRIR_MAC.command`. Se o Mac bloquear ("não foi possível verificar" / "desenvolvedor não identificado"):
  - **macOS 15 (Sequoia) ou mais novo:** clique em **OK**, abra **Ajustes do Sistema → Privacidade e Segurança**, role até o fim, clique em **Abrir Mesmo Assim** ao lado de `ABRIR_MAC.command` e confirme com sua senha. Depois dê duplo clique de novo.
  - **macOS 14 ou anterior:** clique com o botão direito no arquivo → **Abrir** → **Abrir**.
- **Windows:** dê duplo clique em `ABRIR_WINDOWS.bat`. Se aparecer "O Windows protegeu o computador", clique em **Mais informações** → **Executar assim mesmo**.

Uma janela preta abre e o navegador abre sozinho em `http://localhost:8765`. **Deixe a janela preta aberta** enquanto rotula; fechar ela encerra o app. Se o navegador não abrir, copie o endereço que aparece na janela preta.

Sem Python? Instale em <https://www.python.org/downloads/> (no Windows, marque **Add python.exe to PATH**) e abra de novo.

## 2. Rotular

1. Digite seu nome (sempre o mesmo, para continuar de onde parou), escolha o **conjunto** (Piloto ou Principal, quando houver os dois) e quantas fotos quer fazer agora.
2. Para cada foto, siga a ordem da tela: **cena** → **quadro amarelo** → **legível?** → **leitura** (se Sim) ou **motivo principal** (se Não) → `Enter`.
3. Tudo é salvo a cada foto. Pode fechar e voltar outro dia: o app continua de onde parou, e cada conjunto tem o próprio progresso.
4. **Nunca abra e salve os CSVs de `rotulos_v2/` pelo Excel:** ele apaga os zeros à esquerda das leituras. E com o app aberto, nem abra: o Excel trava o arquivo e o app não consegue salvar.
5. **Use uma aba só.** Se abrir o rotulador em duas abas com o mesmo nome, a segunda a salvar uma foto recebe um aviso (com o nome da foto) e o rótulo já gravado é mantido.
6. **Voltar não perde nada:** se você voltar para corrigir a anterior no meio de uma foto nova, o que já marcou ou digitou nela volta preenchido quando chegar de novo a ela.
7. **Versão anterior:** se você já rotulou um conjunto com uma versão anterior do rotulador (v2.0 com vários motivos por foto, ou v2.1 com a regra de cena antiga), esta versão não continua nem mexe naquele arquivo e avisa na tela inicial. Use outro nome ou fale com o Davi.

| tecla | o quê |
|---|---|
| `1` `2` `3` | cena: digital · eletromecânico · sem display (antes de marcar Legível ou enquanto a cena não é digital/eletromecânico; depois, clique no botão) |
| `A` / `D` | quadro amarelo: certo / errado |
| `S` | legível: sim (o campo de leitura abre e recebe o cursor) |
| números | a leitura (com Legível = Sim, os números sempre vão para a leitura, mesmo com o cursor fora do campo) |
| `N` | legível: não (o motivo aparece) |
| `Q` | motivo: reflexo |
| `W` | motivo: foco |
| `E` | motivo: obstrução/tampa |
| `R` | motivo: display apagado |
| `T` | motivo: outro |
| `Y` | motivo: distância/enquadramento (nova na v2.2; as outras teclas não mudaram) |
| `Enter` | salvar e ir para a próxima (funciona também dentro do campo) |
| `Esc` | sair do campo de leitura (para usar `A` `D` `N` `X`) |
| `Backspace` (Mac: `delete`) | voltar e corrigir a anterior; com Legível = Sim, apaga dígito da leitura (use o botão Voltar) |
| `X` | pular a foto (fica registrado como pulada) |
| `Z` ou clique na foto | ampliar (clique de novo na foto ampliada para aproximar) |
| `O` | mostrar/ocultar o quadro amarelo |
| `?` | mostrar as definições |

O motivo é um só: outra tecla de motivo troca a escolha, a mesma tecla não desmarca.

Com o cursor no campo de leitura, só números, Backspace, `Enter` e `Esc` funcionam: nenhuma letra é atalho ali dentro (saia com `Esc` para usar `A`, `D`, `N` ou `X`). Fluxo típico de uma foto legível: `1` `A` `S`, digita a leitura, `Enter`. De uma ilegível: `1` `D` `N` `Q`, `Enter`. De uma sem display: `3` `Enter`.

## 3. Regras da calibração (v2.2)

Saíram da reunião de calibração do piloto, foto a foto. Valem para todas as fotos:

1. **Cena:** a pergunta é **"dá para identificar o tipo do medidor?"**, não "aparece um display?". Se o medidor está tão longe, coberto ou escuro que não dá para dizer se é digital ou eletromecânico, é **Sem display**. Se dá para identificar o tipo, mas não para ler os dígitos, é **Digital** ou **Eletromecânico**, com Legível **Não** e o motivo.
2. **Motivo:** um só, o **principal**: quando há mais de um problema, o que mais impede a leitura. Medidor longe demais ou display cortado pela borda da foto agora tem opção própria, **distância/enquadramento** (`Y`).
3. **Legível:** medidor longe ou reflexo leve **não** tornam a foto ilegível se você lê todos os dígitos com certeza. Reflexo, display apagado ou qualquer outra coisa que deixe **um** dígito em dúvida torna ilegível.
4. **Leitura:** display com dois números → digite só o que corresponde à **leitura de consumo** (no medidor visto no piloto, o de cima). Os zeros à esquerda ficam, como sempre.
5. **Quadro:** **Certo** só se o quadro amarelo cobre **100%** dos dígitos da leitura. Quadro que corta **qualquer** dígito, ou que não marca o display, é **Errado**.

## 4. Definições

**1. Cena** (escolha uma):

- **Digital:** medidor eletrônico, a leitura aparece num display LCD/LED com números de sete segmentos.
- **Eletromecânico:** roletes numerados que giram (ciclométrico) ou relógios de ponteiro; costuma ter um disco metálico.
- **Sem display:** quando **não dá para identificar o tipo do medidor**: medidor longe ou coberto demais, foto escura ou borrada a ponto de não se saber se é digital ou eletromecânico, fachada, portão, poste, caixa fechada, padrão de entrada, algo que não é medidor, foto toda preta. **Legível fica Não automaticamente** e não há quadro nem motivo.

**Dá para dizer o tipo, mas não ler os dígitos** (display apagado, reflexo, borrado, escuro, longe): não é "sem display". Escolha Digital ou Eletromecânico, marque Legível **Não** e o motivo principal. No piloto, quase todas as discordâncias de cena foram a fronteira entre esses dois casos.

**2. Quadro amarelo** (só digital e eletromecânico). O app desenha sobre a foto o retângulo que um detector automático achou. Ele **não** diz nada sobre a leitura; você julga se ele está no lugar certo.

- **Certo:** o quadro cobre **100%** dos dígitos da leitura de consumo. Pode sobrar borda, a unidade (kWh) ou um código curto ao lado.
- **Errado:** o quadro corta **qualquer** dígito da leitura (mesmo que só um pedaço dele fique de fora), ou não marca o display (número de série, tensão, etiqueta, a outra linha do display).
- **Sem quadro:** o detector não achou nada nesta foto. O app marca sozinho; não há o que escolher. (Se não estiver vendo o quadro, aperte `O`: ele pode estar oculto.)

**3. Leitura legível:** **Sim** só se você lê **todos** os dígitos da parte inteira **sem chutar nenhum**. Medidor longe ou reflexo leve não mudam isso: se todos os dígitos são lidos com certeza, é **Sim**. Se falta algum ou há dúvida em **qualquer** dígito (reflexo, display apagado, foco), mesmo com os outros nítidos, **Não** (e o motivo principal). Rolete na virada entre dois números não é dúvida: vale o que já passou (veja 4a).

**4a. Leitura que você vê** (obrigatória quando legível). Digite o que o display mostra, só os dígitos da **parte inteira**, **com os zeros à esquerda** como aparecem. Exemplos (números inventados):

| o display mostra | você digita |
|---|---|
| `0012345` | `0012345` |
| `04521.7` (ou último rolete vermelho com 7) | `04521` (a casa decimal fica de fora) |
| roletes `0 2 7 6 4 [entre 8 e 9]` | `027648` (o que já passou, o menor) |
| roletes `0 5 8 1 3 [entre 9 e 0]` | `058139` (entre 9 e 0, vale o 9) |
| `03 012345` (código + leitura) | `012345` (só a leitura de consumo) |
| dois números: `1234567` em cima, `9876543` embaixo, e o de consumo é o de cima | `1234567` (só o de consumo) |

Rolete a meio caminho entre dois números: digite o que **já passou** (o menor; entre 9 e 0 é o 9). Isso conta como legível se você tem certeza de qual é o par. É a regra usual de leitura de ciclômetro e não depende do que o leiturista anotou. A tela mostra essa regra embaixo do Legível.

Ao lado do campo aparece quantos dígitos você digitou (e quantos sem os zeros à esquerda). Se o tamanho foge do comum nas leituras deste trabalho, o app avisa antes de salvar: confira se não digitou o número de série ou outro código; se estiver certo, aperte `Enter` de novo e ele salva.

**4b. Motivo principal** (obrigatório quando não legível e há display; escolha **um**: com mais de um problema, o que mais impede a leitura):

- **Reflexo** (`Q`): brilho de luz ou do flash sobre o vidro cobrindo dígitos.
- **Foco** (`W`): foto tremida ou desfocada, dígitos borrados.
- **Obstrução/tampa** (`E`): vidro ou tampa suja, embaçada, riscada, opaca, ou objeto na frente (fio, lacre, dedo).
- **Display apagado** (`R`): display digital sem nada aceso ou desligado.
- **Outro** (`T`): nenhum dos outros: falta de iluminação, foto muito torta, resolução baixa demais para separar os dígitos.
- **Distância/enquadramento** (`Y`): medidor longe demais ou display cortado pela borda da foto: dá para saber o tipo, mas não ler os dígitos. (Se nem o tipo dá para saber, é Sem display.)

Em dúvida, escolha o que melhor descreve a foto e siga. Use `X` só se a foto não abrir ou for impossível decidir.

## 5. No fim

1. Feche a janela preta.
2. Compacte (zip) a pasta `rotulos_v2/<seu_nome>` (o caminho aparece na tela "Obrigado").
3. Envie o zip **só ao Davi**, por mensagem privada.

## Regras

- **Às cegas:** no piloto, outra pessoa rotula as mesmas fotos na mesma ordem, para medirmos a concordância. Rotule sozinho e não converse sobre as fotos nem sobre seus rótulos até todos terminarem.
- **Dados do cliente (LGPD):** as fotos são da Neoenergia e as leituras que você digita são leituras reais. Não compartilhe, não poste e não envie para ninguém fora da equipe. **Apague esta pasta inteira ao fim do trabalho.**
