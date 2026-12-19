"""Texto pronto para enviar ao cliente (campo `mensagem` da API).

Orcamento: valores no formato brasileiro (R$ 1.128,19). Mostra so o preco ao cliente:
custos, markup e memoria ficam no JSON, para a grafica.
Pergunta: o texto do Bloco 4, sem mudanca.
"""

from decimal import ROUND_HALF_UP, Decimal

from nucleo.calculo import Orcamento
from nucleo.modelos import Especificacao
from nucleo.tabela import Tabela


def reais(valor: Decimal, casas: int = 2) -> str:
    """Decimal(\"1128.19\") -> \"R$ 1.128,19\". Arredonda meio para cima nas casas pedidas."""
    arredondado = valor.quantize(Decimal(1).scaleb(-casas), rounding=ROUND_HALF_UP)
    americano = f"{arredondado:,.{casas}f}"  # 1,128.19
    return "R$ " + americano.translate(str.maketrans(",.", ".,"))


def inteiro(numero: int) -> str:
    """5000 -> \"5.000\"."""
    return f"{numero:,}".replace(",", ".")


def _lista(itens: list[str]) -> str:
    if len(itens) <= 1:
        return "".join(itens)
    return f"{', '.join(itens[:-1])} e {itens[-1]}"


def mensagem_orcamento(e: Especificacao, orcamento: Orcamento, tabela: Tabela) -> str:
    produto = tabela.produtos[e.produto.valor].nome
    papel = tabela.papeis[e.papel.valor].nome
    tiragem = e.tiragem.valor
    unidades = "unidade" if tiragem == 1 else "unidades"
    cores = f"{e.cores.valor.frente}x{e.cores.valor.verso}"

    nomes: list[str] = []
    for a in e.acabamentos:
        nome = tabela.acabamentos[a.valor].nome
        if nome not in nomes:  # repetido e cobrado uma vez (Bloco 5)
            nomes.append(nome)

    return "\n".join(
        [
            f"Orçamento: {produto}",
            f"{inteiro(tiragem)} {unidades}, papel {papel}, cores {cores}",
            f"Acabamentos: {_lista(nomes) or 'nenhum'}",
            f"Preço total: {reais(orcamento.preco)}",
            # Unitario com 2 casas e "cerca de" so na mensagem; no JSON segue com 4 casas.
            f"Preço por unidade: cerca de {reais(orcamento.exatos.preco_unitario)}",
        ]
    )
