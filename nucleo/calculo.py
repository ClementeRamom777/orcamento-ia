"""Motor de calculo (secao 5) e memoria de calculo (Decisao 4).

Uso: python -m nucleo.calculo --produto CHAVE --tiragem N --papel CHAVE --cores FxV
                              [--acabamento CHAVE ...] [--tabela caminho]
Imprime a memoria e o resultado; em erro, imprime a causa e sai com codigo 2.

Toda conta e Decimal ou inteiro. O arredondamento acontece so no fim
(ROUND_HALF_UP: 2 casas em custos, total e preco; 4 casas no preco unitario).
"""

import argparse
import re
import sys
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext

from pydantic import BaseModel, ConfigDict

from nucleo.modelos import Especificacao
from nucleo.tabela import CAMINHO_PADRAO, ErroTabela, Tabela, carregar_tabela

CASAS_DINHEIRO = Decimal("0.01")
CASAS_UNITARIO = Decimal("0.0001")
# Precisao das contas antes do arredondamento final: so a divisao preco/tiragem pode nao terminar.
CONTEXTO = Context(prec=28)


class ErroCalculo(Exception):
    """Especificacao incompleta ou incoerente com a tabela."""


# ---------------------------------------------------------------- modelos


class _Base(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class LinhaMemoria(_Base):
    secao: str  # dados | contas | arredondamento | nota
    passo: str
    formula: str
    entradas: str  # a formula com os numeros no lugar dos nomes
    resultado: str
    nota: str | None = None

    def texto(self) -> str:
        if self.secao == "nota":
            return f"Nota: {self.resultado}"
        if self.secao == "dados":
            return f"{self.passo:<12} {self.resultado}  ({self.entradas})"
        if self.secao == "arredondamento":
            linha = f"{self.passo:<12} {self.entradas} -> {self.resultado}"
        else:
            linha = f"{self.passo:<12} = {self.formula} = {self.entradas} = {self.resultado}"
        return f"{linha}  ({self.nota})" if self.nota else linha


class Custos(_Base):
    papel: Decimal
    impressao: Decimal
    acabamento: Decimal


class Valores(_Base):
    custos: Custos
    custo_total: Decimal
    preco: Decimal
    preco_unitario: Decimal


class Orcamento(_Base):
    custos: Custos
    custo_total: Decimal
    preco: Decimal
    preco_unitario: Decimal
    exatos: Valores
    minimo_aplicado: bool
    memoria: list[LinhaMemoria]
    versao_tabela: str

    def memoria_texto(self) -> list[str]:
        return [linha.texto() for linha in self.memoria]


# ---------------------------------------------------------------- apoio


def _n(valor) -> str:
    """Numero com ponto, sem notacao cientifica."""
    return format(valor, "f") if isinstance(valor, Decimal) else str(valor)


def _origem(origem: str | None) -> str:
    return f"origem: '{origem}'" if origem else "sem origem"


def _arredondar(valor: Decimal, casas: Decimal) -> Decimal:
    return valor.quantize(casas, rounding=ROUND_HALF_UP)


def _verificar(e: Especificacao, tabela: Tabela) -> None:
    sem_valor = [
        campo
        for campo, valor in (
            ("produto", e.produto.valor),
            ("tiragem", e.tiragem.valor),
            ("papel", e.papel.valor),
            ("cores", e.cores.valor),
        )
        if valor is None
    ]
    sem_valor += [f"acabamentos[{i}]" for i, a in enumerate(e.acabamentos) if a.valor is None]
    if sem_valor:
        raise ErroCalculo(
            f"especificacao incompleta: {', '.join(sem_valor)} sem valor; "
            "classifique com nucleo.lacunas e pergunte ao cliente antes de calcular"
        )
    inexistentes = []
    if e.produto.valor not in tabela.produtos:
        inexistentes.append(f"produto '{e.produto.valor}'")
    if e.papel.valor not in tabela.papeis:
        inexistentes.append(f"papel '{e.papel.valor}'")
    inexistentes += [
        f"acabamento '{a.valor}'" for a in e.acabamentos if a.valor not in tabela.acabamentos
    ]
    if inexistentes:
        raise ErroCalculo(f"nao existe(m) na tabela {tabela.versao}: {', '.join(inexistentes)}")
    if e.tiragem.valor <= 0:
        raise ErroCalculo(f"tiragem precisa ser positiva, recebida {e.tiragem.valor}")
    maximo = tabela.impressao.cores_max_por_lado
    lados = (e.cores.valor.frente, e.cores.valor.verso)
    if min(lados) < 0 or max(lados) > maximo:
        raise ErroCalculo(
            f"cores {lados[0]}x{lados[1]} fora da faixa: cada lado entre 0 e {maximo}"
        )


# ---------------------------------------------------------------- calculo


def calcular(especificacao: Especificacao, tabela: Tabela) -> Orcamento:
    e = especificacao
    _verificar(e, tabela)
    with localcontext(CONTEXTO):
        return _calcular(e, tabela)


def _calcular(e: Especificacao, tabela: Tabela) -> Orcamento:
    memoria: list[LinhaMemoria] = []

    def dado(passo, resultado, detalhe):
        memoria.append(
            LinhaMemoria(secao="dados", passo=passo, formula="", entradas=detalhe, resultado=resultado)
        )

    def conta(passo, formula, entradas, resultado, nota=None):
        memoria.append(
            LinhaMemoria(
                secao="contas",
                passo=passo,
                formula=formula,
                entradas=entradas,
                resultado=_n(resultado),
                nota=nota,
            )
        )
        return resultado

    def nota(texto):
        memoria.append(
            LinhaMemoria(secao="nota", passo="", formula="", entradas="", resultado=texto)
        )

    produto = tabela.produtos[e.produto.valor]
    papel = tabela.papeis[e.papel.valor]
    imp = tabela.impressao
    com = tabela.comercial
    tiragem = e.tiragem.valor
    frente, verso = e.cores.valor.frente, e.cores.valor.verso

    # Acabamento repetido: cobrado uma vez.
    chaves_acabamento: list[str] = []
    for a in e.acabamentos:
        if a.valor not in chaves_acabamento:
            chaves_acabamento.append(a.valor)

    # ------------------------------------------------------------ dados
    dado(
        "produto",
        e.produto.valor,
        f"{produto.nome}, {produto.pecas_por_folha} "
        f"{'peca' if produto.pecas_por_folha == 1 else 'pecas'} por folha; {_origem(e.produto.origem)}",
    )
    dado("tiragem", str(tiragem), _origem(e.tiragem.origem))
    dado(
        "papel",
        e.papel.valor,
        f"{papel.nome}, R$ {_n(papel.preco_folha)} por folha; {_origem(e.papel.origem)}",
    )
    dado("cores", f"{frente}x{verso}", _origem(e.cores.origem))
    if not e.acabamentos:
        dado("acabamentos", "nenhum", "nenhum acabamento pedido")
    for a in e.acabamentos:
        item = tabela.acabamentos[a.valor]
        dado("acabamento", a.valor, f"{item.nome}, maquina {item.maquina}; {_origem(a.origem)}")
    for chave in chaves_acabamento:
        vezes = sum(1 for a in e.acabamentos if a.valor == chave)
        if vezes > 1:
            nota(f"acabamento '{chave}' veio {vezes} vezes na especificacao; cobrado uma vez.")

    # ------------------------------------------------------------ contas
    pecas = produto.pecas_por_folha
    folhas = conta(
        "folhas",
        "ceil(tiragem / pecas_por_folha)",
        f"ceil({tiragem} / {pecas})",
        -(-tiragem // pecas),
    )
    cores_total = conta("cores_total", "frente + verso", f"{frente} + {verso}", frente + verso)
    custo_papel = conta(
        "papel",
        "folhas × preco_folha",
        f"{folhas} × {_n(papel.preco_folha)}",
        folhas * papel.preco_folha,
    )
    acerto = conta(
        "acerto",
        "custo_acerto_por_cor × cores_total",
        f"{_n(imp.custo_acerto_por_cor)} × {cores_total}",
        imp.custo_acerto_por_cor * cores_total,
    )
    rodagem = conta(
        "rodagem",
        "folhas × custo_por_folha",
        f"{folhas} × {_n(imp.custo_por_folha)}",
        folhas * imp.custo_por_folha,
    )
    custo_impressao = conta(
        "impressao", "acerto + rodagem", f"{_n(acerto)} + {_n(rodagem)}", acerto + rodagem
    )

    parcelas = []
    for chave in chaves_acabamento:
        item = tabela.acabamentos[chave]
        parcelas.append(
            conta(
                f"acab.{chave}",
                "custo_fixo + preco_folha × folhas",
                f"{_n(item.custo_fixo)} + {_n(item.preco_folha)} × {folhas}",
                item.custo_fixo + item.preco_folha * folhas,
                nota=f"{item.nome}, maquina {item.maquina}",
            )
        )
    if parcelas:
        custo_acabamento = conta(
            "acabamento",
            "soma dos processos",
            " + ".join(_n(p) for p in parcelas),
            sum(parcelas, Decimal(0)),
        )
    else:
        custo_acabamento = conta("acabamento", "soma dos processos", "nenhum processo", Decimal(0))

    soma = conta(
        "soma",
        "papel + impressao + acabamento",
        f"{_n(custo_papel)} + {_n(custo_impressao)} + {_n(custo_acabamento)}",
        custo_papel + custo_impressao + custo_acabamento,
    )
    minimo_aplicado = soma < com.custo_minimo_pedido
    custo_total = conta(
        "custo_total",
        "max(soma, custo_minimo_pedido)",
        f"max({_n(soma)}, {_n(com.custo_minimo_pedido)})",
        max(soma, com.custo_minimo_pedido),
        nota="minimo do pedido aplicado" if minimo_aplicado else "minimo nao aplicado",
    )
    fator = conta(
        "fator",
        "1 + margem_pct / 100",
        f"1 + {_n(com.margem_pct)} / 100",
        1 + com.margem_pct / 100,
    )
    preco = conta("preco", "custo_total × fator", f"{_n(custo_total)} × {_n(fator)}", custo_total * fator)
    preco_unit = conta("preco_unit", "preco / tiragem", f"{_n(preco)} / {tiragem}", preco / tiragem)

    # ------------------------------------------------------------ arredondamento
    exatos = Valores(
        custos=Custos(papel=custo_papel, impressao=custo_impressao, acabamento=custo_acabamento),
        custo_total=custo_total,
        preco=preco,
        preco_unitario=preco_unit,
    )
    custos = Custos(
        papel=_arredondar(custo_papel, CASAS_DINHEIRO),
        impressao=_arredondar(custo_impressao, CASAS_DINHEIRO),
        acabamento=_arredondar(custo_acabamento, CASAS_DINHEIRO),
    )
    total_r = _arredondar(custo_total, CASAS_DINHEIRO)
    preco_r = _arredondar(preco, CASAS_DINHEIRO)
    unit_r = _arredondar(preco_unit, CASAS_UNITARIO)

    regra = "meio para cima"
    for passo, exato, arredondado, casas in (
        ("papel", custo_papel, custos.papel, 2),
        ("impressao", custo_impressao, custos.impressao, 2),
        ("acabamento", custo_acabamento, custos.acabamento, 2),
        ("custo_total", custo_total, total_r, 2),
        ("preco", preco, preco_r, 2),
        ("preco_unit", preco_unit, unit_r, 4),
    ):
        memoria.append(
            LinhaMemoria(
                secao="arredondamento",
                passo=passo,
                formula=f"{casas} casas, {regra}",
                entradas=_n(exato),
                resultado=_n(arredondado),
                nota=f"{casas} casas, {regra}",
            )
        )

    soma_r = custos.papel + custos.impressao + custos.acabamento
    if minimo_aplicado:
        nota(
            f"custo_total e o minimo do pedido ({_n(total_r)}); os custos somam {_n(soma_r)}."
        )
    elif soma_r != total_r:
        nota(
            f"os custos arredondados somam {_n(soma_r)}, e o custo_total arredondado e "
            f"{_n(total_r)}: o total e arredondado a partir do valor exato."
        )
    unit_vezes = unit_r * tiragem
    if unit_vezes != preco_r:
        nota(
            f"{_n(unit_r)} × {tiragem} = {_n(unit_vezes)}, diferente de {_n(preco_r)}: "
            "vale o preco total; o unitario arredondado e informativo."
        )
    nota(f"markup de {_n(com.margem_pct)}% sobre o custo (nao e margem sobre a venda).")

    return Orcamento(
        custos=custos,
        custo_total=total_r,
        preco=preco_r,
        preco_unitario=unit_r,
        exatos=exatos,
        minimo_aplicado=minimo_aplicado,
        memoria=memoria,
        versao_tabela=tabela.versao,
    )


# ---------------------------------------------------------------- linha de comando


def _especificacao_da_linha_de_comando(args) -> Especificacao:
    casamento = re.fullmatch(r"(\d+)x(\d+)", args.cores.strip().lower())
    if not casamento:
        raise ErroCalculo(f"--cores precisa ser no formato FxV (ex.: 4x0), recebido '{args.cores}'")
    frente, verso = (int(g) for g in casamento.groups())
    return Especificacao.model_validate(
        {
            "produto": {"valor": args.produto, "origem": None},
            "tiragem": {"valor": args.tiragem, "origem": None},
            "papel": {"valor": args.papel, "tipo": None, "origem": None},
            "cores": {"valor": {"frente": frente, "verso": verso}, "origem": None},
            "acabamentos": [{"valor": a, "origem": None} for a in args.acabamento],
        }
    )


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m nucleo.calculo")
    parser.add_argument("--produto", required=True)
    parser.add_argument("--tiragem", required=True, type=int)
    parser.add_argument("--papel", required=True)
    parser.add_argument("--cores", required=True, help="frente x verso, ex.: 4x4")
    parser.add_argument("--acabamento", action="append", default=[])
    parser.add_argument("--tabela", default=str(CAMINHO_PADRAO))
    args = parser.parse_args(argv)

    try:
        tabela = carregar_tabela(args.tabela)
        orcamento = calcular(_especificacao_da_linha_de_comando(args), tabela)
    except (ErroTabela, ErroCalculo) as erro:
        print(erro, file=sys.stderr)
        return 2

    secao_anterior = None
    titulos = {
        "dados": "DADOS",
        "contas": "CONTAS (valores exatos)",
        "arredondamento": "ARREDONDAMENTO (so agora)",
        "nota": "NOTAS",
    }
    for linha in orcamento.memoria:
        if linha.secao != secao_anterior:
            print(f"\n{titulos[linha.secao]}")
            secao_anterior = linha.secao
        print(f"  {linha.texto()}")

    c = orcamento.custos
    print("\nRESULTADO")
    print(f"  custos: papel {_n(c.papel)}, impressao {_n(c.impressao)}, acabamento {_n(c.acabamento)}")
    print(f"  custo_total: {_n(orcamento.custo_total)}")
    print(f"  preco: {_n(orcamento.preco)}")
    print(f"  preco_unitario: {_n(orcamento.preco_unitario)}")
    print(f"  tabela: {orcamento.versao_tabela}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
