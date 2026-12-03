"""Recuperacao de acesso pela linha de comando.

python -m inspecao.auth.cli seed-admin [--email admin@empresa.com.br] [--nome "Fulano"]

So age quando nao ha nenhum admin ativo (com um, a senha se redefine na tela Usuarios). Cria
o admin, ou reativa como admin a conta do e-mail, com uma senha temporaria mostrada uma vez e
troca obrigatoria no proximo login. Sem --email, usa ADMIN_EMAIL.
"""

import argparse
import logging
import sys

from inspecao.auth.service import HaAdminAtivo, recuperar_admin
from inspecao.config import get_settings
from inspecao.db import SessionLocal


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description="Recuperacao de acesso de admin")
    sub = ap.add_subparsers(dest="comando", required=True)
    seed = sub.add_parser("seed-admin", help="cria ou reativa um admin quando nao ha nenhum ativo")
    seed.add_argument("--email", default=None, help="padrao: ADMIN_EMAIL")
    seed.add_argument("--nome", default="Administrador")
    args = ap.parse_args(argv)

    email = args.email or get_settings().admin_email
    with SessionLocal() as sessao:
        try:
            usuario, senha = recuperar_admin(sessao, email, args.nome)
        except HaAdminAtivo as erro:
            print(f"nada feito: {erro}", file=sys.stderr)
            return 1
        sessao.commit()
    print(f"admin: {usuario.email}")
    print(f"senha temporaria (mostrada so agora; troca obrigatoria no primeiro login): {senha}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
