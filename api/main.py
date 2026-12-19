"""API (secao 6): quatro rotas, sem estado no servidor.

Rodar: uvicorn api.main:app
Documentacao automatica em /docs.

A tabela e o cliente de LLM sao criados uma vez, ao subir. Tabela invalida ou chave
ausente impedem a API de subir, com a mensagem dizendo o que falhou.
"""

import logging
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, PlainSerializer, StringConstraints

from api.mensagem import mensagem_orcamento
from ia.cliente import (
    CAMINHO_ENV,
    ClienteLLM,
    ErroConfiguracao,
    ErroFornecedor,
    ErroIndisponivel,
    ErroLimite,
    ErroLLM,
    ErroRespostaMalformada,
    ErroTimeout,
    criar_cliente,
)
from ia.extracao import extrair
from nucleo.calculo import ErroCalculo, calcular
from nucleo.lacunas import Lacuna, classificar
from nucleo.modelos import Especificacao
from nucleo.tabela import CAMINHO_PADRAO, ErroTabela, Tabela, carregar_tabela

log = logging.getLogger("orcamento_ia")

LIMITE_TEXTO = 2000
LIMITE_TEXTO_ACUMULADO = 8000


# ---------------------------------------------------------------- entrada

TextoCliente = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=LIMITE_TEXTO)
]
TextoAcumulado = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=LIMITE_TEXTO_ACUMULADO)
]


class _Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Pedido(_Entrada):
    texto: TextoCliente


class Continuacao(_Entrada):
    texto_acumulado: TextoAcumulado
    resposta: TextoCliente


# ---------------------------------------------------------------- saida

# Decimal nas contas; numero no JSON (a conversao acontece so aqui, na saida).
Numero = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]


class Custos(BaseModel):
    papel: Numero
    impressao: Numero
    acabamento: Numero


class RespostaIncompleta(BaseModel):
    status: Literal["incompleto"] = "incompleto"
    faltando: list[Lacuna]
    pergunta: str
    texto_acumulado: str
    extraido: Especificacao
    mensagem: str


class RespostaOrcada(BaseModel):
    status: Literal["orcado"] = "orcado"
    extraido: Especificacao
    custos: Custos
    custo_total: Numero
    preco: Numero
    preco_unitario: Numero
    memoria: list[str]
    modelo_usado: str
    versao_tabela: str
    mensagem: str


# ---------------------------------------------------------------- erros

# Ordem importa: subclasses antes das classes-mae.
_CODIGOS: list[tuple[type[ErroLLM], int, str]] = [
    (ErroRespostaMalformada, 502, "resposta_malformada"),
    (ErroLimite, 503, "limite"),
    (ErroTimeout, 503, "timeout"),
    (ErroIndisponivel, 503, "indisponivel"),
    (ErroFornecedor, 502, "fornecedor"),
    (ErroConfiguracao, 500, "configuracao"),
]


def _codigo(erro: ErroLLM) -> tuple[int, str]:
    for classe, codigo, tipo in _CODIGOS:
        if isinstance(erro, classe):
            return codigo, tipo
    return 500, "llm"


# ---------------------------------------------------------------- fluxo


def processar(texto: str, tabela: Tabela, cliente: ClienteLLM) -> RespostaIncompleta | RespostaOrcada:
    extracao = extrair(texto, tabela, cliente)
    e = extracao.especificacao
    lacunas = classificar(e, extracao.descartes, tabela)
    if lacunas.status == "incompleto":
        return RespostaIncompleta(
            faltando=lacunas.faltando,
            pergunta=lacunas.pergunta,
            texto_acumulado=texto,
            extraido=e,
            mensagem=lacunas.pergunta,
        )
    orcamento = calcular(e, tabela)
    return RespostaOrcada(
        extraido=e,
        custos=Custos(**orcamento.custos.model_dump()),
        custo_total=orcamento.custo_total,
        preco=orcamento.preco,
        preco_unitario=orcamento.preco_unitario,
        memoria=orcamento.memoria_texto(),
        modelo_usado=cliente.modelo,
        versao_tabela=orcamento.versao_tabela,
        mensagem=mensagem_orcamento(e, orcamento, tabela),
    )


def juntar(texto_acumulado: str, resposta: str) -> str:
    """Uma mensagem por linha (secao 6)."""
    return f"{texto_acumulado}\n{resposta}"


# ---------------------------------------------------------------- aplicacao


def criar_app(
    tabela: Tabela | None = None,
    cliente: ClienteLLM | None = None,
    caminho_tabela: Path | str = CAMINHO_PADRAO,
    caminho_env: Path | str = CAMINHO_ENV,
) -> FastAPI:
    @asynccontextmanager
    async def ciclo(app: FastAPI):
        try:
            if app.state.tabela is None:
                app.state.tabela = carregar_tabela(caminho_tabela)
            if app.state.cliente is None:
                app.state.cliente = criar_cliente(app.state.tabela.llm, caminho_env=caminho_env)
        except (ErroTabela, ErroLLM) as erro:
            log.error("API nao subiu: %s", erro)
            raise
        yield

    app = FastAPI(
        title="Orcamento por linguagem natural",
        description="Extrai o pedido com LLM, pergunta o que falta e calcula em Python.",
        lifespan=ciclo,
    )
    app.state.tabela = tabela
    app.state.cliente = cliente

    @app.exception_handler(ErroLLM)
    async def _erro_llm(request: Request, erro: ErroLLM):
        codigo, tipo = _codigo(erro)
        return JSONResponse(
            status_code=codigo,
            content={"erro": str(erro), "fornecedor": erro.fornecedor, "tipo": tipo},
        )

    @app.exception_handler(ErroCalculo)
    async def _erro_calculo(request: Request, erro: ErroCalculo):
        return JSONResponse(status_code=500, content={"erro": str(erro), "tipo": "calculo"})

    @app.get("/saude")
    def saude(request: Request) -> dict:
        t, c = request.app.state.tabela, request.app.state.cliente
        return {
            "status": "ok",
            "versao_tabela": t.versao,
            "fornecedor": c.fornecedor,
            "modelo": c.modelo,
        }

    @app.get("/tabela")
    def tabela_disponivel(request: Request) -> dict:
        # So o que o cliente pode pedir: precos de custo e markup sao internos.
        t = request.app.state.tabela
        return {
            "versao": t.versao,
            "produtos": [{"chave": k, "nome": p.nome} for k, p in t.produtos.items()],
            "papeis": [
                {"chave": k, "nome": p.nome, "tipo": p.tipo, "gramatura": p.gramatura}
                for k, p in t.papeis.items()
            ],
            "acabamentos": [{"chave": k, "nome": a.nome} for k, a in t.acabamentos.items()],
        }

    @app.post("/orcamento", response_model=RespostaIncompleta | RespostaOrcada)
    def orcamento(pedido: Pedido, request: Request):
        s = request.app.state
        return processar(pedido.texto, s.tabela, s.cliente)

    @app.post("/orcamento/continuar", response_model=RespostaIncompleta | RespostaOrcada)
    def continuar(continuacao: Continuacao, request: Request):
        s = request.app.state
        texto = juntar(continuacao.texto_acumulado, continuacao.resposta)
        return processar(texto, s.tabela, s.cliente)

    return app


app = criar_app()
