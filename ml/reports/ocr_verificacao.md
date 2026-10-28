# Verificação da leitura declarada: o display confirma o que o leiturista digitou? (M9b)

Data: 2026-10-28. Código: `ml/src/mlinsp/verificacao.py` e `ml/scripts/m9b_verificacao.py`.
Mesmas 150 fotos e mesmo gabarito do spike M9 (`ocr_viabilidade.md`).

## Pergunta

O M9 respondeu "qual é a leitura?" (leitura cega) e deu 12% de acerto. O problema de negócio é
outro: o leiturista já declara o número (`posicao_lida`). A pergunta aqui é **"o display confirma
a leitura declarada?"**. Verificar é mais fácil que ler: tolera um dígito ambíguo (se o OCR hesita
entre 1 e 7 e o declarado tem 7, isso é compatível).

Saída por foto: `confirma`, `contradiz` ou `inconclusivo`, mais um score. O valor de negócio está
no `confirma`: é a fração das leituras que poderia ser validada sem olho humano. O `contradiz` só
serve se for raro nas leituras certas (falso alarme).

## Régua, declarada antes de medir

Viável se, nas 85 fotos em que o display bate com o declarado, o verificador **confirma pelo menos
50%**, com **falso "confirma" ≈ 0 nas divergências sintéticas não-compatíveis** (limite superior do
IC95% de no máximo 5%). Parcial se confirma entre 20% e 50% com o mesmo falso "confirma":
auto-valida uma fração pequena e não muda o processo. Inviável abaixo de 20% ou com falso
"confirma" acima disso.

Regras dos limiares, também fixadas antes de olhar o resultado:

- **Limiar de `confirma`**: o menor que dá **zero falso "confirma"** nas divergências sintéticas
  não-compatíveis (troca por dígito não-compatível, dígito a mais, dígito a menos, transposição)
  das fotos de seleção.
- **Limiar de `contradiz`**: o maior que deixa no máximo **5% das leituras certas** das fotos de
  seleção com score abaixo dele. Além do score, `contradiz` exige uma linha com cara de leitura
  (4 dígitos ou mais) e nenhuma linha compatível com o declarado pela regra de sete segmentos.
- **Seleção x medida**: validação cruzada em 2 dobras nas 85 (semente 2026). O limiar é escolhido
  em uma metade (42 ou 43 fotos, com as sintéticas delas) e medido na outra. Os números das 85 e
  das sintéticas são todos fora da dobra de seleção. Para as 7 discrepâncias e as 58 ilegíveis,
  que não entram na seleção, vale o limiar escolhido nas 85 inteiras.

RESULTADOS_PENDENTES
