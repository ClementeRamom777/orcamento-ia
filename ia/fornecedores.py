"""Implementacoes da interface ClienteLLM: Gemini e cliente falso."""

import json
import time
from pathlib import Path
from typing import Callable

from dotenv import dotenv_values

from ia.cliente import (
    CAMINHO_ENV,
    ErroConfiguracao,
    ErroFornecedor,
    ErroIndisponivel,
    ErroLimite,
    ErroRespostaMalformada,
    ErroTimeout,
)

TENTATIVAS_MAX = 3
ESPERAS_S = (2.0, 4.0)  # espera antes da 2a e da 3a tentativa
TIMEOUT_S = 30.0
STATUS_REPETIVEIS = (429, 503)

VARIAVEL_CHAVE_GEMINI = "GEMINI_API_KEY"

RESPOSTA_FIXA_FALSO = "resposta fixa do cliente falso"


# ---------------------------------------------------------------- chave


def ler_chave_do_env(caminho_env: Path, variavel: str, fornecedor: str) -> str:
    # Le so do arquivo: uma variavel de mesmo nome no ambiente do Windows e ignorada.
    caminho_env = Path(caminho_env)
    if not caminho_env.is_file():
        raise ErroConfiguracao(
            fornecedor,
            f"arquivo .env nao encontrado em {caminho_env}; "
            f"crie-o a partir de .env.exemplo com a variavel {variavel}",
        )
    valor = dotenv_values(caminho_env).get(variavel)
    if valor is None or not valor.strip():
        raise ErroConfiguracao(
            fornecedor, f"variavel {variavel} ausente ou vazia em {caminho_env}"
        )
    return valor.strip()


# ---------------------------------------------------------------- gemini


def _criar_sdk_gemini(chave: str):
    from google import genai
    from google.genai import types

    # attempts=1 desliga a repeticao automatica do SDK; a repeticao e feita em ClienteGemini.
    return genai.Client(
        api_key=chave,
        http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)),
    )


class ClienteGemini:
    fornecedor = "gemini"

    def __init__(
        self,
        modelo: str,
        caminho_env: Path = CAMINHO_ENV,
        fabrica_sdk: Callable[[str], object] | None = None,
        dormir: Callable[[float], None] = time.sleep,
    ):
        self.modelo = modelo
        chave = ler_chave_do_env(caminho_env, VARIAVEL_CHAVE_GEMINI, self.fornecedor)
        self._sdk = (fabrica_sdk or _criar_sdk_gemini)(chave)
        self._dormir = dormir

    def gerar(self, prompt: str, esquema: dict | None = None) -> str:
        from google.genai import _interactions as erros_sdk

        parametros = {
            "model": self.modelo,
            "input": prompt,
            "timeout": TIMEOUT_S,
            "automatic_continuation": False,
        }
        if esquema is not None:
            parametros["response_format"] = {
                "type": "text",
                "mime_type": "application/json",
                "schema": esquema,
            }

        for tentativa in range(1, TENTATIVAS_MAX + 1):
            try:
                resposta = self._sdk.interactions.create(**parametros)
                break
            except (erros_sdk.APITimeoutError, TimeoutError) as erro:
                raise ErroTimeout(
                    self.fornecedor,
                    f"modelo {self.modelo} nao respondeu em {TIMEOUT_S:g} s",
                ) from erro
            except erros_sdk.APIStatusError as erro:
                codigo = erro.status_code
                if codigo in STATUS_REPETIVEIS and tentativa < TENTATIVAS_MAX:
                    self._dormir(ESPERAS_S[tentativa - 1])
                    continue
                if codigo == 429:
                    raise ErroLimite(
                        self.fornecedor,
                        f"limite de uso atingido (HTTP 429) em {TENTATIVAS_MAX} tentativas "
                        f"seguidas com o modelo {self.modelo}; tente mais tarde",
                    ) from erro
                if codigo == 503:
                    raise ErroIndisponivel(
                        self.fornecedor,
                        f"servico indisponivel (HTTP 503) em {TENTATIVAS_MAX} tentativas "
                        f"seguidas com o modelo {self.modelo}; tente mais tarde",
                    ) from erro
                raise ErroFornecedor(
                    self.fornecedor, f"HTTP {codigo} com o modelo {self.modelo}: {erro.message}"
                ) from erro
            except erros_sdk.APIConnectionError as erro:
                raise ErroIndisponivel(
                    self.fornecedor, f"falha de conexao: {erro.message}"
                ) from erro
            except erros_sdk.APIResponseValidationError as erro:
                raise ErroRespostaMalformada(
                    self.fornecedor, f"resposta fora do formato do SDK: {erro.message}"
                ) from erro

        return self._extrair_texto(resposta, esquema)

    def _extrair_texto(self, resposta, esquema: dict | None) -> str:
        status = getattr(resposta, "status", None)
        if status != "completed":
            raise ErroRespostaMalformada(
                self.fornecedor,
                f"interacao terminou com status {status!r}, esperado 'completed'",
            )
        texto = getattr(resposta, "output_text", None)
        if not isinstance(texto, str) or not texto.strip():
            raise ErroRespostaMalformada(self.fornecedor, "resposta sem texto")
        if esquema is not None:
            try:
                json.loads(texto)
            except json.JSONDecodeError as erro:
                raise ErroRespostaMalformada(
                    self.fornecedor,
                    f"esquema pedido, mas a resposta nao e JSON valido ({erro.msg}); "
                    f"inicio da resposta: {texto[:80]!r}",
                ) from erro
        return texto


# ---------------------------------------------------------------- falso


class ClienteFalso:
    """Devolve respostas fixas, em ordem, e registra cada chamada.

    Um item da lista que seja excecao e lancado em vez de devolvido.
    Com repetir=True, a ultima resposta e devolvida indefinidamente.
    """

    fornecedor = "falso"

    def __init__(self, respostas: list, modelo: str = "falso", repetir: bool = False):
        self.modelo = modelo
        self._respostas = list(respostas)
        self._repetir = repetir
        self.chamadas: list[dict] = []

    def gerar(self, prompt: str, esquema: dict | None = None) -> str:
        self.chamadas.append({"prompt": prompt, "esquema": esquema})
        if not self._respostas:
            raise ErroConfiguracao(
                self.fornecedor,
                f"sem resposta programada para a chamada {len(self.chamadas)}",
            )
        if self._repetir and len(self._respostas) == 1:
            item = self._respostas[0]
        else:
            item = self._respostas.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item
