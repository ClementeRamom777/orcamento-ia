"""Esquemas da especificacao extraida (secao 4.2) e dos descartes da validacao.

Dois formatos com os mesmos campos:
- bruto (o que o modelo devolve): origem e uma lista de trechos literais do texto;
- validado (o que os blocos seguintes leem): origem e um texto so, trechos unidos por " … ".
"""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict

SEPARADOR_TRECHOS = " … "


class _Base(BaseModel):
    # strict: tiragem "500" (texto) ou true (booleano) nao viram numero.
    model_config = ConfigDict(strict=True, extra="forbid")


class Cores(_Base):
    frente: int
    verso: int


# ---------------------------------------------------------------- formato bruto (modelo)


class CampoChaveBruto(_Base):
    valor: str | None
    origem: list[str]


class CampoTiragemBruto(_Base):
    valor: int | None
    origem: list[str]


class CampoPapelBruto(_Base):
    valor: str | None
    tipo: str | None
    origem: list[str]


class CampoCoresBruto(_Base):
    valor: Cores | None
    origem: list[str]


class ItemAcabamentoBruto(_Base):
    valor: str | None
    origem: list[str]


class EspecificacaoBruta(_Base):
    """Formato pedido ao modelo: origem e a lista de trechos que justificam o valor."""

    produto: CampoChaveBruto
    tiragem: CampoTiragemBruto
    papel: CampoPapelBruto
    cores: CampoCoresBruto
    acabamentos: list[ItemAcabamentoBruto]


# ---------------------------------------------------------------- formato validado


class CampoChave(_Base):
    """Produto: chave da tabela e trechos de origem unidos por SEPARADOR_TRECHOS."""

    valor: str | None
    origem: str | None


class CampoTiragem(_Base):
    valor: int | None
    origem: str | None


class CampoPapel(_Base):
    valor: str | None
    tipo: str | None
    origem: str | None


class CampoCores(_Base):
    valor: Cores | None
    origem: str | None


class ItemAcabamento(_Base):
    valor: str | None
    origem: str | None


class Especificacao(_Base):
    """Especificacao depois das validacoes."""

    produto: CampoChave
    tiragem: CampoTiragem
    papel: CampoPapel
    cores: CampoCores
    acabamentos: list[ItemAcabamento]


class MotivoDescarte(StrEnum):
    """Codigos fixos lidos pelo Bloco 4. Nao renomear sem ajustar lacunas."""

    # Origem: campo vira nao extraido (valor, tipo e origem nulos; acabamento sai da lista).
    ORIGEM_AUSENTE = "origem_ausente"
    ORIGEM_FORA_DO_TEXTO = "origem_fora_do_texto"
    # Tabela e limites.
    CHAVE_INEXISTENTE = "chave_inexistente"  # valor nulo, origem mantida
    TIPO_INEXISTENTE = "tipo_inexistente"  # tipo do papel nulo
    TIRAGEM_NAO_POSITIVA = "tiragem_nao_positiva"  # nao extraida
    CORES_NEGATIVAS = "cores_negativas"  # nao extraidas
    ACIMA_DO_MAXIMO = "acima_do_maximo"  # cores: valor nulo, origem mantida
    # Checagem de sentido.
    GRAMATURA_FORA_DA_ORIGEM = "gramatura_fora_da_origem"  # papel ambiguo
    TERMOS_FORA_DA_ORIGEM = "termos_fora_da_origem"  # valor nulo, origem mantida
    # Um trecho nao serve a dois campos: papel usou a mesma posicao do texto que a tiragem.
    # Valor nulo; o trecho compartilhado sai da origem; o tipo do papel e mantido.
    TRECHO_COMPARTILHADO = "trecho_compartilhado"


class Descarte(_Base):
    campo: str
    motivo: MotivoDescarte
    valor_modelo: Any
    origem: str | None  # trechos unidos por SEPARADOR_TRECHOS
    indice: int | None = None  # posicao na lista, so para acabamentos


class ResultadoExtracao(_Base):
    especificacao: Especificacao
    descartes: list[Descarte]
    resposta_bruta: str
    tentativas: int  # chamadas ao modelo: 1, ou 2 quando a primeira resposta veio malformada
