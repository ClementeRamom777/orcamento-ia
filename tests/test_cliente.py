import json
import socket
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest
from google.genai import _interactions as erros_sdk

from ia import fornecedores
from ia.cliente import (
    ErroConfiguracao,
    ErroFornecedor,
    ErroLimite,
    ErroLLM,
    ErroRespostaMalformada,
    ErroTimeout,
    criar_cliente,
    main,
)
from ia.fornecedores import (
    ESPERAS_S,
    RESPOSTA_FIXA_FALSO,
    TENTATIVAS_MAX,
    TIMEOUT_S,
    ClienteFalso,
    ClienteGemini,
    _criar_sdk_gemini,
)
from nucleo.tabela import CAMINHO_PADRAO, ConfigLLM, carregar_tabela

RAIZ = Path(__file__).resolve().parent.parent
CHAVE_FALSA = "chave-de-teste-NAO-REAL-123"


# ---------------------------------------------------------------- sem internet


@pytest.fixture(autouse=True)
def sem_rede(monkeypatch):
    """Qualquer tentativa de abrir conexao de rede durante os testes falha."""

    def _bloqueado(*args, **kwargs):
        raise AssertionError("teste tentou acessar a rede")

    monkeypatch.setattr(socket.socket, "connect", _bloqueado)
    monkeypatch.setattr(socket, "create_connection", _bloqueado)


# ---------------------------------------------------------------- apoio


@pytest.fixture
def env_com_chave(tmp_path):
    arquivo = tmp_path / ".env"
    arquivo.write_text(f"GEMINI_API_KEY={CHAVE_FALSA}\n", encoding="utf-8")
    return arquivo


def _req():
    return httpx2.Request("POST", "https://exemplo.invalid/interactions")


_CLASSE_POR_STATUS = {
    400: erros_sdk.BadRequestError,
    429: erros_sdk.RateLimitError,
}


def _erro_status(codigo):
    """Erro real do SDK para o status dado (5xx usam InternalServerError)."""
    classe = _CLASSE_POR_STATUS.get(codigo, erros_sdk.InternalServerError)
    return classe(f"erro {codigo}", response=httpx2.Response(codigo, request=_req()), body=None)


def _ok(texto="ola", status="completed"):
    return SimpleNamespace(status=status, output_text=texto)


class SdkFalso:
    """Dubles do objeto do SDK: cada item de efeitos e devolvido ou lancado, em ordem."""

    def __init__(self, efeitos):
        self.efeitos = list(efeitos)
        self.chamadas = []
        self.interactions = self

    def create(self, **parametros):
        self.chamadas.append(parametros)
        efeito = self.efeitos.pop(0)
        if isinstance(efeito, BaseException):
            raise efeito
        return efeito


def _gemini(env, efeitos):
    sdk = SdkFalso(efeitos)
    esperas = []
    cliente = ClienteGemini(
        "modelo-x", caminho_env=env, fabrica_sdk=lambda chave: sdk, dormir=esperas.append
    )
    return cliente, sdk, esperas


# ---------------------------------------------------------------- fabrica


def test_fabrica_falso_devolve_resposta_fixa():
    cliente = criar_cliente(ConfigLLM(fornecedor="falso", modelo="m1"))
    assert isinstance(cliente, ClienteFalso)
    assert cliente.fornecedor == "falso"
    assert cliente.modelo == "m1"
    assert cliente.gerar("a") == RESPOSTA_FIXA_FALSO
    assert cliente.gerar("b") == RESPOSTA_FIXA_FALSO


def test_fabrica_gemini_usa_modelo_da_configuracao(env_com_chave, monkeypatch):
    chaves = []
    monkeypatch.setattr(
        fornecedores, "_criar_sdk_gemini", lambda chave: chaves.append(chave) or SdkFalso([])
    )
    cliente = criar_cliente(
        ConfigLLM(fornecedor="gemini", modelo="modelo-da-tabela"), caminho_env=env_com_chave
    )
    assert isinstance(cliente, ClienteGemini)
    assert cliente.modelo == "modelo-da-tabela"
    assert chaves == [CHAVE_FALSA]


def test_fabrica_com_tabela_real_e_gemini_com_modelo_da_tabela(env_com_chave):
    tabela = carregar_tabela()
    cliente = criar_cliente(tabela.llm, caminho_env=env_com_chave)
    assert cliente.fornecedor == "gemini"
    assert cliente.modelo == tabela.llm.modelo


@pytest.mark.parametrize("fornecedor", ["claude", "openai"])
def test_fabrica_recusa_fornecedor_nao_implementado(fornecedor):
    with pytest.raises(ErroConfiguracao) as info:
        criar_cliente(ConfigLLM(fornecedor=fornecedor, modelo="m"))
    assert f"[{fornecedor}]" in str(info.value)
    assert "ainda nao implementado" in str(info.value)


# ---------------------------------------------------------------- chave


def test_env_sem_a_variavel(tmp_path):
    env = tmp_path / ".env"
    env.write_text("OUTRA=valor-secreto\n", encoding="utf-8")
    with pytest.raises(ErroConfiguracao) as info:
        ClienteGemini("m", caminho_env=env)
    mensagem = str(info.value)
    assert mensagem.startswith("[gemini]")
    assert "GEMINI_API_KEY ausente ou vazia" in mensagem
    assert str(env) in mensagem
    assert "valor-secreto" not in mensagem


@pytest.mark.parametrize("conteudo", ["GEMINI_API_KEY=\n", "GEMINI_API_KEY=   \n", ""])
def test_variavel_vazia_conta_como_ausente(tmp_path, conteudo):
    env = tmp_path / ".env"
    env.write_text(conteudo, encoding="utf-8")
    with pytest.raises(ErroConfiguracao, match="GEMINI_API_KEY ausente ou vazia"):
        ClienteGemini("m", caminho_env=env)


def test_arquivo_env_inexistente(tmp_path):
    env = tmp_path / "nao_existe.env"
    with pytest.raises(ErroConfiguracao) as info:
        ClienteGemini("m", caminho_env=env)
    assert "[gemini] arquivo .env nao encontrado" in str(info.value)
    assert "GEMINI_API_KEY" in str(info.value)


def test_chave_do_ambiente_windows_e_ignorada(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "chave-do-ambiente")
    env = tmp_path / ".env"
    env.write_text("", encoding="utf-8")
    with pytest.raises(ErroConfiguracao, match="ausente ou vazia"):
        ClienteGemini("m", caminho_env=env)


def test_chave_vem_do_arquivo_mesmo_com_outra_no_ambiente(env_com_chave, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "chave-do-ambiente")
    monkeypatch.setenv("GOOGLE_API_KEY", "outra-chave-do-ambiente")
    recebidas = []
    ClienteGemini(
        "m", caminho_env=env_com_chave, fabrica_sdk=lambda c: recebidas.append(c) or SdkFalso([])
    )
    assert recebidas == [CHAVE_FALSA]


def test_sdk_real_recebe_chave_do_arquivo_e_sem_repeticao_automatica(monkeypatch):
    # Constroi o cliente real do SDK sem chamar a API.
    monkeypatch.setenv("GOOGLE_API_KEY", "outra-chave-do-ambiente")
    sdk = _criar_sdk_gemini(CHAVE_FALSA)
    assert sdk._api_client.api_key == CHAVE_FALSA
    assert sdk._api_client._http_options.retry_options.attempts == 1


@pytest.mark.parametrize(
    "efeitos",
    [
        [_erro_status(429)] * 3,
        [_erro_status(503)] * 3,
        [_erro_status(400)],
        [erros_sdk.APITimeoutError(_req())],
        [erros_sdk.APIConnectionError(request=_req())],
        [_ok("")],
    ],
    ids=["429", "503", "400", "timeout", "conexao", "vazia"],
)
def test_chave_nao_aparece_em_nenhum_erro(env_com_chave, efeitos):
    cliente, _, _ = _gemini(env_com_chave, efeitos)
    with pytest.raises(ErroLLM) as info:
        cliente.gerar("frase")
    assert CHAVE_FALSA not in str(info.value)


# ---------------------------------------------------------------- chamada


def test_gerar_envia_modelo_prompt_e_timeout(env_com_chave):
    cliente, sdk, _ = _gemini(env_com_chave, [_ok("resposta")])
    assert cliente.gerar("um folder") == "resposta"
    assert sdk.chamadas == [
        {
            "model": "modelo-x",
            "input": "um folder",
            "timeout": TIMEOUT_S,
            "automatic_continuation": False,
        }
    ]


def test_gerar_com_esquema_envia_response_format(env_com_chave):
    esquema = {"type": "object", "properties": {"tiragem": {"type": "integer"}}}
    cliente, sdk, _ = _gemini(env_com_chave, [_ok('{"tiragem": 500}')])
    assert json.loads(cliente.gerar("500 folders", esquema=esquema)) == {"tiragem": 500}
    assert sdk.chamadas[0]["response_format"] == {
        "type": "text",
        "mime_type": "application/json",
        "schema": esquema,
    }


# ---------------------------------------------------------------- repeticao


@pytest.mark.parametrize("codigo", [429, 503])
def test_repetivel_com_sucesso_na_segunda(env_com_chave, codigo):
    cliente, sdk, esperas = _gemini(env_com_chave, [_erro_status(codigo), _ok("deu")])
    assert cliente.gerar("x") == "deu"
    assert len(sdk.chamadas) == 2
    assert esperas == [ESPERAS_S[0]]


def test_sucesso_na_terceira(env_com_chave):
    cliente, sdk, esperas = _gemini(
        env_com_chave, [_erro_status(429), _erro_status(503), _ok("deu")]
    )
    assert cliente.gerar("x") == "deu"
    assert len(sdk.chamadas) == 3
    assert esperas == [2.0, 4.0]


def test_429_esgotado_vira_erro_limite(env_com_chave):
    efeitos = [_erro_status(429)] * 3 + [_ok("nunca chega")]
    cliente, sdk, esperas = _gemini(env_com_chave, efeitos)
    with pytest.raises(ErroLimite) as info:
        cliente.gerar("x")
    assert TENTATIVAS_MAX == 3
    assert len(sdk.chamadas) == 3
    assert esperas == [2.0, 4.0]
    mensagem = str(info.value)
    assert mensagem.startswith("[gemini]")
    assert "HTTP 429" in mensagem
    assert "3 tentativas" in mensagem
    assert "modelo-x" in mensagem


def test_503_esgotado_vira_erro_fornecedor(env_com_chave):
    cliente, sdk, _ = _gemini(env_com_chave, [_erro_status(503)] * 3)
    with pytest.raises(ErroFornecedor) as info:
        cliente.gerar("x")
    assert len(sdk.chamadas) == 3
    assert "HTTP 503" in str(info.value)
    assert "3 tentativas" in str(info.value)


@pytest.mark.parametrize("codigo", [400, 500, 502, 504])
def test_outros_erros_http_falham_na_hora(env_com_chave, codigo):
    cliente, sdk, esperas = _gemini(env_com_chave, [_erro_status(codigo), _ok()])
    with pytest.raises(ErroFornecedor) as info:
        cliente.gerar("x")
    assert len(sdk.chamadas) == 1
    assert esperas == []
    assert f"HTTP {codigo}" in str(info.value)
    assert str(info.value).startswith("[gemini]")


# ---------------------------------------------------------------- timeout e conexao


@pytest.mark.parametrize(
    "erro", [erros_sdk.APITimeoutError(_req()), TimeoutError("estourou")]
)
def test_timeout_vira_erro_timeout_sem_repetir(env_com_chave, erro):
    cliente, sdk, esperas = _gemini(env_com_chave, [erro, _ok()])
    with pytest.raises(ErroTimeout) as info:
        cliente.gerar("x")
    assert len(sdk.chamadas) == 1
    assert esperas == []
    assert f"nao respondeu em {TIMEOUT_S:g} s" in str(info.value)
    assert str(info.value).startswith("[gemini]")


def test_falha_de_conexao_vira_erro_fornecedor(env_com_chave):
    erro = erros_sdk.APIConnectionError(request=_req())
    cliente, _, _ = _gemini(env_com_chave, [erro])
    with pytest.raises(ErroFornecedor, match=r"\[gemini\] falha de conexao"):
        cliente.gerar("x")


# ---------------------------------------------------------------- resposta malformada


@pytest.mark.parametrize("texto", ["", "   ", None, 123])
def test_resposta_sem_texto(env_com_chave, texto):
    cliente, _, _ = _gemini(env_com_chave, [_ok(texto)])
    with pytest.raises(ErroRespostaMalformada, match=r"\[gemini\] resposta sem texto"):
        cliente.gerar("x")


def test_resposta_sem_atributo_output_text(env_com_chave):
    cliente, _, _ = _gemini(env_com_chave, [SimpleNamespace(status="completed")])
    with pytest.raises(ErroRespostaMalformada, match="resposta sem texto"):
        cliente.gerar("x")


@pytest.mark.parametrize("status", ["incomplete", "failed", "requires_continuation", None])
def test_status_diferente_de_completed(env_com_chave, status):
    cliente, _, _ = _gemini(env_com_chave, [_ok("parcial", status=status)])
    with pytest.raises(ErroRespostaMalformada) as info:
        cliente.gerar("x")
    assert f"status {status!r}" in str(info.value)


def test_json_invalido_com_esquema(env_com_chave):
    cliente, _, _ = _gemini(env_com_chave, [_ok("{tiragem: 500")])
    with pytest.raises(ErroRespostaMalformada) as info:
        cliente.gerar("x", esquema={"type": "object"})
    assert "nao e JSON valido" in str(info.value)
    assert "{tiragem: 500" in str(info.value)


def test_texto_comum_sem_esquema_nao_e_validado_como_json(env_com_chave):
    cliente, _, _ = _gemini(env_com_chave, [_ok("texto livre")])
    assert cliente.gerar("x") == "texto livre"


def test_erro_de_validacao_do_sdk_vira_resposta_malformada(env_com_chave):
    erro = erros_sdk.APIResponseValidationError(
        response=httpx2.Response(200, request=_req()), body=None
    )
    cliente, _, _ = _gemini(env_com_chave, [erro])
    with pytest.raises(ErroRespostaMalformada, match="fora do formato do SDK"):
        cliente.gerar("x")


# ---------------------------------------------------------------- cliente falso


def test_falso_devolve_em_ordem_e_registra_chamadas():
    cliente = ClienteFalso(["um", "dois"])
    assert cliente.gerar("p1") == "um"
    assert cliente.gerar("p2", esquema={"type": "object"}) == "dois"
    assert cliente.chamadas == [
        {"prompt": "p1", "esquema": None},
        {"prompt": "p2", "esquema": {"type": "object"}},
    ]


def test_falso_sem_respostas_restantes_falha_visivel():
    cliente = ClienteFalso(["um"])
    cliente.gerar("p1")
    with pytest.raises(ErroConfiguracao, match=r"\[falso\] sem resposta programada para a chamada 2"):
        cliente.gerar("p2")


def test_falso_lanca_erro_programado():
    cliente = ClienteFalso([ErroLimite("falso", "simulado"), "depois"])
    with pytest.raises(ErroLimite):
        cliente.gerar("p1")
    assert cliente.gerar("p2") == "depois"


def test_falso_repetir_devolve_a_ultima_indefinidamente():
    cliente = ClienteFalso(["a", "b"], repetir=True)
    assert [cliente.gerar(str(i)) for i in range(4)] == ["a", "b", "b", "b"]


# ---------------------------------------------------------------- linha de comando


def _tabela_com_fornecedor(tmp_path, fornecedor):
    texto = CAMINHO_PADRAO.read_text(encoding="utf-8").replace(
        'fornecedor: "gemini"', f'fornecedor: "{fornecedor}"'
    )
    arquivo = tmp_path / "tabela.yaml"
    arquivo.write_text(texto, encoding="utf-8")
    return arquivo


def test_main_com_falso(tmp_path, capsys):
    tabela = _tabela_com_fornecedor(tmp_path, "falso")
    assert main(["500 folders", "--tabela", str(tabela)]) == 0
    saida = capsys.readouterr().out
    assert "fornecedor: falso" in saida
    assert f"resposta: {RESPOSTA_FIXA_FALSO}" in saida


def test_main_gemini_sem_chave_sai_com_dois(tmp_path, capsys):
    env = tmp_path / ".env"
    env.write_text("", encoding="utf-8")
    assert main(["x", "--env", str(env)]) == 2
    erro = capsys.readouterr().err
    assert "[gemini] variavel GEMINI_API_KEY ausente ou vazia" in erro


def test_main_tabela_invalida_sai_com_dois(tmp_path, capsys):
    arquivo = tmp_path / "t.yaml"
    arquivo.write_text("versao: 1\n", encoding="utf-8")
    assert main(["x", "--tabela", str(arquivo)]) == 2


def test_python_m_com_falso(tmp_path):
    tabela = _tabela_com_fornecedor(tmp_path, "falso")
    resultado = subprocess.run(
        [sys.executable, "-m", "ia.cliente", "500 folders", "--tabela", str(tabela)],
        cwd=RAIZ,
        capture_output=True,
        text=True,
    )
    assert resultado.returncode == 0
    assert f"resposta: {RESPOSTA_FIXA_FALSO}" in resultado.stdout


def test_python_m_gemini_sem_chave_sai_com_dois_sem_traceback(tmp_path):
    # Regressao: com -m, o erro do fornecedor escapava do except de main (traceback, codigo 1).
    env = tmp_path / ".env"
    env.write_text("GEMINI_API_KEY=\n", encoding="utf-8")
    resultado = subprocess.run(
        [sys.executable, "-m", "ia.cliente", "x", "--env", str(env)],
        cwd=RAIZ,
        capture_output=True,
        text=True,
    )
    assert resultado.returncode == 2
    assert "[gemini] variavel GEMINI_API_KEY ausente ou vazia" in resultado.stderr
    assert "Traceback" not in resultado.stderr
