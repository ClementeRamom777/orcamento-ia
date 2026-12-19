"""Esquemas da especificacao extraida (secao 4.2) e dos descartes da validacao."""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict


class _Base(BaseModel):
    # strict: tiragem "500" (texto) ou true (booleano) nao viram numero.
    model_config = ConfigDict(strict=True, extra="forbid")


class CampoChave(_Base):
    """Produto: chave da tabela e trecho literal de origem."""

    valor: str | None
    origem: str | None


class CampoTiragem(_Base):
    valor: int | None
    origem: str | None


class CampoPapel(_Base):
    valor: str | None
    tipo: str | None
    origem: str | None


class Cores(_Base):
    frente: int
    verso: int


class CampoCores(_Base):
    valor: Cores | None
    origem: str | None


class ItemAcabamento(_Base):
    valor: str | None
    origem: str | None


class Especificacao(_Base):
    """Formato pedido ao modelo e formato depois das validacoes: os mesmos campos."""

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


class Descarte(_Base):
    campo: str
    motivo: MotivoDescarte
    valor_modelo: Any
    origem: str | None
    indice: int | None = None  # posicao na lista, so para acabamentos


class ResultadoExtracao(_Base):
    especificacao: Especificacao
    descartes: list[Descarte]
    resposta_bruta: str
