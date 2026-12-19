"""Interface unica de cliente de LLM, erros comuns e fabrica.

Uso: python -m ia.cliente "frase" [--tabela caminho] [--env caminho]
Imprime fornecedor, modelo e resposta; em erro, imprime a causa e sai com codigo 2.
"""

import argparse
import sys
from pathlib import Path
from typing import Protocol

from nucleo.tabela import CAMINHO_PADRAO, ConfigLLM, ErroTabela, carregar_tabela

CAMINHO_ENV = Path(__file__).resolve().parent.parent / ".env"


# ---------------------------------------------------------------- erros


class ErroLLM(Exception):
    """Falha de um cliente de LLM. A mensagem sempre comeca pelo fornecedor."""

    def __init__(self, fornecedor: str, mensagem: str):
        self.fornecedor = fornecedor
        self.mensagem = mensagem  # sem o prefixo do fornecedor
        super().__init__(f"[{fornecedor}] {mensagem}")


class ErroConfiguracao(ErroLLM):
    """Chave ausente, arquivo .env ausente ou fornecedor nao implementado."""


class ErroLimite(ErroLLM):
    """Limite de uso (HTTP 429) que persistiu em todas as tentativas."""


class ErroTimeout(ErroLLM):
    """O fornecedor nao respondeu dentro do tempo limite."""


class ErroRespostaMalformada(ErroLLM):
    """Resposta sem texto, incompleta ou com JSON invalido quando havia esquema."""


class ErroFornecedor(ErroLLM):
    """Qualquer outro erro devolvido pelo fornecedor ou pela conexao."""


class ErroIndisponivel(ErroFornecedor):
    """Fornecedor fora: HTTP 503 em todas as tentativas, ou falha de conexao."""


# ---------------------------------------------------------------- interface


class ClienteLLM(Protocol):
    fornecedor: str
    modelo: str

    def gerar(self, prompt: str, esquema: dict | None = None) -> str:
        """Devolve o texto bruto do modelo. Com esquema, pede saida JSON."""
        ...


def criar_cliente(config: ConfigLLM, caminho_env: Path | str = CAMINHO_ENV) -> ClienteLLM:
    from ia.fornecedores import RESPOSTA_FIXA_FALSO, ClienteFalso, ClienteGemini

    if config.fornecedor == "gemini":
        return ClienteGemini(config.modelo, caminho_env=Path(caminho_env))
    if config.fornecedor == "falso":
        return ClienteFalso([RESPOSTA_FIXA_FALSO], modelo=config.modelo, repetir=True)
    raise ErroConfiguracao(
        config.fornecedor,
        f"fornecedor '{config.fornecedor}' ainda nao implementado "
        "(disponiveis: gemini, falso)",
    )


# ---------------------------------------------------------------- linha de comando


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m ia.cliente")
    parser.add_argument("frase")
    parser.add_argument("--tabela", default=str(CAMINHO_PADRAO))
    parser.add_argument("--env", default=str(CAMINHO_ENV))
    args = parser.parse_args(argv)

    try:
        tabela = carregar_tabela(args.tabela)
        cliente = criar_cliente(tabela.llm, caminho_env=args.env)
        print(f"fornecedor: {cliente.fornecedor}")
        print(f"modelo: {cliente.modelo}")
        resposta = cliente.gerar(args.frase)
    except (ErroTabela, ErroLLM) as erro:
        print(erro, file=sys.stderr)
        return 2
    print(f"resposta: {resposta}")
    return 0


if __name__ == "__main__":
    # Com -m, este arquivo roda como __main__ e ia.fornecedores importa outra copia de
    # ia.cliente, com outras classes de erro. Delegar ao modulo importado faz o except
    # de main reconhecer os erros lancados pelos fornecedores.
    from ia.cliente import main as _main_do_modulo

    sys.exit(_main_do_modulo(sys.argv[1:]))
