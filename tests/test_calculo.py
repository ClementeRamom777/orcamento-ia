import os
import subprocess
import sys
from decimal import Decimal as D
from pathlib import Path

import pytest
import yaml

from nucleo.calculo import ErroCalculo, Orcamento, calcular, main
from nucleo.modelos import Especificacao
from nucleo.tabela import CAMINHO_PADRAO, _CarregadorDecimal, carregar_tabela
from tests.test_tabela import _DumperDecimal

RAIZ = Path(__file__).resolve().parent.parent
TABELA = carregar_tabela()


def _espec(produto, tiragem, papel, frente, verso, acabamentos=(), origens=None):
    o = origens or {}
    return Especificacao.model_validate(
        {
            "produto": {"valor": produto, "origem": o.get("produto")},
            "tiragem": {"valor": tiragem, "origem": o.get("tiragem")},
            "papel": {"valor": papel, "tipo": None, "origem": o.get("papel")},
            "cores": {"valor": {"frente": frente, "verso": verso}, "origem": o.get("cores")},
            "acabamentos": [{"valor": a, "origem": None} for a in acabamentos],
        }
    )


def _linha(orc: Orcamento, secao, passo):
    linhas = [l for l in orc.memoria if l.secao == secao and l.passo == passo]
    assert len(linhas) == 1, (secao, passo)
    return linhas[0]


def _notas(orc):
    return [l.resultado for l in orc.memoria if l.secao == "nota"]


def _tabela_alterada(tmp_path, mudar):
    dados = yaml.load(CAMINHO_PADRAO.read_text(encoding="utf-8"), Loader=_CarregadorDecimal)
    mudar(dados)
    arquivo = tmp_path / "tabela.yaml"
    arquivo.write_text(yaml.dump(dados, Dumper=_DumperDecimal, allow_unicode=True), encoding="utf-8")
    return carregar_tabela(arquivo)


# ---------------------------------------------------------------- frase 1 (conferida na calculadora)


@pytest.fixture
def frase1():
    origens = {
        "produto": "A4",
        "tiragem": "500",
        "papel": "couchê 150",
        "cores": "colorido frente e verso",
    }
    return calcular(_espec("folder_a4", 500, "couche_150", 4, 4, origens=origens), TABELA)


def test_frase1_resultado(frase1):
    assert frase1.custos.papel == D("105.00")
    assert frase1.custos.impressao == D("689.50")
    assert frase1.custos.acabamento == D("0.00")
    assert frase1.custo_total == D("794.50")
    assert frase1.preco == D("1128.19")
    assert frase1.preco_unitario == D("2.2564")
    assert frase1.minimo_aplicado is False
    assert frase1.versao_tabela == "2026.11"


def test_frase1_valores_exatos(frase1):
    x = frase1.exatos
    assert x.custos.impressao == D("689.500")
    assert x.custo_total == D("794.500")
    assert x.preco == D("1128.19")
    assert x.preco_unitario == D("2.25638")


def test_frase1_memoria_passo_a_passo(frase1):
    esperado = [
        ("folhas", "ceil(500 / 2)", "250"),
        ("cores_total", "4 + 4", "8"),
        ("papel", "250 × 0.42", "105.00"),
        ("acerto", "85.00 × 8", "680.00"),
        ("rodagem", "250 × 0.038", "9.500"),
        ("impressao", "680.00 + 9.500", "689.500"),
        ("acabamento", "nenhum processo", "0"),
        ("soma", "105.00 + 689.500 + 0", "794.500"),
        ("custo_total", "max(794.500, 180.00)", "794.500"),
        ("fator", "1 + 42.0 / 100", "1.42"),
        ("preco", "794.500 × 1.42", "1128.19000"),
        ("preco_unit", "1128.19000 / 500", "2.25638"),
    ]
    contas = [(l.passo, l.entradas, l.resultado) for l in frase1.memoria if l.secao == "contas"]
    assert contas == esperado


def test_frase1_memoria_mostra_origem_de_cada_dado(frase1):
    texto = "\n".join(frase1.memoria_texto())
    assert "origem: 'couchê 150'" in texto
    assert "origem: 'colorido frente e verso'" in texto
    assert "Couché 150g, R$ 0.42 por folha" in texto


def test_frase1_arredondamento_explicado(frase1):
    unit = _linha(frase1, "arredondamento", "preco_unit")
    assert (unit.entradas, unit.resultado) == ("2.25638", "2.2564")
    assert unit.nota == "4 casas, meio para cima"
    preco = _linha(frase1, "arredondamento", "preco")
    assert (preco.entradas, preco.resultado) == ("1128.19000", "1128.19")
    assert any("2.2564 × 500 = 1128.2000, diferente de 1128.19" in n for n in _notas(frase1))
    assert any("markup de 42.0% sobre o custo" in n for n in _notas(frase1))


# ---------------------------------------------------------------- acabamentos


def test_cartao_com_dobra_e_laminacao():
    orc = calcular(
        _espec("cartao_visita", 900, "couche_150", 4, 0, ["dobra", "laminacao_fosca"]), TABELA
    )
    assert _linha(orc, "contas", "folhas").resultado == "38"
    dobra = _linha(orc, "contas", "acab.dobra")
    assert (dobra.entradas, dobra.resultado) == ("35.00 + 0.045 × 38", "36.710")
    assert dobra.nota == "Dobra, maquina Dobradeira"
    lam = _linha(orc, "contas", "acab.laminacao_fosca")
    assert (lam.entradas, lam.resultado) == ("50.00 + 0.380 × 38", "64.440")
    assert lam.nota == "Laminação fosca, maquina Laminadora"
    assert orc.exatos.custos.acabamento == D("101.150")
    assert orc.exatos.custo_total == D("458.554")
    assert orc.exatos.preco == D("651.14668")
    assert orc.custos.papel == D("15.96")
    assert orc.custos.impressao == D("341.44")
    assert orc.custos.acabamento == D("101.15")
    assert orc.custo_total == D("458.55")
    assert orc.preco == D("651.15")
    assert orc.preco_unitario == D("0.7235")  # unitario menor que 1 real, com 4 casas


def test_acabamento_repetido_e_cobrado_uma_vez():
    uma = calcular(_espec("folder_a4", 500, "couche_150", 4, 4, ["dobra"]), TABELA)
    duas = calcular(_espec("folder_a4", 500, "couche_150", 4, 4, ["dobra", "dobra"]), TABELA)
    assert duas.preco == uma.preco
    assert len([l for l in duas.memoria if l.passo == "acab.dobra"]) == 1
    assert any("'dobra' veio 2 vezes" in n and "cobrado uma vez" in n for n in _notas(duas))


# ---------------------------------------------------------------- minimo do pedido


def test_minimo_do_pedido_aplicado():
    orc = calcular(_espec("cartaz_a3", 5, "offset_90", 1, 0), TABELA)
    assert orc.exatos.custo_total == D("180.00")
    assert orc.minimo_aplicado is True
    assert _linha(orc, "contas", "soma").resultado == "86.590"
    assert _linha(orc, "contas", "custo_total").nota == "minimo do pedido aplicado"
    assert orc.preco == D("255.60")
    assert orc.preco_unitario == D("51.1200")
    assert any("custo_total e o minimo do pedido (180.00); os custos somam 86.59" in n for n in _notas(orc))


def test_soma_igual_ao_minimo_nao_e_minimo_aplicado(tmp_path):
    # 5 cartazes offset 1x0 somam 86.590: com o minimo exatamente nesse valor, nao ha aplicacao.
    tabela = _tabela_alterada(tmp_path, lambda d: d["comercial"].update(custo_minimo_pedido=D("86.590")))
    orc = calcular(_espec("cartaz_a3", 5, "offset_90", 1, 0), tabela)
    assert orc.minimo_aplicado is False


# ---------------------------------------------------------------- arredondamento


def test_meio_para_cima_no_limite(tmp_path):
    # custo 180.005 sem markup: meio para cima da 180.01 (o arredondamento do banqueiro daria 180.00).
    def mudar(d):
        d["comercial"]["custo_minimo_pedido"] = D("180.005")
        d["comercial"]["margem_pct"] = D("0")

    orc = calcular(_espec("cartaz_a3", 5, "offset_90", 1, 0), _tabela_alterada(tmp_path, mudar))
    assert orc.exatos.preco == D("180.005")
    assert orc.custo_total == D("180.01")
    assert orc.preco == D("180.01")


def test_divisao_que_nao_termina_arredonda_so_no_fim():
    orc = calcular(_espec("cartaz_a3", 7, "offset_90", 1, 0), TABELA)
    assert orc.preco == D("255.60")
    assert orc.exatos.preco_unitario == D("255.6000") / 7
    assert len(orc.exatos.preco_unitario.as_tuple().digits) == 28
    assert orc.preco_unitario == D("36.5143")


def test_nota_quando_custos_arredondados_nao_somam_o_total(tmp_path):
    # papel 0.005 e rodagem 0.005 por folha: cada um arredonda para cima, o total nao.
    def mudar(d):
        d["papeis"]["offset_90"]["preco_folha"] = D("0.001")
        d["impressao"]["custo_por_folha"] = D("0.001")
        d["impressao"]["custo_acerto_por_cor"] = D("100")
        d["comercial"]["custo_minimo_pedido"] = D("0")

    tabela = _tabela_alterada(tmp_path, mudar)
    orc = calcular(_espec("cartaz_a3", 5, "offset_90", 1, 0), tabela)
    assert orc.exatos.custos.papel == D("0.005")
    assert orc.exatos.custos.impressao == D("100.005")
    assert orc.custos.papel == D("0.01")
    assert orc.custos.impressao == D("100.01")
    assert orc.custo_total == D("100.01")  # 100.010 exato
    assert any("os custos arredondados somam 100.02" in n for n in _notas(orc))


def test_todo_valor_monetario_e_decimal(frase1):
    valores = [
        frase1.custo_total,
        frase1.preco,
        frase1.preco_unitario,
        *frase1.custos.model_dump().values(),
        *frase1.exatos.custos.model_dump().values(),
        frase1.exatos.custo_total,
        frase1.exatos.preco,
        frase1.exatos.preco_unitario,
    ]
    assert all(type(v) is D for v in valores)


def test_toda_linha_de_conta_tem_formula_entradas_e_resultado(frase1):
    for linha in frase1.memoria:
        if linha.secao == "contas":
            assert linha.formula and linha.entradas and linha.resultado


def test_markup_e_sobre_o_custo():
    # Markup de 42% sobre custo 100 da 142 (secao 5), nao 100 / (1 - 0.42).
    orc = calcular(_espec("cartaz_a3", 5, "offset_90", 1, 0), TABELA)
    assert orc.exatos.preco == orc.exatos.custo_total * D("1.42")


# ---------------------------------------------------------------- recusas


def test_especificacao_incompleta_e_recusada():
    e = Especificacao.model_validate(
        {
            "produto": {"valor": "folder_a4", "origem": "x"},
            "tiragem": {"valor": None, "origem": None},
            "papel": {"valor": None, "tipo": "couche", "origem": "couche"},
            "cores": {"valor": {"frente": 4, "verso": 4}, "origem": "4x4"},
            "acabamentos": [{"valor": None, "origem": "laminação brilho"}],
        }
    )
    with pytest.raises(ErroCalculo) as info:
        calcular(e, TABELA)
    assert "tiragem, papel, acabamentos[0] sem valor" in str(info.value)


@pytest.mark.parametrize(
    "espec, trecho",
    [
        (_espec("camisa", 50, "couche_150", 4, 4), "produto 'camisa'"),
        (_espec("folder_a4", 50, "kraft", 4, 4), "papel 'kraft'"),
        (_espec("folder_a4", 50, "couche_150", 4, 4, ["bordado"]), "acabamento 'bordado'"),
        (_espec("folder_a4", 0, "couche_150", 4, 4), "tiragem precisa ser positiva"),
        (_espec("folder_a4", 50, "couche_150", 5, 0), "cores 5x0 fora da faixa"),
        (_espec("folder_a4", 50, "couche_150", 4, -1), "cores 4x-1 fora da faixa"),
    ],
)
def test_especificacao_incoerente_com_a_tabela_e_recusada(espec, trecho):
    with pytest.raises(ErroCalculo, match=trecho):
        calcular(espec, TABELA)


# ---------------------------------------------------------------- linha de comando


def test_main_frase1(capsys):
    args = ["--produto", "folder_a4", "--tiragem", "500", "--papel", "couche_150", "--cores", "4x4"]
    assert main(args) == 0
    saida = capsys.readouterr().out
    assert "preco: 1128.19" in saida
    assert "preco_unitario: 2.2564" in saida
    assert "preco        = custo_total × fator = 794.500 × 1.42 = 1128.19000" in saida


def test_main_com_acabamentos_repetidos(capsys):
    args = ["--produto", "cartao_visita", "--tiragem", "900", "--papel", "couche_150",
            "--cores", "4x0", "--acabamento", "dobra", "--acabamento", "laminacao_fosca"]
    assert main(args) == 0
    assert "preco: 651.15" in capsys.readouterr().out


@pytest.mark.parametrize(
    "cores, trecho", [("4-4", "formato FxV"), ("9x0", "fora da faixa")]
)
def test_main_erro_sai_com_dois(capsys, cores, trecho):
    args = ["--produto", "folder_a4", "--tiragem", "500", "--papel", "couche_150", "--cores", cores]
    assert main(args) == 2
    assert trecho in capsys.readouterr().err


def test_python_m_calculo():
    # Regressao: a saida tem acento ("Couché"); sem fixar a codificacao do filho, o teste
    # dependia de PYTHONIOENCODING do terminal e falhava fora do PowerShell configurado.
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    resultado = subprocess.run(
        [sys.executable, "-m", "nucleo.calculo", "--produto", "folder_a4", "--tiragem", "500",
         "--papel", "couche_150", "--cores", "4x4"],
        cwd=RAIZ, capture_output=True, text=True, encoding="utf-8", env=env,
    )
    assert resultado.returncode == 0
    assert "preco: 1128.19" in resultado.stdout
