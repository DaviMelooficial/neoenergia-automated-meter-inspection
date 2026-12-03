"""Recuperacao de acesso sem admin ativo (`make seed-admin`)."""

import pytest
from sqlalchemy import select, update

from inspecao.auth import security
from inspecao.auth.cli import main
from inspecao.auth.service import HaAdminAtivo, recuperar_admin
from inspecao.enums import Papel
from inspecao.models import RefreshToken, Usuario


def test_com_admin_ativo_nao_faz_nada(db_session, contas):
    with pytest.raises(HaAdminAtivo):
        recuperar_admin(db_session, "novo@teste.com.br")
    assert db_session.scalar(select(Usuario).where(Usuario.email == "novo@teste.com.br")) is None


def test_reativa_a_conta_existente_com_senha_temporaria(db_session, contas):
    db_session.execute(update(Usuario).where(Usuario.papel == "admin").values(ativo=False))
    sup = db_session.get(Usuario, contas["supervisor"].id)
    db_session.add(RefreshToken(usuario_id=sup.id, token_sha256="a" * 64, expira_em=sup.criado_em))
    db_session.flush()

    usuario, senha = recuperar_admin(db_session, "  SUPERVISOR@teste.com.br ")
    assert usuario.id == sup.id
    assert (usuario.papel, usuario.ativo) == (Papel.ADMIN.value, True)
    assert usuario.senha_alterada_em is None  # troca obrigatoria no proximo login
    assert len(senha) >= 16 and security.verificar_senha(senha, usuario.senha_hash)
    db_session.expire_all()
    assert all(t.revogado for t in db_session.scalars(select(RefreshToken)))


def test_cria_admin_quando_nao_ha_conta(db_session, contas):
    db_session.execute(update(Usuario).where(Usuario.papel == "admin").values(ativo=False))
    usuario, _ = recuperar_admin(db_session, "recupera@teste.com.br", "Recuperado")
    assert (usuario.nome, usuario.papel, usuario.email) == (
        "Recuperado",
        "admin",
        "recupera@teste.com.br",
    )


def test_cli_recusa_com_admin_ativo(db_session, contas, monkeypatch, capsys):
    from inspecao.auth import cli

    class SessaoDoTeste:
        def __enter__(self):
            return db_session

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(cli, "SessionLocal", SessaoDoTeste)
    assert main(["seed-admin", "--email", "x@teste.com.br"]) == 1
    assert "ja existe admin ativo" in capsys.readouterr().err
