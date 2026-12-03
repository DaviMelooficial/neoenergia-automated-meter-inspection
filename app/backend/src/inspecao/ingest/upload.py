"""Lote enviado pela tela: um ZIP com a pasta do lote (1 CSV e as fotos JPG).

O ZIP e conferido inteiro ANTES de qualquer byte ir para `data/staging`:

- nome do lote pelo padrao `PSP_EXTRATLEITIMPL_DDMMAA_HHMM`;
- entradas na raiz do ZIP, ou todas numa pasta unica com o nome do lote (o "Enviar para >
  Pasta compactada" do Windows e o "Comprimir" do Finder compactam a pasta); nada de `..`,
  caminho absoluto, barra invertida, letra de unidade, symlink nem subpasta;
- so `.csv` e `.jpg`: exatamente 1 CSV, e cada JPG com o nome do padrao e do mesmo lote;
- teto de entradas e de tamanho descompactado (zip bomb): conferido pelo cabecalho e de
  novo pelos bytes que de fato saem na extracao, porque o cabecalho pode mentir;
- cada JPG comeca com FFD8 (assinatura JPEG) e o CSV tem o cabecalho do contrato.

A extracao vai para um diretorio temporario dentro de `data/staging` (mesmo sistema de
arquivos) e so entao e renomeada para `data/staging/<lote>`: atomica, ninguem ve a pasta pela
metade. O lixo que o macOS poe no ZIP (`__MACOSX/`, `.DS_Store`) e ignorado.
"""

import io
import os
import shutil
import stat
import uuid
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from inspecao.ingest.parser import PADRAO_FOTO, PADRAO_LOTE, CabecalhoInesperado, ler_csv

MAX_ENTRADAS = 10_000
MAX_DESCOMPACTADO = 500 * 1024 * 1024  # 500 MB
MAX_ZIP = 300 * 1024 * 1024  # 300 MB enviados (o nginx corta antes, em 200m por padrao)
BLOCO = 1 << 20
ASSINATURA_JPEG = b"\xff\xd8"
# Nome do CSV: so caracteres seguros (o lote real traz BaseExtracao_DDMMAAAA_Dia.csv).
_NOME_CSV_SEGURO = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-.")
_IGNORADOS = {".DS_Store", "Thumbs.db"}


class UploadInvalido(ValueError):
    """O ZIP nao passou numa das conferencias. A mensagem vai para a tela."""


class LoteJaExiste(Exception):
    """Ja ha pasta deste lote em `data/staging` (ou o lote no banco)."""


@dataclass(slots=True)
class LoteRecebido:
    lote: str
    pasta: Path
    csv_nome: str
    fotos: int
    leituras: int
    bytes: int


def validar_nome_lote(nome_arquivo: str | None) -> str:
    """Nome do lote a partir do nome do ZIP (`<lote>.zip`)."""
    base = PurePosixPath((nome_arquivo or "").replace("\\", "/")).name
    if not base.lower().endswith(".zip"):
        raise UploadInvalido("envie um arquivo .zip com a pasta do lote")
    lote = base[:-4]
    if not PADRAO_LOTE.match(lote):
        raise UploadInvalido(
            "o nome do arquivo deve ser o nome do lote, como PSP_EXTRATLEITIMPL_200526_0352.zip"
        )
    return lote


def _eh_symlink(info: zipfile.ZipInfo) -> bool:
    return stat.S_ISLNK(info.external_attr >> 16)


def _ignorar(partes: tuple[str, ...]) -> bool:
    return partes[0] == "__MACOSX" or partes[-1] in _IGNORADOS or partes[-1].startswith("._")


def _nome_na_raiz(info: zipfile.ZipInfo, lote: str) -> str | None:
    """Nome do arquivo (sem pasta) de uma entrada valida; None para entrada ignorada ou para a
    pasta do lote. Levanta UploadInvalido para qualquer caminho fora da regra."""
    bruto = info.filename
    if "\\" in bruto or bruto.startswith("/") or (len(bruto) > 1 and bruto[1] == ":"):
        raise UploadInvalido(f"caminho nao permitido no ZIP: {bruto}")
    partes = tuple(p for p in bruto.split("/") if p)
    if not partes or any(p in (".", "..") for p in partes):
        raise UploadInvalido(f"caminho nao permitido no ZIP: {bruto}")
    if _ignorar(partes):
        return None
    if _eh_symlink(info):
        raise UploadInvalido(f"atalho (symlink) nao permitido no ZIP: {bruto}")
    if info.flag_bits & 0x1:
        raise UploadInvalido("ZIP protegido por senha nao e aceito")
    if info.is_dir():
        if partes == (lote,):
            return None
        raise UploadInvalido(f"subpasta nao permitida no ZIP: {bruto}")
    if len(partes) == 2 and partes[0] == lote:
        return partes[1]
    if len(partes) == 1:
        return partes[0]
    raise UploadInvalido(
        f"arquivo fora da raiz do ZIP: {bruto}. Compacte so a pasta do lote, sem subpastas"
    )


def conferir(zf: zipfile.ZipFile, lote: str) -> tuple[dict[str, zipfile.ZipInfo], str]:
    """Confere a lista de entradas (sem extrair). Devolve {nome: entrada} e o nome do CSV."""
    entradas = zf.infolist()
    if len(entradas) > MAX_ENTRADAS:
        raise UploadInvalido(f"o ZIP tem mais de {MAX_ENTRADAS:,} arquivos".replace(",", "."))
    arquivos: dict[str, zipfile.ZipInfo] = {}
    total = 0
    csvs: list[str] = []
    prefixo = f"{lote}_"
    for info in entradas:
        nome = _nome_na_raiz(info, lote)
        if nome is None:
            continue
        if nome in arquivos:
            raise UploadInvalido(f"arquivo repetido no ZIP: {nome}")
        minusculo = nome.lower()
        if minusculo.endswith(".csv"):
            if not set(nome) <= _NOME_CSV_SEGURO:
                raise UploadInvalido(f"nome de CSV com caracteres nao permitidos: {nome}")
            csvs.append(nome)
        elif minusculo.endswith(".jpg"):
            if not PADRAO_FOTO.match(nome) or not nome.startswith(prefixo):
                raise UploadInvalido(f"foto com nome fora do padrao do lote {lote}: {nome}")
        else:
            raise UploadInvalido(f"so .csv e .jpg sao aceitos no ZIP: {nome}")
        total += info.file_size
        if total > MAX_DESCOMPACTADO:
            raise UploadInvalido("o conteudo descompactado passa de 500 MB")
        arquivos[nome] = info
    if len(csvs) != 1:
        raise UploadInvalido(f"o ZIP precisa ter exatamente 1 CSV; tem {len(csvs)}")
    return arquivos, csvs[0]


def _conferir_csv(dados: bytes) -> int:
    """Cabecalho do contrato e leitura completa do CSV. Devolve o numero de leituras."""
    texto = dados.decode("utf-8", errors="replace")
    try:
        return sum(1 for _ in ler_csv(io.StringIO(texto, newline="")))
    except CabecalhoInesperado as erro:
        raise UploadInvalido(
            "o CSV nao tem o cabecalho esperado: Numero do medidor; Posicao do medidor lida; "
            "Nota de Leitura Atual; Foto do medidor"
        ) from erro


def _extrair(zf: zipfile.ZipFile, info: zipfile.ZipInfo, destino: Path, restante: int) -> int:
    """Copia uma entrada em blocos, sem confiar no tamanho do cabecalho. Devolve os bytes."""
    escritos = 0
    try:
        with zf.open(info) as origem, destino.open("xb") as saida:
            while bloco := origem.read(BLOCO):
                escritos += len(bloco)
                if escritos > restante:
                    raise UploadInvalido("o conteudo descompactado passa de 500 MB")
                saida.write(bloco)
    except (zipfile.BadZipFile, NotImplementedError, zlib.error, EOFError) as erro:
        # CRC errado, compressao nao suportada, arquivo truncado
        raise UploadInvalido(
            f"o ZIP esta corrompido ou usa compressao nao suportada: {info.filename}"
        ) from erro
    return escritos


def receber_zip(caminho_zip: Path, lote: str, staging: Path) -> LoteRecebido:
    """Confere o ZIP e o extrai em `staging/<lote>` de forma atomica.

    UploadInvalido: o ZIP foi recusado (nada fica em disco). LoteJaExiste: a pasta ja existe.
    """
    destino_final = staging / lote
    if destino_final.exists():
        raise LoteJaExiste(lote)
    try:
        zf = zipfile.ZipFile(caminho_zip)
    except (zipfile.BadZipFile, OSError) as erro:
        raise UploadInvalido("o arquivo enviado nao e um ZIP valido") from erro

    staging.mkdir(parents=True, exist_ok=True)
    temporario = staging / f".upload-{uuid.uuid4().hex}"
    with zf:
        arquivos, csv_nome = conferir(zf, lote)
        pasta = temporario / lote
        pasta.mkdir(parents=True)
        try:
            restante = MAX_DESCOMPACTADO
            leituras = 0
            for nome, info in arquivos.items():
                alvo = pasta / nome
                restante -= _extrair(zf, info, alvo, restante)
                if nome == csv_nome:
                    leituras = _conferir_csv(alvo.read_bytes())
                else:
                    with alvo.open("rb") as fh:
                        if fh.read(2) != ASSINATURA_JPEG:
                            raise UploadInvalido(f"arquivo nao e uma imagem JPEG: {nome}")
            try:
                # rename de diretorio: atomico; falha se o destino ja existir com conteudo.
                os.rename(pasta, destino_final)
            except OSError as erro:
                if destino_final.exists():
                    raise LoteJaExiste(lote) from erro
                raise
        finally:
            shutil.rmtree(temporario, ignore_errors=True)
    return LoteRecebido(
        lote=lote,
        pasta=destino_final,
        csv_nome=csv_nome,
        fotos=len(arquivos) - 1,
        leituras=leituras,
        bytes=MAX_DESCOMPACTADO - restante,
    )
