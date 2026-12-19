import json

import pytest

from avaliacao.rodar import (
    NAO_AVALIADO,
    PAUSA_S,
    ErroFrases,
    avaliar,
    carregar_frases,
    comparar,
    main,
    resumir,
)
from ia.fornecedores import ClienteFalso
from ia.cliente import ErroLimite
from nucleo.tabela import CAMINHO_PADRAO, carregar_tabela

TABELA = carregar_tabela()


def _resposta(**campos):
    base = {
        "produto": {"valor": None, "origem": None},
        "tiragem": {"valor": None, "origem": None},
        "papel": {"valor": None, "tipo": None, "origem": None},
        "cores": {"valor": None, "origem": None},
        "acabamentos": [],
    }
    base.update(campos)
    return json.dumps(base)


# ---------------------------------------------------------------- frases


def test_frases_reais_carregam():
    frases = carregar_frases()
    assert [f["id"] for f in frases] == list(range(1, 11))


def test_frases_com_campo_desconhecido_sao_recusadas(tmp_path):
    arquivo = tmp_path / "f.yaml"
    arquivo.write_text(
        "frases:\n  - id: 1\n    texto: x\n    esperado: {extraido: {gramatura: 150}}\n",
        encoding="utf-8",
    )
    with pytest.raises(ErroFrases, match="gramatura"):
        carregar_frases(arquivo)


@pytest.mark.parametrize("conteudo", ["", "frases: []\n", "frases:\n  - id: 1\n"])
def test_frases_fora_do_formato(tmp_path, conteudo):
    arquivo = tmp_path / "f.yaml"
    arquivo.write_text(conteudo, encoding="utf-8")
    with pytest.raises(ErroFrases):
        carregar_frases(arquivo)


# ---------------------------------------------------------------- comparacao


def test_comparar_avalia_so_campos_listados():
    obtido = {"produto": "folder_a4", "tiragem": 999, "papel": None, "cores": None, "acabamentos": []}
    comp = comparar({"extraido": {"produto": "folder_a4"}}, obtido)
    assert list(comp["campos"]) == ["produto"]
    assert comp["acertou_tudo"] is True
    assert comp["status"] == NAO_AVALIADO
    assert comp["faltando"] == NAO_AVALIADO


def test_comparar_acabamentos_ignora_ordem():
    obtido = {"acabamentos": ["hot_stamping", "dobra"]}
    assert comparar({"extraido": {"acabamentos": ["dobra", "hot_stamping"]}}, obtido)["acertou_tudo"]
    assert not comparar({"extraido": {"acabamentos": ["dobra"]}}, obtido)["acertou_tudo"]


def test_comparar_cores_e_valor_errado():
    obtido = {"cores": {"frente": 4, "verso": 0}, "tiragem": 50}
    comp = comparar({"extraido": {"cores": {"frente": 4, "verso": 4}, "tiragem": 50}}, obtido)
    assert comp["campos"]["cores"]["acertou"] is False
    assert comp["campos"]["tiragem"]["acertou"] is True
    assert comp["acertou_tudo"] is False


def test_comparar_sem_extracao_erra_todos_os_campos():
    comp = comparar({"extraido": {"produto": "folder_a4", "acabamentos": []}}, None)
    assert [c["acertou"] for c in comp["campos"].values()] == [False, False]


def test_frase_so_com_faltando_avalia_so_o_faltando():
    esperado = {"faltando": [{"campo": "produto", "tipo": "fora_do_catalogo"}]}
    lacunas = {
        "status": "incompleto",
        "faltando": [{"campo": "produto", "tipo": "fora_do_catalogo", "origem": "camisas"}],
    }
    comp = comparar(esperado, {}, lacunas)
    assert comp["campos"] == {}
    assert comp["status"] == NAO_AVALIADO
    assert comp["faltando"]["acertou"] is True
    assert comp["acertou_tudo"] is True


def _lacunas(status, *pares):
    return {
        "status": status,
        "faltando": [{"campo": c, "tipo": t, "origem": None} for c, t in pares],
    }


def test_faltando_compara_como_conjunto_de_pares():
    esperado = {
        "status": "incompleto",
        "faltando": [{"campo": "papel", "tipo": "ambiguo"}, {"campo": "cores", "tipo": "ausente"}],
    }
    # Ordem diferente e par repetido (dois acabamentos fora) nao contam.
    obtido = _lacunas("incompleto", ("cores", "ausente"), ("papel", "ambiguo"), ("papel", "ambiguo"))
    comp = comparar(esperado, {}, obtido)
    assert comp["status"]["acertou"] and comp["faltando"]["acertou"]
    assert comp["faltando"]["obtido"] == [["cores", "ausente"], ["papel", "ambiguo"]]


@pytest.mark.parametrize(
    "obtido",
    [
        _lacunas("incompleto", ("papel", "ausente")),  # tipo errado
        _lacunas("incompleto", ("papel", "ambiguo"), ("cores", "ausente")),  # par a mais
        _lacunas("incompleto"),  # par a menos
    ],
)
def test_faltando_diferente_erra(obtido):
    esperado = {"status": "incompleto", "faltando": [{"campo": "papel", "tipo": "ambiguo"}]}
    comp = comparar(esperado, {}, obtido)
    assert comp["faltando"]["acertou"] is False
    assert comp["acertou_tudo"] is False


def test_status_errado_derruba_a_frase():
    esperado = {"status": "orcado", "faltando": []}
    comp = comparar(esperado, {}, _lacunas("incompleto", ("cores", "ausente")))
    assert comp["status"] == {"esperado": "orcado", "obtido": "incompleto", "acertou": False}
    assert comp["acertou_tudo"] is False


def test_faltando_vazio_esperado_e_obtido_acerta():
    comp = comparar({"status": "orcado", "faltando": []}, {}, _lacunas("orcado"))
    assert comp["acertou_tudo"] is True


def test_sem_lacunas_por_erro_status_e_faltando_erram():
    comp = comparar({"status": "orcado", "faltando": []}, None, None)
    assert comp["status"]["acertou"] is False
    assert comp["faltando"]["acertou"] is False


# ---------------------------------------------------------------- avaliar


def test_resumir_ignora_acabamento_com_valor_nulo():
    from ia.extracao import extrair

    texto = "folder com dobra e laminacao brilho"
    resposta = _resposta(
        acabamentos=[
            {"valor": "dobra", "origem": "com dobra"},
            {"valor": None, "origem": "laminacao brilho"},
        ]
    )
    r = extrair(texto, TABELA, ClienteFalso([resposta]))
    assert resumir(r.especificacao)["acabamentos"] == ["dobra"]


def test_avaliar_monta_placar_pausa_e_registra_erro():
    frases = [
        {"id": 1, "texto": "500 folders", "esperado": {"extraido": {"produto": "folder_a4", "tiragem": 500}}},
        {"id": 2, "texto": "cartazes", "esperado": {"extraido": {"produto": "cartaz_a3"}}},
        {"id": 3, "texto": "x", "esperado": {"extraido": {"produto": "folder_a4"}}},
    ]
    cliente = ClienteFalso(
        [
            _resposta(
                produto={"valor": "folder_a4", "origem": "folders"},
                tiragem={"valor": 500, "origem": "500"},
            ),
            _resposta(produto={"valor": "folder_a4", "origem": "cartazes"}),
            ErroLimite("falso", "simulado"),
        ]
    )
    pausas = []
    relatorio = avaliar(frases, TABELA, cliente, dormir=pausas.append)

    assert pausas == [PAUSA_S, PAUSA_S]
    p = relatorio["placar"]
    assert p["frases"] == 3
    assert p["frases_todas_certas"] == 1
    assert (p["campos_certos"], p["campos_avaliados"]) == (2, 4)
    assert p["frases_com_erro"] == 1
    # Nenhuma dessas frases traz status ou faltando no esperado.
    assert (p["status_avaliados"], p["faltando_avaliados"]) == (0, 0)
    erro = relatorio["frases"][2]
    assert "[falso] simulado" in erro["erro"]
    assert erro["comparacao"]["acertou_tudo"] is False
    assert relatorio["frases"][0]["resposta_bruta"] is not None


def test_avaliar_sem_dormir_usa_time_sleep_da_hora_da_chamada(monkeypatch):
    # Regressao: o padrao dormir=time.sleep ficava preso na definicao e os testes dormiam de verdade.
    pausas = []
    monkeypatch.setattr("avaliacao.rodar.time.sleep", pausas.append)
    frases = [{"id": i, "texto": "x", "esperado": {}} for i in (1, 2)]
    avaliar(frases, TABELA, ClienteFalso([_resposta()], repetir=True))
    assert pausas == [PAUSA_S]


def test_avaliar_classifica_e_mede_status_e_faltando():
    frases = [
        {
            "id": 3,
            "texto": "Boa tarde, quero 5 cartazes em couchê.",
            "esperado": {
                "status": "incompleto",
                "extraido": {"produto": "cartaz_a3", "tiragem": 5},
                "faltando": [
                    {"campo": "papel", "tipo": "ambiguo"},
                    {"campo": "cores", "tipo": "ausente"},
                ],
            },
        }
    ]
    resposta = _resposta(
        produto={"valor": "cartaz_a3", "origem": "cartazes"},
        tiragem={"valor": 5, "origem": "5 cartazes"},
        papel={"valor": None, "tipo": "couche", "origem": "couchê"},
    )
    relatorio = avaliar(frases, TABELA, ClienteFalso([resposta]), dormir=lambda s: None)
    frase = relatorio["frases"][0]
    assert frase["comparacao"]["acertou_tudo"] is True
    assert frase["lacunas"]["pergunta"].splitlines()[:2] == [
        "Para fazer o orçamento, preciso saber:",
        "Entendi 'couchê'. Qual: Couché 150g ou Couché 250g?",
    ]
    p = relatorio["placar"]
    assert (p["status_certos"], p["status_avaliados"]) == (1, 1)
    assert (p["faltando_certos"], p["faltando_avaliados"]) == (1, 1)


def test_avaliar_registra_descartes():
    frases = [{"id": 1, "texto": "cartazes em couche", "esperado": {"extraido": {"papel": None}}}]
    cliente = ClienteFalso([_resposta(papel={"valor": "couche_150", "tipo": "couche", "origem": "couche"})])
    relatorio = avaliar(frases, TABELA, cliente, dormir=lambda s: None)
    descartes = relatorio["frases"][0]["descartes"]
    assert descartes[0]["motivo"] == "gramatura_fora_da_origem"
    json.dumps(relatorio)  # o relatorio inteiro precisa ser serializavel


# ---------------------------------------------------------------- linha de comando


def _tabela_falso(tmp_path):
    texto = CAMINHO_PADRAO.read_text(encoding="utf-8").replace(
        'fornecedor: "gemini"', 'fornecedor: "falso"'
    )
    arquivo = tmp_path / "tabela.yaml"
    arquivo.write_text(texto, encoding="utf-8")
    return arquivo


def test_main_grava_json_com_modelo_trocado(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("avaliacao.rodar.time.sleep", lambda s: None)
    saida = tmp_path / "resultados"
    codigo = main(
        ["--tabela", str(_tabela_falso(tmp_path)), "--saida", str(saida), "--modelo", "outro-modelo"]
    )
    assert codigo == 0
    arquivos = list(saida.glob("*.json"))
    assert len(arquivos) == 1
    assert arquivos[0].name.endswith("_outro-modelo.json")
    relatorio = json.loads(arquivos[0].read_text(encoding="utf-8"))
    assert relatorio["modelo"] == "outro-modelo"
    assert relatorio["fornecedor"] == "falso"
    assert relatorio["placar"]["frases"] == 10
    # A resposta fixa do cliente falso nao e JSON: toda frase registra o erro e segue.
    assert relatorio["placar"]["frases_com_erro"] == 10
    # Frases 1 e 2 trazem preco: avaliadas, e erradas porque a chamada falhou.
    assert (relatorio["placar"]["preco_certos"], relatorio["placar"]["preco_avaliados"]) == (0, 2)
    saida = capsys.readouterr().out
    assert "Placar:" in saida
    assert "preco 0/2" in saida


def test_main_nao_altera_a_tabela(tmp_path, monkeypatch):
    monkeypatch.setattr("avaliacao.rodar.time.sleep", lambda s: None)
    tabela = _tabela_falso(tmp_path)
    antes = tabela.read_text(encoding="utf-8")
    main(["--tabela", str(tabela), "--saida", str(tmp_path / "r"), "--modelo", "x"])
    assert tabela.read_text(encoding="utf-8") == antes


def test_main_frases_invalidas_sai_com_dois(tmp_path, capsys):
    frases = tmp_path / "f.yaml"
    frases.write_text("frases: []\n", encoding="utf-8")
    assert main(["--tabela", str(_tabela_falso(tmp_path)), "--frases", str(frases)]) == 2


# ---------------------------------------------------------------- preco


from decimal import Decimal as D  # noqa: E402


def test_frases_reais_trazem_preco_em_texto_nas_frases_1_e_2():
    precos = {f["id"]: f["esperado"].get("preco") for f in carregar_frases()}
    assert precos[1] == "1128.19"
    assert precos[2] == "507.51"
    assert all(precos[i] is None for i in range(3, 11))


@pytest.mark.parametrize(
    "valor, trecho",
    [("1128.19", "texto entre aspas"), ('"abc"', "nao e numero"), ('".inf"', "nao e numero")],
    ids=["numero-sem-aspas", "texto-nao-numerico", "infinito"],
)
def test_preco_esperado_invalido_e_recusado(tmp_path, valor, trecho):
    arquivo = tmp_path / "f.yaml"
    arquivo.write_text(
        f"frases:\n  - id: 7\n    texto: x\n    esperado: {{preco: {valor}}}\n", encoding="utf-8"
    )
    with pytest.raises(ErroFrases, match=trecho) as info:
        carregar_frases(arquivo)
    assert "frase 7" in str(info.value)


@pytest.mark.parametrize(
    "obtido, acertou",
    [(D("1128.19"), True), (D("1128.190"), True), (D("1128.18"), False), (None, False)],
)
def test_comparar_preco_como_decimal(obtido, acertou):
    comp = comparar({"preco": "1128.19"}, {}, None, obtido)
    assert comp["preco"]["acertou"] is acertou
    assert comp["preco"]["esperado"] == "1128.19"
    assert comp["acertou_tudo"] is acertou


def test_comparar_sem_preco_esperado_nao_avalia():
    assert comparar({}, {}, None, D("1"))["preco"] == NAO_AVALIADO


_FRASE1 = {
    "id": 1,
    "texto": "Bom dia, quanto ficaria 500 folders A4,couchê 150, colorido frente e verso?",
    "esperado": {
        "status": "orcado",
        "extraido": {"produto": "folder_a4", "tiragem": 500},
        "faltando": [],
        "preco": "1128.19",
    },
}
_RESPOSTA_FRASE1 = _resposta(
    produto={"valor": "folder_a4", "origem": "folders A4"},
    tiragem={"valor": 500, "origem": "500"},
    papel={"valor": "couche_150", "tipo": "couche", "origem": "couchê 150"},
    cores={"valor": {"frente": 4, "verso": 4}, "origem": "colorido frente e verso"},
)


def test_avaliar_frase_orcada_calcula_e_compara_o_preco():
    relatorio = avaliar([_FRASE1], TABELA, ClienteFalso([_RESPOSTA_FRASE1]), dormir=lambda s: None)
    frase = relatorio["frases"][0]
    assert frase["comparacao"]["preco"] == {"esperado": "1128.19", "obtido": "1128.19", "acertou": True}
    assert frase["comparacao"]["acertou_tudo"] is True
    orc = frase["orcamento"]
    assert orc["preco"] == "1128.19"
    assert orc["preco_unitario"] == "2.2564"
    assert orc["custos"] == {"papel": "105.00", "impressao": "689.50", "acabamento": "0.00"}
    assert any("794.500 × 1.42 = 1128.19000" in l for l in orc["memoria"])
    assert frase["erro_calculo"] is None
    p = relatorio["placar"]
    assert (p["preco_certos"], p["preco_avaliados"]) == (1, 1)
    json.dumps(relatorio)  # valores do orcamento sao texto, nao Decimal


def test_avaliar_preco_errado_derruba_a_frase():
    frase = {**_FRASE1, "esperado": {**_FRASE1["esperado"], "preco": "1000.00"}}
    relatorio = avaliar([frase], TABELA, ClienteFalso([_RESPOSTA_FRASE1]), dormir=lambda s: None)
    comp = relatorio["frases"][0]["comparacao"]
    assert comp["preco"]["acertou"] is False
    assert comp["acertou_tudo"] is False
    assert relatorio["placar"]["preco_certos"] == 0


def test_avaliar_frase_incompleta_com_preco_esperado_nao_calcula():
    resposta = _resposta(produto={"valor": "folder_a4", "origem": "folders A4"})
    relatorio = avaliar([_FRASE1], TABELA, ClienteFalso([resposta]), dormir=lambda s: None)
    frase = relatorio["frases"][0]
    assert frase["lacunas"]["status"] == "incompleto"
    assert frase["orcamento"] is None
    assert frase["comparacao"]["preco"]["obtido"] is None
    assert frase["comparacao"]["preco"]["acertou"] is False


def test_avaliar_orcado_sem_preco_esperado_nao_calcula():
    frase = {**_FRASE1, "esperado": {k: v for k, v in _FRASE1["esperado"].items() if k != "preco"}}
    relatorio = avaliar([frase], TABELA, ClienteFalso([_RESPOSTA_FRASE1]), dormir=lambda s: None)
    assert relatorio["frases"][0]["orcamento"] is None
    assert relatorio["frases"][0]["comparacao"]["preco"] == NAO_AVALIADO
    assert relatorio["placar"]["preco_avaliados"] == 0


def test_avaliar_frase_com_erro_de_chamada_erra_o_preco():
    relatorio = avaliar(
        [_FRASE1], TABELA, ClienteFalso([ErroLimite("falso", "simulado")]), dormir=lambda s: None
    )
    frase = relatorio["frases"][0]
    assert frase["orcamento"] is None
    assert frase["comparacao"]["preco"]["acertou"] is False
    assert relatorio["placar"]["preco_avaliados"] == 1
