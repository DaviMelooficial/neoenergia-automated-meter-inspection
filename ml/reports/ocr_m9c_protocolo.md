# Protocolo do M9c: varredura de OCR antes do veredito (pré-registro)

Data: 2026-10-28. Escrito e commitado **antes** de qualquer medida no conjunto de teste. O relatório
(`ocr_m9c.md`) cita o hash do commit deste arquivo. Qualquer mudança depois da primeira medida vira
desvio declarado no relatório.

## Pergunta

O M9 (`ocr_viabilidade.md`) e o M9b (`ocr_verificacao.md`) chamaram o OCR de "inviável na resolução
atual" com 12% de acerto exato. Só foram testados uma receita fixa de Tesseract (`eng`, 0% mesmo com
recorte manual) e o EasyOCR sem pré-processamento. A pergunta do M9c: **com um espaço razoável de
localização, pré-processamento e motores, quanto se lê do display a 360×480?**

## Conjuntos

**Teste (uma vez, no fim).** As 92 fotos do gabarito do M9 com `leitura_conferida` (85 conferem e
7 divergem do CSV). Rótulo: `leitura_conferida`. Usadas uma única vez, só para as finalistas
declaradas em `ocr_m9c_finalistas.json` (commitado antes do teste). O script recusa rodar o teste
sem esse arquivo e recusa rodar de novo sem `--forcar` (que fica registrado).

**Desenvolvimento (seleção).** Fotos **fora das 150** do gabarito do M9, com rótulo fraco
`posicao_lida` (o declarado pelo leiturista). Comparar com o declarado é circular para avaliar, mas
serve para escolher configuração. Filtros do pool:

1. foto citada uma única vez nos CSVs, com um único medidor na linha;
2. `posicao_lida` só com dígitos e diferente de `0` (o M9 achou `0` registrado com display legível:
   rótulo sabidamente ruim);
3. cena `digital` ou `eletromecanico` e legível: pela maioria dos rotuladores do Lab 2 onde houver
   rótulo humano; nas demais, pelo modelo `qualidade@v1` (cena = argmax; legível = p_legível ≥ 0,8
   com a temperatura do contrato).

Sorteio (semente 2027): 240 digitais e 80 eletromecânicas, com a cota de cada lote proporcional ao
pool do lote dentro da cena (maiores restos, `ocr.cotas_maiores_restos`). A ordem é embaralhada com
a mesma semente e as primeiras 50% de cada cena formam o subconjunto **busca** (varredura ampla);
o conjunto inteiro (**dev**, 320) ranqueia as configurações que sobreviverem. A lista de fotos fica
fora do git (tem leitura); o relatório versiona as contagens e o sha256 da lista ordenada.

## Métricas

Por foto, `ocr.comparar` (parte inteira, sem zeros à esquerda): acerto exato, acerto dos últimos 4
dígitos, distância de edição. Agregados: acerto exato, últimos 4, taxa de "sem leitura" (todas com IC
de Wilson 95%, `ocr.wilson`), CER = soma das distâncias / soma dos comprimentos do rótulo (IC por
bootstrap de fotos, 2.000 reamostras: os caracteres da mesma foto não são independentes, então
Wilson sobre caracteres seria estreito demais), latência p50 e p95 por foto (1 thread de CPU;
VLM no Metal via Ollama). Tudo separado em digital e eletromecânico e no total.

Seleção no dev: maior acerto exato contra `posicao_lida`; desempate por últimos 4, depois CER,
depois latência.

## Régua (a do M9, aplicada ao acerto exato no teste)

| Acerto exato no teste | Leitura |
| --- | --- |
| ≥ 40% | vale investir em OCR |
| 20% a 40% | zona cinzenta |
| < 20% | inviável **com o que foi testado** |

O veredito usa a melhor finalista com **localização automática** (produção não tem recorte manual).
O recorte manual é reportado como teto de localização. O veredito lista o que foi e o que não foi
testado.

## Espaço varrido (no dev)

1. **Localização:** caixa do detector PP-OCRv4 (RapidOCR/ONNX), caixa do detector CRAFT (EasyOCR) e
   heurística de contorno/retângulo. Regra da caixa: a do texto escolhido por `ocr.escolher_leitura`
   (4 a 7 dígitos, o mais alto); sem texto válido, a caixa mais alta com proporção de 1,5 a 12. No
   teste, também o recorte manual do gabarito (teto).
2. **Pré-processamento** (`mlinsp.ocr_pre`): canal (cinza ou canal de maior contraste), escala
   0,5× a 4× (INTER_AREA/CUBIC/LANCZOS), CLAHE, denoise (bilateral, NL-means), unsharp mask,
   binarização (nenhuma, Otsu, adaptativa gaussiana e média, Sauvola, Niblack), inversão
   automática para texto escuro em fundo claro, morfologia (closing vertical, horizontal, ambos,
   dilatação), deskew por perfil de projeção e correção do itálico (cisalhamento). Busca aleatória
   (semente fixa) no subconjunto busca, seguida de um passo guloso (um parâmetro por vez) a partir
   das 5 melhores.
3. **Motores:** Tesseract 5 (psm 6/7/8/13, whitelist de dígitos; modelos `eng`, `ssd`, `ssd_int`,
   `7seg` do tessdata_ssd e `letsgodigital` legado); EasyOCR (foto inteira e recorte, com e sem
   pré-processamento); PP-OCRv4 det+rec via RapidOCR (foto inteira, recorte só-rec e det+rec no
   recorte); `ssocr` 2.25.1; VLMs locais no Ollama `qwen2.5vl:3b` e `qwen3-vl:4b` com prompt fixo
   (foto inteira e recorte automático).
4. **Votação:** maioria entre as leituras normalizadas de 3 pipelines; empate vai para o melhor
   pipeline individual no dev. Combinação escolhida no dev.

## Finalistas (3 a 5, escolhidas só no dev)

- F1: melhor pipeline Tesseract;
- F2: melhor pipeline de OCR neural (EasyOCR ou PP-OCRv4);
- F3: melhor VLM;
- F4: melhor votação;
- F5: melhor `ssocr`, se passar de 5% de acerto exato no dev; senão, o melhor pipeline restante.

Cada finalista roda no teste com a sua localização automática e, se trabalhar sobre recorte, também
com o recorte manual (teto). Nenhum parâmetro é mexido depois do teste.

## Dados reais fora do git

Nenhuma leitura de medidor (declarada ou conferida) vai para arquivo versionado, teste ou mensagem
de commit. Lista do dev, resultados por foto e caches ficam em `Base cliente/_m9c_ocr/`. Os testes
usam valores inventados. Antes de entregar, varredura programática de `git log -p` contra todas as
`posicao_lida` e `leitura_conferida`.
