# Rotulador de medidores (esquema v2)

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
2. Para cada foto, siga a ordem da tela: **cena** → **quadro amarelo** → **legível?** → **leitura** (se Sim) ou **motivos** (se Não) → `Enter`.
3. Tudo é salvo a cada foto. Pode fechar e voltar outro dia: o app continua de onde parou, e cada conjunto tem o próprio progresso.
4. **Nunca abra e salve os CSVs de `rotulos_v2/` pelo Excel:** ele apaga os zeros à esquerda das leituras. E com o app aberto, nem abra: o Excel trava o arquivo e o app não consegue salvar.
5. **Use uma aba só.** Se abrir o rotulador em duas abas com o mesmo nome, a segunda a salvar uma foto recebe um aviso e o rótulo já gravado é mantido.

| tecla | o quê |
|---|---|
| `1` `2` `3` | cena: digital · eletromecânico · sem display (antes de marcar Legível; depois, clique no botão) |
| `A` / `D` | quadro amarelo: certo / errado |
| `S` | legível: sim (o campo de leitura abre e recebe o cursor) |
| números | a leitura (com Legível = Sim, os números sempre vão para a leitura, mesmo com o cursor fora do campo) |
| `N` | legível: não (os motivos aparecem) |
| `Q` `W` `E` `R` `T` `Y` | motivos (liga/desliga): reflexo · foco · obstrução/tampa · enquadramento · display apagado · outro |
| `Enter` | salvar e ir para a próxima (funciona também dentro do campo) |
| `Esc` | sair do campo de leitura (para usar `A` `D` `N` `X`) |
| `Backspace` (Mac: `delete`) | voltar e corrigir a anterior; com Legível = Sim, apaga dígito da leitura (use o botão Voltar) |
| `X` | pular a foto (fica registrado como pulada) |
| `Z` ou clique na foto | ampliar (clique de novo na foto ampliada para aproximar) |
| `O` | mostrar/ocultar o quadro amarelo |
| `?` | mostrar as definições |

Com o cursor no campo de leitura, só números, Backspace, `Enter` e `Esc` funcionam: nenhuma letra é atalho ali dentro (saia com `Esc` para usar `A`, `D`, `N` ou `X`). Fluxo típico de uma foto legível: `1` `A` `S`, digita a leitura, `Enter`. De uma ilegível: `1` `D` `N` `Q`, `Enter`. De uma sem display: `3` `Enter`.

## 3. Definições

**1. Cena** (escolha uma):

- **Digital:** medidor eletrônico, a leitura aparece num display LCD/LED com números de sete segmentos.
- **Eletromecânico:** roletes numerados que giram (ciclométrico) ou relógios de ponteiro; costuma ter um disco metálico.
- **Sem display:** a foto não mostra o visor do medidor: fachada, portão, caixa fechada, padrão de entrada, algo que não é medidor, foto preta ou totalmente borrada. **Legível fica Não automaticamente** e não há quadro nem motivo.

**2. Quadro amarelo** (só digital e eletromecânico). O app desenha sobre a foto o retângulo que um detector automático achou. Ele **não** diz nada sobre a leitura; você julga se ele está no lugar certo.

- **Certo:** todos os dígitos da leitura de consumo estão dentro do quadro. Pode sobrar borda, a unidade (kWh) ou um código curto ao lado.
- **Errado:** falta algum dígito da leitura dentro do quadro, ou o quadro está em outra coisa (número de série, tensão, etiqueta, a outra linha do display).
- **Sem quadro:** o detector não achou nada nesta foto. O app marca sozinho; não há o que escolher. (Se não estiver vendo o quadro, aperte `O`: ele pode estar oculto.)

**3. Leitura legível:** **Sim** só se você consegue confirmar **todos** os dígitos da leitura. Se falta algum ou há dúvida em algum, **Não**.

**4a. Leitura que você vê** (obrigatória quando legível). Digite o que o display mostra, só os dígitos da **parte inteira**, **com os zeros à esquerda** como aparecem. Exemplos (números inventados):

| o display mostra | você digita |
|---|---|
| `0012345` | `0012345` |
| `04521.7` (ou último rolete vermelho com 7) | `04521` (a casa decimal fica de fora) |
| roletes `0 2 7 6 4 [entre 8 e 9]` | `027648` (o que já passou, o menor) |
| roletes `0 5 8 1 3 [entre 9 e 0]` | `058139` (entre 9 e 0, vale o 9) |
| `03 012345` (código + leitura) | `012345` (só a leitura de consumo) |

Rolete a meio caminho entre dois números: digite o que **já passou** (o menor; entre 9 e 0 é o 9). Isso conta como legível se você tem certeza de qual é o par. É a regra usual de leitura de ciclômetro e não depende do que o leiturista anotou.

**4b. Motivo** (obrigatório quando não legível e há display; marque todos que atrapalham):

- **Reflexo:** brilho de luz ou do flash sobre o vidro cobrindo dígitos.
- **Foco:** foto tremida ou desfocada, dígitos borrados.
- **Obstrução/tampa:** vidro ou tampa suja, embaçada, riscada, opaca, ou objeto na frente (fio, lacre, dedo).
- **Enquadramento:** display cortado pela borda, medidor muito longe/pequeno ou foto muito torta.
- **Display apagado:** display digital sem nada aceso ou desligado.
- **Outro:** nenhum dos acima (ex.: resolução baixa demais para separar os dígitos).

Em dúvida, escolha o que melhor descreve a foto e siga. Use `X` só se a foto não abrir ou for impossível decidir.

## 4. No fim

1. Feche a janela preta.
2. Compacte (zip) a pasta `rotulos_v2/<seu_nome>` (o caminho aparece na tela "Obrigado").
3. Envie o zip **só ao Davi**, por mensagem privada.

## Regras

- **Às cegas:** no piloto, outra pessoa rotula as mesmas fotos na mesma ordem, para medirmos a concordância. Rotule sozinho e não converse sobre as fotos nem sobre seus rótulos até todos terminarem.
- **Dados do cliente (LGPD):** as fotos são da Neoenergia e as leituras que você digita são leituras reais. Não compartilhe, não poste e não envie para ninguém fora da equipe. **Apague esta pasta inteira ao fim do trabalho.**
