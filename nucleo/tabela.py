"""Carrega e valida a tabela de regras (regras/tabela.yaml).

Uso: python -m nucleo.tabela [caminho]
Imprime a tabela carregada ou, se invalida, o erro e sai com codigo 2.
"""

import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
)

CAMINHO_PADRAO = Path(__file__).resolve().parent.parent / "regras" / "tabela.yaml"

# Campos da especificacao extraida (secao 4.2). Fonte unica: outros modulos importam daqui.
CAMPOS_ESPECIFICACAO = ("produto", "tiragem", "papel", "cores", "acabamentos")

FORNECEDORES = ("gemini", "claude", "openai", "falso")


class ErroTabela(Exception):
    """Tabela ausente, ilegivel ou invalida."""


# ---------------------------------------------------------------- leitura YAML


class ErroYamlRecusado(yaml.YAMLError):
    """Construcao YAML valida pelo padrao, mas proibida na tabela."""

    def __init__(self, mensagem):
        self.mensagem = mensagem
        super().__init__(mensagem)


class ErroChaveDuplicada(ErroYamlRecusado):
    """Mesma chave declarada duas vezes no mesmo mapa do YAML."""

    def __init__(self, caminho_chave, linha, linha_anterior):
        self.caminho_chave = caminho_chave
        self.linha = linha
        self.linha_anterior = linha_anterior
        super().__init__(
            f"chave duplicada '{caminho_chave}' na linha {linha} "
            f"(ja declarada na linha {linha_anterior})"
        )


_TAG_MERGE = "tag:yaml.org,2002:merge"


class _CarregadorDecimal(yaml.SafeLoader):
    """SafeLoader que constroi numeros com ponto como Decimal a partir do texto
    e recusa ancora, alias, merge key e chave duplicada."""

    def compose_node(self, parent, index):
        evento = self.peek_event()
        linha = evento.start_mark.line + 1
        if isinstance(evento, yaml.AliasEvent):
            raise ErroYamlRecusado(
                f"alias '*{evento.anchor}' na linha {linha} nao e permitido na tabela; "
                "escreva o valor por extenso"
            )
        if getattr(evento, "anchor", None) is not None:
            raise ErroYamlRecusado(
                f"ancora '&{evento.anchor}' na linha {linha} nao e permitida na tabela; "
                "escreva o valor por extenso"
            )
        return super().compose_node(parent, index)

    def construct_document(self, node):
        self._verificar_chaves(node, ())
        return super().construct_document(node)

    def _verificar_chaves(self, no, caminho):
        if isinstance(no, yaml.SequenceNode):
            for indice, item in enumerate(no.value):
                self._verificar_chaves(item, caminho + (str(indice),))
            return
        if not isinstance(no, yaml.MappingNode):
            return
        vistas = {}
        for no_chave, no_valor in no.value:
            linha = no_chave.start_mark.line + 1
            if no_chave.tag == _TAG_MERGE:
                raise ErroYamlRecusado(
                    f"merge key '<<' em '{'.'.join(caminho + ('<<',))}' na linha {linha} "
                    "nao e permitida na tabela; escreva as chaves por extenso"
                )
            chave = self.construct_object(no_chave, deep=True)
            try:
                hash(chave)
            except TypeError:
                continue  # o construtor padrao recusa chave nao hashavel com erro proprio
            caminho_chave = caminho + (str(chave),)
            # O PyYAML aceita chave repetida e fica com a ultima em silencio; aqui ela e recusada.
            if chave in vistas:
                raise ErroChaveDuplicada(".".join(caminho_chave), linha, vistas[chave])
            vistas[chave] = linha
            self._verificar_chaves(no_valor, caminho_chave)


def _float_como_decimal(carregador, no):
    texto = carregador.construct_scalar(no).replace("_", "")
    try:
        valor = Decimal(texto)
    except InvalidOperation:
        valor = None
    if valor is None or not valor.is_finite():
        raise yaml.constructor.ConstructorError(
            None, None, f"numero invalido: {texto!r}", no.start_mark
        )
    return valor


_CarregadorDecimal.add_constructor("tag:yaml.org,2002:float", _float_como_decimal)


# ---------------------------------------------------------------- esquema


def _para_decimal(valor):
    # bool e subclasse de int: recusar antes de aceitar inteiro.
    if isinstance(valor, bool):
        raise ValueError("esperado numero, recebido booleano")
    if isinstance(valor, int):
        return Decimal(valor)
    if isinstance(valor, Decimal):
        return valor
    raise ValueError(f"esperado numero, recebido {type(valor).__name__}")


Dinheiro = Annotated[Decimal, BeforeValidator(_para_decimal), Field(ge=0)]
Texto = Annotated[str, Field(min_length=1)]


def _termo_com_conteudo(valor: str) -> str:
    if not valor.strip():
        raise ValueError("termo so com espacos")
    return valor


# Palavras que precisam aparecer na origem para o item ser escolhido (secao 4.4).
Termos = (
    Annotated[
        list[Annotated[Texto, AfterValidator(_termo_com_conteudo)]],
        Field(min_length=1),
    ]
    | None
)


class _Base(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class Produto(_Base):
    nome: Texto
    pecas_por_folha: Annotated[int, Field(ge=1)]
    termos: Termos = None


class Papel(_Base):
    nome: Texto
    tipo: Texto
    # strict=True no _Base faz o campo int recusar bool, texto e numero com ponto.
    gramatura: Annotated[int, Field(ge=1)]
    preco_folha: Dinheiro
    termos: Termos = None


class Impressao(_Base):
    cores_max_por_lado: Annotated[int, Field(ge=1)]
    custo_acerto_por_cor: Dinheiro
    custo_por_folha: Dinheiro


class Acabamento(_Base):
    nome: Texto
    maquina: Texto
    preco_folha: Dinheiro
    custo_fixo: Dinheiro
    termos: Termos = None


class Comercial(_Base):
    margem_pct: Dinheiro
    custo_minimo_pedido: Dinheiro


class ConfigLLM(_Base):
    fornecedor: Literal[FORNECEDORES]
    modelo: Texto


class Tabela(_Base):
    versao: Texto
    produtos: Annotated[dict[Texto, Produto], Field(min_length=1)]
    papeis: Annotated[dict[Texto, Papel], Field(min_length=1)]
    impressao: Impressao
    acabamentos: Annotated[dict[Texto, Acabamento], Field(min_length=1)]
    comercial: Comercial
    obrigatorios: Annotated[list[str], Field(min_length=1)]
    llm: ConfigLLM

    @field_validator("obrigatorios")
    @classmethod
    def _obrigatorios_validos(cls, valor):
        desconhecidos = [c for c in valor if c not in CAMPOS_ESPECIFICACAO]
        if desconhecidos:
            raise ValueError(
                f"campo(s) {desconhecidos} nao existem no esquema; "
                f"validos: {list(CAMPOS_ESPECIFICACAO)}"
            )
        repetidos = sorted({c for c in valor if valor.count(c) > 1})
        if repetidos:
            raise ValueError(f"campo(s) repetido(s): {repetidos}")
        return valor


# ---------------------------------------------------------------- carga

_MENSAGENS = {
    "missing": "chave obrigatoria ausente",
    "extra_forbidden": "chave desconhecida",
}


def _formatar_erros(erro: ValidationError, caminho: Path) -> str:
    linhas = [f"Tabela invalida em {caminho}:"]
    for item in erro.errors():
        chave = ".".join(str(p) for p in item["loc"]) or "(raiz)"
        mensagem = _MENSAGENS.get(item["type"], item["msg"])
        linhas.append(f"  - chave '{chave}': {mensagem}")
    return "\n".join(linhas)


def carregar_tabela(caminho: Path | str = CAMINHO_PADRAO) -> Tabela:
    caminho = Path(caminho)
    try:
        texto = caminho.read_text(encoding="utf-8")
    except OSError as erro:
        raise ErroTabela(f"Nao consegui ler {caminho}: {erro}") from erro

    try:
        dados = yaml.load(texto, Loader=_CarregadorDecimal)
    except ErroYamlRecusado as erro:
        raise ErroTabela(f"Tabela invalida em {caminho}: {erro.mensagem}") from erro
    except yaml.YAMLError as erro:
        raise ErroTabela(f"YAML malformado em {caminho}: {erro}") from erro

    if not isinstance(dados, dict):
        raise ErroTabela(
            f"Tabela invalida em {caminho}: a raiz precisa ser um mapa de chaves"
        )

    try:
        return Tabela.model_validate(dados)
    except ValidationError as erro:
        raise ErroTabela(_formatar_erros(erro, caminho)) from erro


def _pecas_por_folha(quantidade: int) -> str:
    return f"{quantidade} {'peca' if quantidade == 1 else 'pecas'}/folha"


def _imprimir(tabela: Tabela) -> None:
    print(f"Tabela versao {tabela.versao}")
    print("\nProdutos:")
    for chave, p in tabela.produtos.items():
        print(f"  {chave}: {p.nome} ({_pecas_por_folha(p.pecas_por_folha)})")
    print("\nPapeis:")
    for chave, p in tabela.papeis.items():
        print(
            f"  {chave}: {p.nome} [tipo {p.tipo}, gramatura {p.gramatura} g/m2] "
            f"R$ {p.preco_folha}/folha"
        )
    i = tabela.impressao
    print("\nImpressao:")
    print(f"  cores max por lado: {i.cores_max_por_lado}")
    print(f"  acerto por cor: R$ {i.custo_acerto_por_cor}")
    print(f"  custo por folha: R$ {i.custo_por_folha}")
    print("\nAcabamentos:")
    for chave, a in tabela.acabamentos.items():
        termos = f"; termos: {', '.join(a.termos)}" if a.termos else ""
        print(
            f"  {chave}: {a.nome} [maquina {a.maquina}{termos}] "
            f"R$ {a.preco_folha}/folha + R$ {a.custo_fixo} fixo"
        )
    c = tabela.comercial
    print("\nComercial:")
    print(f"  markup: {c.margem_pct}%")
    print(f"  custo minimo do pedido: R$ {c.custo_minimo_pedido}")
    print(f"\nObrigatorios: {', '.join(tabela.obrigatorios)}")
    print(f"LLM: fornecedor={tabela.llm.fornecedor} modelo={tabela.llm.modelo}")


def main(argv: list[str]) -> int:
    caminho = Path(argv[0]) if argv else CAMINHO_PADRAO
    try:
        tabela = carregar_tabela(caminho)
    except ErroTabela as erro:
        print(erro, file=sys.stderr)
        return 2
    _imprimir(tabela)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
