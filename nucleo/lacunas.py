"""Lacuna e ambiguidade viram pergunta (Decisao 3). Deterministico, sem LLM.

Le a especificacao ja validada (Bloco 3) e os codigos de descarte, e devolve o que
falta e a pergunta montada por template, com as opcoes vindas da tabela.
"""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict

from nucleo.modelos import Descarte, Especificacao, MotivoDescarte
from nucleo.tabela import Tabela


class TipoLacuna(StrEnum):
    AUSENTE = "ausente"
    AMBIGUO = "ambiguo"
    FORA_DO_CATALOGO = "fora_do_catalogo"


class Lacuna(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    campo: str
    tipo: TipoLacuna
    origem: str | None


class ResultadoLacunas(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    status: Literal["orcado", "incompleto"]
    faltando: list[Lacuna]
    # Uma linha por campo: avisos de fora do catalogo primeiro, depois as perguntas
    # (ausente e ambiguo), na ordem dos campos dentro de cada grupo. CABECALHO vai logo
    # acima das perguntas, so quando ha duas ou mais.
    pergunta: str | None


CABECALHO = "Para fazer o orçamento, preciso saber:"


def _lista(itens: list[str], conjuncao: str) -> str:
    """["a"] -> "a"; ["a", "b", "c"] -> "a, b ou c"."""
    if len(itens) == 1:
        return itens[0]
    return f"{', '.join(itens[:-1])} {conjuncao} {itens[-1]}"


def _citacao(origens: list[str]) -> str:
    return _lista([f"'{o}'" for o in origens], "nem")


def classificar(
    especificacao: Especificacao, descartes: list[Descarte], tabela: Tabela
) -> ResultadoLacunas:
    e = especificacao
    obrigatorios = set(tabela.obrigatorios)
    faltando: list[Lacuna] = []
    linhas_fora: list[str] = []
    linhas_outras: list[str] = []

    def lacuna(campo, tipo, origem, linha):
        faltando.append(Lacuna(campo=campo, tipo=tipo, origem=origem))
        if linha is not None:
            grupo = linhas_fora if tipo == TipoLacuna.FORA_DO_CATALOGO else linhas_outras
            grupo.append(linha)

    # ------------------------------------------------------------ produto
    produtos = [p.nome for p in tabela.produtos.values()]
    if e.produto.valor is None:
        if e.produto.origem is not None:
            # Produto fora do catalogo encerra a pergunta: so ele e informado.
            return ResultadoLacunas(
                status="incompleto",
                faltando=[
                    Lacuna(campo="produto", tipo=TipoLacuna.FORA_DO_CATALOGO, origem=e.produto.origem)
                ],
                pergunta=(
                    f"Não trabalhamos com '{e.produto.origem}'. "
                    f"Fazemos {_lista(produtos, 'e')}."
                ),
            )
        if "produto" in obrigatorios:
            lacuna("produto", TipoLacuna.AUSENTE, None, f"Qual produto? Fazemos {_lista(produtos, 'ou')}.")

    # ------------------------------------------------------------ tiragem
    # Tiragem sem valor e sempre ausente, mesmo com origem.
    if e.tiragem.valor is None and "tiragem" in obrigatorios:
        lacuna("tiragem", TipoLacuna.AUSENTE, e.tiragem.origem, "Quantas unidades?")

    # ------------------------------------------------------------ papel
    p = e.papel
    if p.valor is None:
        todos = [x.nome for x in tabela.papeis.values()]
        do_tipo = [x.nome for x in tabela.papeis.values() if x.tipo == p.tipo]
        if p.origem is None:
            if "papel" in obrigatorios:
                lacuna("papel", TipoLacuna.AUSENTE, None, f"Qual papel? Temos {_lista(todos, 'ou')}.")
        elif p.tipo is not None and do_tipo:
            if len(do_tipo) == 1:
                linha = f"Entendi '{p.origem}'. Temos {do_tipo[0]}, pode ser?"
            else:
                linha = f"Entendi '{p.origem}'. Qual: {_lista(do_tipo, 'ou')}?"
            lacuna("papel", TipoLacuna.AMBIGUO, p.origem, linha)
        else:
            lacuna(
                "papel",
                TipoLacuna.FORA_DO_CATALOGO,
                p.origem,
                f"Não trabalhamos com '{p.origem}'. Temos {_lista(todos, 'ou')}.",
            )

    # ------------------------------------------------------------ cores
    c = e.cores
    if c.valor is None:
        m = tabela.impressao.cores_max_por_lado
        acima = any(
            d.campo == "cores" and d.motivo == MotivoDescarte.ACIMA_DO_MAXIMO for d in descartes
        )
        if c.origem is None:
            if "cores" in obrigatorios:
                lacuna(
                    "cores",
                    TipoLacuna.AUSENTE,
                    None,
                    f"Quantas cores? Por exemplo: {m}x0 (colorido só na frente), "
                    f"{m}x{m} (frente e verso) ou 1x0 (preto e branco).",
                )
        elif acima:
            lacuna(
                "cores",
                TipoLacuna.FORA_DO_CATALOGO,
                c.origem,
                f"Imprimimos no máximo {m} cores por lado; '{c.origem}' passa disso. "
                f"Quantas cores, até {m} por lado?",
            )
        else:
            lacuna(
                "cores",
                TipoLacuna.AMBIGUO,
                c.origem,
                f"Entendi '{c.origem}'. Colorido só na frente ({m}x0) ou frente e verso ({m}x{m})?",
            )

    # ------------------------------------------------------------ acabamentos
    fora = [a.origem for a in e.acabamentos if a.valor is None and a.origem is not None]
    disponiveis = [a.nome for a in tabela.acabamentos.values()]
    for origem in fora:
        lacuna("acabamentos", TipoLacuna.FORA_DO_CATALOGO, origem, None)
    if fora:
        linhas_fora.append(
            f"Não trabalhamos com {_citacao(fora)}. "
            f"Acabamentos disponíveis: {_lista(disponiveis, 'e')}."
        )
    if "acabamentos" in obrigatorios and not any(a.valor for a in e.acabamentos) and not fora:
        lacuna(
            "acabamentos",
            TipoLacuna.AUSENTE,
            None,
            f"Qual acabamento? Temos {_lista(disponiveis, 'ou')}.",
        )

    if not faltando:
        return ResultadoLacunas(status="orcado", faltando=[], pergunta=None)
    cabecalho = [CABECALHO] if len(linhas_outras) >= 2 else []
    linhas = linhas_fora + cabecalho + linhas_outras
    return ResultadoLacunas(status="incompleto", faltando=faltando, pergunta="\n".join(linhas))
