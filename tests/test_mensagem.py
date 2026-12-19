from decimal import Decimal as D

import pytest

from api.mensagem import inteiro, mensagem_orcamento, reais
from nucleo.calculo import calcular
from tests.test_calculo import TABELA, _espec


@pytest.mark.parametrize(
    "valor, casas, esperado",
    [
        (D("1128.19"), 2, "R$ 1.128,19"),
        (D("507.51"), 2, "R$ 507,51"),
        (D("0.7235"), 2, "R$ 0,72"),
        (D("0.07"), 2, "R$ 0,07"),
        (D("1234567.8"), 2, "R$ 1.234.567,80"),
        (D("180"), 2, "R$ 180,00"),
        (D("2.25638"), 2, "R$ 2,26"),
        (D("2.25638"), 4, "R$ 2,2564"),
        (D("0.125"), 2, "R$ 0,13"),  # meio para cima
        (D("1000"), 2, "R$ 1.000,00"),
    ],
)
def test_reais_no_formato_brasileiro(valor, casas, esperado):
    assert reais(valor, casas) == esperado


@pytest.mark.parametrize("numero, esperado", [(5, "5"), (500, "500"), (5000, "5.000"), (1250000, "1.250.000")])
def test_inteiro_com_ponto_de_milhar(numero, esperado):
    assert inteiro(numero) == esperado


def _mensagem(espec):
    return mensagem_orcamento(espec, calcular(espec, TABELA), TABELA)


def test_mensagem_da_frase_1():
    assert _mensagem(_espec("folder_a4", 500, "couche_150", 4, 4)).splitlines() == [
        "Orçamento: Folder A4",
        "500 unidades, papel Couché 150g, cores 4x4",
        "Acabamentos: nenhum",
        "Preço total: R$ 1.128,19",
        "Preço por unidade: cerca de R$ 2,26",
    ]


def test_mensagem_com_acabamentos_repetidos_e_unitario_abaixo_de_1_real():
    espec = _espec("cartao_visita", 900, "couche_150", 4, 0, ["dobra", "laminacao_fosca", "dobra"])
    linhas = _mensagem(espec).splitlines()
    assert linhas[1] == "900 unidades, papel Couché 150g, cores 4x0"
    assert linhas[2] == "Acabamentos: Dobra e Laminação fosca"
    assert linhas[3] == "Preço total: R$ 651,15"
    assert linhas[4] == "Preço por unidade: cerca de R$ 0,72"


def test_mensagem_com_milhar_e_tres_acabamentos():
    espec = _espec("cartao_visita", 5000, "couche_250", 4, 4, ["corte_refile", "dobra", "furo"])
    linhas = _mensagem(espec).splitlines()
    assert linhas[1].startswith("5.000 unidades")
    assert linhas[2] == "Acabamentos: Corte e refile, Dobra e Furo"


def test_mensagem_no_singular():
    assert "1 unidade, papel" in _mensagem(_espec("cartaz_a3", 1, "offset_90", 1, 0))


def test_mensagem_nao_mostra_custo_nem_markup():
    texto = _mensagem(_espec("folder_a4", 500, "couche_150", 4, 4))
    assert "794" not in texto  # custo total
    assert "689" not in texto  # custo de impressao
    assert "markup" not in texto.lower()
    assert "42" not in texto


def test_unitario_da_mensagem_arredonda_do_valor_exato():
    # Exato 2.25638: com 2 casas, 2.26. Arredondar o 2.2564 ja arredondado daria o mesmo aqui,
    # mas o exato e a fonte (arredondamento so no fim).
    orc = calcular(_espec("folder_a4", 500, "couche_150", 4, 4), TABELA)
    assert orc.preco_unitario == D("2.2564")
    assert "cerca de R$ 2,26" in mensagem_orcamento(
        _espec("folder_a4", 500, "couche_150", 4, 4), orc, TABELA
    )
