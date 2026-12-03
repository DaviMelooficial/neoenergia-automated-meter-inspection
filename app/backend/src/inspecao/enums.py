"""Enumeracoes do dominio."""

from enum import StrEnum


class StatusLeitura(StrEnum):
    """Estados de uma leitura. A maquina de transicoes entra no marco M2."""

    RECEBIDA = "recebida"
    TRIAGEM_QUALIDADE = "triagem_qualidade"
    REJEITADA_QUALIDADE = "rejeitada_qualidade"
    VALIDACAO_LEITURA = "validacao_leitura"
    AUTO_APROVADA = "auto_aprovada"
    AUTO_REJEITADA = "auto_rejeitada"
    FILA_HUMANA = "fila_humana"
    APROVADA_HUMANO = "aprovada_humano"
    REPROVADA_HUMANO = "reprovada_humano"
    SEM_FOTO = "sem_foto"


class TipoInconsistencia(StrEnum):
    """Tipos de registro em quarentena. Usados a partir do marco M2."""

    NOTA_EXIGE_SEM_FOTO = "nota_exige_sem_foto"
    FOTO_SEM_EXIGENCIA = "foto_sem_exigencia"
    CODIGO_NAO_MAPEADO = "codigo_nao_mapeado"
    FOTO_ORFA = "foto_orfa"
    MEDIDOR_MULTIPLO = "medidor_multiplo"
    POSICAO_INVALIDA = "posicao_invalida"
    POSICAO_AUSENTE = "posicao_ausente"
    FOTO_REFERENCIADA_AUSENTE = "foto_referenciada_ausente"


class Severidade(StrEnum):
    BLOQUEANTE = "bloqueante"
    INFORMATIVO = "informativo"


class Ator(StrEnum):
    """Quem provocou uma transicao de estado. Modelos e usuarios usam prefixo:
    `modelo:qualidade@v1`, `usuario:<id>`."""

    INGESTAO = "ingestao"
    HEURISTICA = "heuristica"
    SISTEMA = "sistema"


class Papel(StrEnum):
    """Hierarquico: ADMIN > SUPERVISOR > AUDITOR. Comparar por ORDEM_PAPEL."""

    AUDITOR = "auditor"
    SUPERVISOR = "supervisor"
    ADMIN = "admin"


ORDEM_PAPEL: dict[Papel, int] = {Papel.AUDITOR: 1, Papel.SUPERVISOR: 2, Papel.ADMIN: 3}


class EventoAcesso(StrEnum):
    LOGIN = "login"
    LOGOUT = "logout"
    LOGIN_FALHO = "login_falho"
    LOGIN_BLOQUEADO = "login_bloqueado"
    REFRESH = "refresh"
    REFRESH_REUSO = "refresh_reuso"
    SENHA_ALTERADA = "senha_alterada"
    # Trilha administrativa (sem migracao: a mesma tabela append-only do acesso).
    LOTE_DESCARTADO = "lote_descartado"


class StatusJob(StrEnum):
    PENDENTE = "pendente"
    PROCESSANDO = "processando"
    CONCLUIDO = "concluido"
    ERRO = "erro"


class StatusLote(StrEnum):
    """Processamento da importacao de um lote (`lotes.status_processamento`)."""

    RECEBIDO = "recebido"
    PROCESSANDO = "processando"
    CONCLUIDO = "concluido"
    FALHOU = "falhou"


class TipoJob(StrEnum):
    TRIAGEM_QUALIDADE = "triagem_qualidade"
    VALIDACAO_LEITURA = "validacao_leitura"
    REPROCESSAR_LOTE = "reprocessar_lote"
    INGERIR_LOTE = "ingerir_lote"
    RECALCULAR_DECISAO = "recalcular_decisao"


class DecisaoHumana(StrEnum):
    APROVADA = "aprovada"
    REPROVADA = "reprovada"


class MotivoReprovacao(StrEnum):
    """Lista fechada: as 5 classes de qualidade mais `outro`. Vira rotulo de treino."""

    FORA_DE_FOCO = "fora_de_foco"
    GLARE = "glare"
    TAMPA_SUJA = "tampa_suja"
    ENQUADRAMENTO_INCORRETO = "enquadramento_incorreto"
    DISPLAY_APAGADO = "display_apagado"
    OUTRO = "outro"


class FilaSugerida(StrEnum):
    """Fila que a maquina SUGERE para uma leitura na fila humana (solucao v2). Nada e
    aprovado ou reprovado sem clique do analista: a fila so ordena o trabalho."""

    SUGERE_REPROVAR = "sugere_reprovar"  # p_reprovar >= limiar_rejeita
    ATENCAO = "atencao"  # limiar_atencao <= p_reprovar < limiar_rejeita
    CONFIRMAR_LEITURA = "confirmar_leitura"  # p_reprovar < limiar_atencao
    SEM_FOTO = "sem_foto"  # leitura sem foto (consistencia da ingestao)


class MotivoAnalista(StrEnum):
    """Vocabulario do esquema v2.2 (motivo unico), o que o analista ve e escolhe. Gravado
    como `MotivoReprovacao` (o enum antigo, que as CHECKs, os rotulos de producao e a
    auditoria ja usam): ver `MOTIVO_ANALISTA_PARA_REPROVACAO` e `schemas._MotivoIn`."""

    REFLEXO = "reflexo"
    FOCO = "foco"
    OBSTRUCAO = "obstrucao"
    DISTANCIA = "distancia"
    DISPLAY_APAGADO = "display_apagado"
    OUTRO = "outro"


# v2.2 -> enum gravado. Bijecao: os dados antigos continuam validos e cada motivo gravado
# volta para um unico motivo v2.2 (`MOTIVO_REPROVACAO_PARA_ANALISTA`).
MOTIVO_ANALISTA_PARA_REPROVACAO: dict[MotivoAnalista, MotivoReprovacao] = {
    MotivoAnalista.REFLEXO: MotivoReprovacao.GLARE,
    MotivoAnalista.FOCO: MotivoReprovacao.FORA_DE_FOCO,
    MotivoAnalista.OBSTRUCAO: MotivoReprovacao.TAMPA_SUJA,
    MotivoAnalista.DISTANCIA: MotivoReprovacao.ENQUADRAMENTO_INCORRETO,
    MotivoAnalista.DISPLAY_APAGADO: MotivoReprovacao.DISPLAY_APAGADO,
    MotivoAnalista.OUTRO: MotivoReprovacao.OUTRO,
}
MOTIVO_REPROVACAO_PARA_ANALISTA: dict[MotivoReprovacao, MotivoAnalista] = {
    v: k for k, v in MOTIVO_ANALISTA_PARA_REPROVACAO.items()
}


# ---------------------------------------------------------------------------
# Rotulagem (marco M6), esquema v2 de lab-02/rotulos/esquema.md
# ---------------------------------------------------------------------------


class RodadaRotulagem(StrEnum):
    """`lab02` e importada do app `rotulador/`; `a`, `b` e `desempate` sao feitas na
    tela de rotulagem; `producao` vem das decisoes de auditor (active learning, M8)."""

    LAB02 = "lab02"
    A = "a"
    B = "b"
    DESEMPATE = "desempate"
    PRODUCAO = "producao"
    # Inspecao humana das 200 fotos dos extremos do M5 (calibrou o limiar 0,85): so legivel.
    INSPECAO_M5 = "inspecao_m5"
    # Inspecao humana das 355 fotos que so a `politica@v2` (M7) rejeita: e o que decide
    # ativar o modelo, entao e calibracao dele. So legivel.
    INSPECAO_M7 = "inspecao_m7"


class CenaPrevista(StrEnum):
    """Cena prevista pelo detector da v3 (`inference.politica.CENAS_V2`). Em `sem_display`
    o motivo sugerido nao tem significado: nao ha display para reflexo, foco etc."""

    DIGITAL = "digital"
    ELETROMECANICO = "eletromecanico"
    SEM_DISPLAY = "sem_display"


class Cena(StrEnum):
    """Exclusiva: uma cena por foto."""

    DIGITAL = "digital"
    ELETROMECANICO = "eletromecanico"
    OCORRENCIA = "ocorrencia"
    NAO_MEDIDOR = "nao_medidor"


class Defeito(StrEnum):
    """Multirrotulo: zero, um ou varios por foto. Cada um vira uma coluna booleana."""

    REFLEXO = "reflexo"
    FORA_DE_FOCO = "fora_de_foco"
    TAMPA_SUJA = "tampa_suja"
    ENQUADRAMENTO = "enquadramento"
    DISPLAY_APAGADO = "display_apagado"


class AcaoAdmin(StrEnum):
    """Acoes da trilha de atividades (`eventos_admin`, leva B). Login, logout e troca de senha
    ficam em `log_acesso` (`EventoAcesso`) e entram juntos no registro de atividades."""

    USUARIO_CRIADO = "usuario_criado"
    USUARIO_ALTERADO = "usuario_alterado"  # nome, papel ou ativo; o que mudou vai no detalhe
    SENHA_REDEFINIDA = "senha_redefinida"
    LOTE_IMPORTADO = "lote_importado"
    LOTE_REPROCESSADO = "lote_reprocessado"  # ingestao de novo a partir dos arquivos
    LOTE_DESCARTADO = "lote_descartado"  # tambem em log_acesso (descartes anteriores a leva B)
    TRIAGEM_REPROCESSADA = "triagem_reprocessada"
    SUGESTOES_RECALCULADAS = "sugestoes_recalculadas"
    AUDITORIA_SORTEADA = "auditoria_sorteada"
    QUARENTENA_RESOLVIDA = "quarentena_resolvida"
    QUARENTENA_RESOLVIDA_EM_LOTE = "quarentena_resolvida_em_lote"
    DECISAO_REABERTA = "decisao_reaberta"
    DECISAO_DESFEITA = "decisao_desfeita"
    DIVERGENCIA_MANTIDA = "divergencia_mantida"
    PLANILHA_NOTAS_APLICADA = "planilha_notas_aplicada"
    EXPORTACAO = "exportacao"
    CONFIGURACAO_ALTERADA = "configuracao_alterada"
    RETENCAO_APLICADA = "retencao_aplicada"
