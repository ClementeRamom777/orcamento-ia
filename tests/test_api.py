import json

import pytest
from fastapi.testclient import TestClient

from api.main import LIMITE_TEXTO, criar_app
from ia.cliente import (
    ErroConfiguracao,
    ErroFornecedor,
    ErroIndisponivel,
    ErroLimite,
    ErroRespostaMalformada,
    ErroTimeout,
)
from ia.fornecedores import ClienteFalso
from nucleo.tabela import CAMINHO_PADRAO, carregar_tabela
from tests.apoio import resposta_json

TABELA = carregar_tabela()

FRASE1 = "Bom dia, quanto ficaria 500 folders A4,couchê 150, colorido frente e verso?"
RESPOSTA_FRASE1 = resposta_json(
    produto={"valor": "folder_a4", "origem": "folders A4"},
    tiragem={"valor": 500, "origem": "500"},
    papel={"valor": "couche_150", "tipo": "couche", "origem": "couchê 150"},
    cores={"valor": {"frente": 4, "verso": 4}, "origem": "colorido frente e verso"},
)
FRASE3 = "Boa tarde, quero 5 cartazes em couchê."
RESPOSTA_FRASE3 = resposta_json(
    produto={"valor": "cartaz_a3", "origem": "cartazes"},
    tiragem={"valor": 5, "origem": "5 cartazes"},
    papel={"valor": None, "tipo": "couche", "origem": "couchê"},
)


def _api(*respostas, modelo="modelo-falso"):
    cliente = ClienteFalso(list(respostas), modelo=modelo)
    return TestClient(criar_app(tabela=TABELA, cliente=cliente)), cliente


# ---------------------------------------------------------------- saude e tabela


def test_saude():
    api, _ = _api()
    r = api.get("/saude")
    assert r.status_code == 200
    assert r.json() == {
        "status": "ok",
        "versao_tabela": "2026.11",
        "fornecedor": "falso",
        "modelo": "modelo-falso",
    }


def test_tabela_lista_o_que_o_cliente_pode_pedir_sem_precos():
    api, _ = _api()
    corpo = api.get("/tabela").json()
    assert [p["chave"] for p in corpo["produtos"]] == ["folder_a4", "cartao_visita", "cartaz_a3"]
    assert corpo["papeis"][0] == {
        "chave": "couche_150", "nome": "Couché 150g", "tipo": "couche", "gramatura": 150,
    }
    assert {"chave": "laminacao_fosca", "nome": "Laminação fosca"} in corpo["acabamentos"]
    texto = json.dumps(corpo)
    for interno in ("preco", "custo", "margem", "maquina"):
        assert interno not in texto


def test_docs_no_ar():
    api, _ = _api()
    assert api.get("/docs").status_code == 200
    rotas = api.get("/openapi.json").json()["paths"]
    assert set(rotas) == {"/saude", "/tabela", "/orcamento", "/orcamento/continuar"}


# ---------------------------------------------------------------- orcamento completo


def test_orcamento_completo_no_formato_da_secao_4_3():
    api, cliente = _api(RESPOSTA_FRASE1)
    r = api.post("/orcamento", json={"texto": FRASE1})
    assert r.status_code == 200
    corpo = r.json()
    assert set(corpo) == {
        "status", "extraido", "custos", "custo_total", "preco", "preco_unitario",
        "memoria", "modelo_usado", "versao_tabela", "mensagem",
    }
    assert corpo["status"] == "orcado"
    assert corpo["custos"] == {"papel": 105.0, "impressao": 689.5, "acabamento": 0.0}
    assert corpo["custo_total"] == 794.5
    assert corpo["preco"] == 1128.19
    assert corpo["preco_unitario"] == 2.2564
    assert corpo["modelo_usado"] == "modelo-falso"
    assert corpo["versao_tabela"] == "2026.11"
    assert corpo["extraido"]["papel"] == {"valor": "couche_150", "tipo": "couche", "origem": "couchê 150"}
    assert any("794.500 × 1.42 = 1128.19000" in linha for linha in corpo["memoria"])
    assert corpo["mensagem"].splitlines()[3] == "Preço total: R$ 1.128,19"
    assert "cerca de R$ 2,26" in corpo["mensagem"]
    assert FRASE1 in cliente.chamadas[0]["prompt"]


def test_valores_saem_como_numero_no_json():
    api, _ = _api(RESPOSTA_FRASE1)
    texto = api.post("/orcamento", json={"texto": FRASE1}).text
    assert '"preco":1128.19' in texto
    assert '"preco_unitario":2.2564' in texto


# ---------------------------------------------------------------- pergunta e continuacao


def test_couche_devolve_a_pergunta_com_200():
    api, _ = _api(RESPOSTA_FRASE3)
    r = api.post("/orcamento", json={"texto": FRASE3})
    assert r.status_code == 200
    corpo = r.json()
    assert set(corpo) == {
        "status", "faltando", "pergunta", "texto_acumulado", "extraido", "mensagem",
    }
    assert corpo["status"] == "incompleto"
    assert corpo["faltando"] == [
        {"campo": "papel", "tipo": "ambiguo", "origem": "couchê"},
        {"campo": "cores", "tipo": "ausente", "origem": None},
    ]
    assert corpo["texto_acumulado"] == FRASE3
    assert corpo["mensagem"] == corpo["pergunta"]
    assert corpo["pergunta"].splitlines()[1] == "Entendi 'couchê'. Qual: Couché 150g ou Couché 250g?"


def test_continuacao_com_150_completa_o_orcamento():
    texto = f"{FRASE3}\n150\n4x0"
    resposta = resposta_json(
        produto={"valor": "cartaz_a3", "origem": "cartazes"},
        tiragem={"valor": 5, "origem": "5 cartazes"},
        papel={"valor": "couche_150", "tipo": "couche", "origem": ["couchê", "150"]},
        cores={"valor": {"frente": 4, "verso": 0}, "origem": "4x0"},
    )
    api, cliente = _api(resposta)
    r = api.post(
        "/orcamento/continuar",
        json={"texto_acumulado": f"{FRASE3}\n150", "resposta": "4x0"},
    )
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["status"] == "orcado"
    assert corpo["extraido"]["papel"]["origem"] == "couchê … 150"
    # A API juntou o texto acumulado e a resposta, uma mensagem por linha.
    assert f"<pedido>\n{texto}\n</pedido>" in cliente.chamadas[0]["prompt"]
    # 5 folhas; papel 2.10 + impressao 340.19 = 342.29 (acima do minimo); x 1.42 = 486.0518.
    assert corpo["preco"] == 486.05


def test_continuacao_que_ainda_falta_devolve_o_texto_acumulado_juntado():
    api, _ = _api(RESPOSTA_FRASE3)
    r = api.post("/orcamento/continuar", json={"texto_acumulado": FRASE3, "resposta": "nao sei"})
    corpo = r.json()
    assert corpo["status"] == "incompleto"
    assert corpo["texto_acumulado"] == f"{FRASE3}\nnao sei"


def test_150_da_tiragem_nao_vira_gramatura_pela_api():
    texto = "cartazes em couchê, 150 unidades, 4x0"
    resposta = resposta_json(
        produto={"valor": "cartaz_a3", "origem": "cartazes"},
        tiragem={"valor": 150, "origem": "150 unidades"},
        papel={"valor": "couche_150", "tipo": "couche", "origem": ["couchê", "150"]},
        cores={"valor": {"frente": 4, "verso": 0}, "origem": "4x0"},
    )
    api, _ = _api(resposta)
    corpo = api.post("/orcamento", json={"texto": texto}).json()
    assert corpo["status"] == "incompleto"
    assert corpo["faltando"] == [{"campo": "papel", "tipo": "ambiguo", "origem": "couchê"}]


# ---------------------------------------------------------------- entrada invalida (422)


@pytest.mark.parametrize(
    "rota, corpo",
    [
        ("/orcamento", {}),
        ("/orcamento", {"texto": ""}),
        ("/orcamento", {"texto": "   "}),
        ("/orcamento", {"texto": 123}),
        ("/orcamento", {"texto": "x" * (LIMITE_TEXTO + 1)}),
        ("/orcamento", {"texto": "ok", "extra": 1}),
        ("/orcamento/continuar", {"texto_acumulado": "x"}),
        ("/orcamento/continuar", {"texto_acumulado": "", "resposta": "150"}),
        ("/orcamento/continuar", {"texto_acumulado": "x", "resposta": " "}),
    ],
)
def test_entrada_invalida_e_422_sem_chamar_o_modelo(rota, corpo):
    api, cliente = _api()
    assert api.post(rota, json=corpo).status_code == 422
    assert cliente.chamadas == []


def test_texto_e_aparado_antes_de_extrair():
    api, cliente = _api(RESPOSTA_FRASE1)
    api.post("/orcamento", json={"texto": f"  {FRASE1}  "})
    assert f"<pedido>\n{FRASE1}\n</pedido>" in cliente.chamadas[0]["prompt"]


# ---------------------------------------------------------------- erros do fornecedor


@pytest.mark.parametrize(
    "erro, codigo, tipo",
    [
        (ErroLimite("falso", "limite de uso"), 503, "limite"),
        (ErroTimeout("falso", "nao respondeu"), 503, "timeout"),
        (ErroIndisponivel("falso", "HTTP 503"), 503, "indisponivel"),
        (ErroFornecedor("falso", "HTTP 404 modelo inexistente"), 502, "fornecedor"),
        (ErroConfiguracao("falso", "sem resposta"), 500, "configuracao"),
    ],
)
def test_erros_do_fornecedor_viram_codigos_com_o_fornecedor(erro, codigo, tipo):
    api, _ = _api(erro)
    r = api.post("/orcamento", json={"texto": FRASE1})
    assert r.status_code == codigo
    corpo = r.json()
    assert corpo["fornecedor"] == "falso"
    assert corpo["tipo"] == tipo
    assert corpo["erro"].startswith("[falso] ")


def test_resposta_malformada_duas_vezes_e_502():
    api, cliente = _api("nao e json", "{}")
    r = api.post("/orcamento", json={"texto": FRASE1})
    assert r.status_code == 502
    corpo = r.json()
    assert corpo["tipo"] == "resposta_malformada"
    assert corpo["fornecedor"] == "falso"
    assert "depois de 2 tentativas" in corpo["erro"]
    assert len(cliente.chamadas) == 2


def test_resposta_malformada_uma_vez_e_recuperada():
    api, cliente = _api("nao e json", RESPOSTA_FRASE1)
    r = api.post("/orcamento", json={"texto": FRASE1})
    assert r.status_code == 200
    assert r.json()["status"] == "orcado"
    assert len(cliente.chamadas) == 2


def test_malformada_do_cliente_gemini_tambem_e_502():
    api, _ = _api(
        ErroRespostaMalformada("falso", "resposta sem texto"),
        ErroRespostaMalformada("falso", "resposta sem texto"),
    )
    assert api.post("/orcamento", json={"texto": FRASE1}).status_code == 502


# ---------------------------------------------------------------- subida


def test_api_nao_sobe_sem_a_chave(tmp_path):
    env = tmp_path / ".env"
    env.write_text("GEMINI_API_KEY=\n", encoding="utf-8")
    app = criar_app(caminho_env=env)  # tabela real: fornecedor gemini
    with pytest.raises(ErroConfiguracao, match=r"\[gemini\] variavel GEMINI_API_KEY ausente"):
        with TestClient(app):
            pass


def test_api_nao_sobe_com_tabela_invalida(tmp_path):
    from nucleo.tabela import ErroTabela

    arquivo = tmp_path / "t.yaml"
    arquivo.write_text("versao: 1\n", encoding="utf-8")
    with pytest.raises(ErroTabela):
        with TestClient(criar_app(caminho_tabela=arquivo)):
            pass


def test_api_sobe_com_fornecedor_falso_pela_tabela(tmp_path):
    texto = CAMINHO_PADRAO.read_text(encoding="utf-8").replace(
        'fornecedor: "gemini"', 'fornecedor: "falso"'
    )
    arquivo = tmp_path / "t.yaml"
    arquivo.write_text(texto, encoding="utf-8")
    with TestClient(criar_app(caminho_tabela=arquivo)) as api:
        assert api.get("/saude").json()["fornecedor"] == "falso"
