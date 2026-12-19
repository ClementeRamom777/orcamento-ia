import json

import pytest
import yaml

from ia.extracao import extrair
from ia.fornecedores import ClienteFalso
from nucleo.lacunas import TipoLacuna as T
from nucleo.lacunas import CABECALHO, classificar
from nucleo.modelos import Descarte, Especificacao, MotivoDescarte
from nucleo.tabela import CAMINHO_PADRAO, _CarregadorDecimal, carregar_tabela
from tests.apoio import bruto
from tests.test_tabela import _DumperDecimal

TABELA = carregar_tabela()


def _espec(**campos):
    base = {
        "produto": {"valor": "folder_a4", "origem": "folders A4"},
        "tiragem": {"valor": 500, "origem": "500"},
        "papel": {"valor": "couche_150", "tipo": "couche", "origem": "couché 150"},
        "cores": {"valor": {"frente": 4, "verso": 4}, "origem": "4x4"},
        "acabamentos": [],
    }
    base.update(campos)
    return Especificacao.model_validate(base)


def _nulo(com_tipo=False):
    return {"valor": None, "tipo": None, "origem": None} if com_tipo else {"valor": None, "origem": None}


def _classificar(descartes=(), tabela=TABELA, **campos):
    return classificar(_espec(**campos), list(descartes), tabela)


def _pares(r):
    return {(l.campo, l.tipo) for l in r.faltando}


# ---------------------------------------------------------------- aceite


def test_texto_completo_nao_produz_pergunta():
    r = _classificar()
    assert r.status == "orcado"
    assert r.faltando == []
    assert r.pergunta is None


def test_sem_papel_pergunta_listando_os_tres_papeis():
    r = _classificar(papel=_nulo(com_tipo=True))
    assert _pares(r) == {("papel", T.AUSENTE)}
    assert r.pergunta == "Qual papel? Temos Couché 150g, Couché 250g ou Offset 90g."


@pytest.mark.parametrize("origem", ["couché", "papel brilhante"])
def test_couche_ou_papel_brilhante_oferece_so_os_dois_couches(origem):
    r = _classificar(papel={"valor": None, "tipo": "couche", "origem": origem})
    assert r.status == "incompleto"
    assert r.faltando[0].model_dump() == {"campo": "papel", "tipo": "ambiguo", "origem": origem}
    assert r.pergunta == f"Entendi '{origem}'. Qual: Couché 150g ou Couché 250g?"
    assert "Offset" not in r.pergunta


def test_colorido_sozinho_pergunta_4x0_ou_4x4():
    r = _classificar(cores={"valor": None, "origem": "colorido"})
    assert _pares(r) == {("cores", T.AMBIGUO)}
    assert r.pergunta == "Entendi 'colorido'. Colorido só na frente (4x0) ou frente e verso (4x4)?"


def test_produto_fora_do_catalogo_produz_so_a_mensagem_do_produto():
    # Tudo mais tambem falta, mas so o produto e informado.
    r = _classificar(
        produto={"valor": None, "origem": "camisas estampadas"},
        tiragem=_nulo(),
        papel=_nulo(com_tipo=True),
        cores={"valor": None, "origem": "colorido"},
        acabamentos=[{"valor": None, "origem": "bordado"}],
    )
    assert r.status == "incompleto"
    assert _pares(r) == {("produto", T.FORA_DO_CATALOGO)}
    assert r.pergunta == (
        "Não trabalhamos com 'camisas estampadas'. "
        "Fazemos Folder A4, Cartão de visita e Cartaz A3."
    )


def test_acabamento_fora_do_catalogo_vem_junto_com_as_outras_perguntas():
    r = _classificar(
        tiragem=_nulo(),
        acabamentos=[
            {"valor": "dobra", "origem": "com dobra"},
            {"valor": None, "origem": "laminação brilho"},
        ],
    )
    assert _pares(r) == {("tiragem", T.AUSENTE), ("acabamentos", T.FORA_DO_CATALOGO)}
    # Uma pergunta so: o aviso de fora do catalogo vem antes, sem cabecalho.
    assert r.pergunta.splitlines() == [
        "Não trabalhamos com 'laminação brilho'. Acabamentos disponíveis: Corte e refile, "
        "Dobra, Laminação fosca, Verniz UV localizado, Hot stamping e Furo.",
        "Quantas unidades?",
    ]


def test_dois_campos_faltando_produzem_uma_pergunta_que_cobre_os_dois():
    r = _classificar(papel={"valor": None, "tipo": "couche", "origem": "couché"}, cores=_nulo())
    assert _pares(r) == {("papel", T.AMBIGUO), ("cores", T.AUSENTE)}
    linhas = r.pergunta.splitlines()
    assert len(linhas) == 3
    assert linhas[0] == CABECALHO
    assert linhas[1] == "Entendi 'couché'. Qual: Couché 150g ou Couché 250g?"
    assert linhas[2].startswith("Quantas cores?")


# ---------------------------------------------------------------- respostas da conversa


def test_acabamento_fora_sozinho_deixa_incompleto():
    r = _classificar(acabamentos=[{"valor": None, "origem": "laminação brilho"}])
    assert r.status == "incompleto"
    assert _pares(r) == {("acabamentos", T.FORA_DO_CATALOGO)}


def test_papel_ambiguo_com_uma_opcao_pergunta_como_confirmacao():
    r = _classificar(papel={"valor": None, "tipo": "offset", "origem": "offset"})
    assert _pares(r) == {("papel", T.AMBIGUO)}
    assert r.pergunta == "Entendi 'offset'. Temos Offset 90g, pode ser?"


@pytest.mark.parametrize("origem", [None, "uns"])
def test_tiragem_sem_valor_e_sempre_ausente(origem):
    r = _classificar(tiragem={"valor": None, "origem": origem})
    assert r.faltando[0].model_dump() == {"campo": "tiragem", "tipo": "ausente", "origem": origem}
    assert r.pergunta == "Quantas unidades?"


def test_uma_linha_por_campo_na_ordem_do_pedido():
    r = _classificar(
        produto=_nulo(), tiragem=_nulo(), papel=_nulo(com_tipo=True), cores=_nulo()
    )
    cabecalho, *linhas = r.pergunta.splitlines()
    assert cabecalho == CABECALHO
    assert [l.split("?")[0] for l in linhas] == [
        "Qual produto",
        "Quantas unidades",
        "Qual papel",
        "Quantas cores",
    ]
    assert linhas[0] == "Qual produto? Fazemos Folder A4, Cartão de visita ou Cartaz A3."
    assert linhas[3] == (
        "Quantas cores? Por exemplo: 4x0 (colorido só na frente), "
        "4x4 (frente e verso) ou 1x0 (preto e branco)."
    )


# ---------------------------------------------------------------- codigos de descarte


def test_cores_acima_do_maximo_viram_fora_do_catalogo_com_o_maximo():
    descarte = Descarte(
        campo="cores",
        motivo=MotivoDescarte.ACIMA_DO_MAXIMO,
        valor_modelo={"frente": 6, "verso": 0},
        origem="6 cores",
    )
    r = _classificar([descarte], cores={"valor": None, "origem": "6 cores"})
    assert r.faltando[0].model_dump() == {
        "campo": "cores",
        "tipo": "fora_do_catalogo",
        "origem": "6 cores",
    }
    assert r.pergunta == (
        "Imprimimos no máximo 4 cores por lado; '6 cores' passa disso. "
        "Quantas cores, até 4 por lado?"
    )
    assert "4x0" not in r.pergunta


def test_descarte_de_outro_campo_nao_muda_as_cores():
    descarte = Descarte(
        campo="tiragem", motivo=MotivoDescarte.ACIMA_DO_MAXIMO, valor_modelo=1, origem="x"
    )
    r = _classificar([descarte], cores={"valor": None, "origem": "colorido"})
    assert _pares(r) == {("cores", T.AMBIGUO)}


def test_extracao_mais_classificacao_de_ponta_a_ponta():
    # Bloco 3 + Bloco 4 com o cliente falso: o modelo escolhe couche_150 sem "150" no texto.
    resposta = {
        "produto": {"valor": "cartaz_a3", "origem": "cartazes"},
        "tiragem": {"valor": 5, "origem": "5 cartazes"},
        "papel": {"valor": "couche_150", "tipo": "couche", "origem": "couchê"},
        "cores": {"valor": {"frente": 8, "verso": 0}, "origem": "8 cores"},
        "acabamentos": [{"valor": "laminacao_fosca", "origem": "laminação brilho"}],
    }
    texto = "Boa tarde, quero 5 cartazes em couchê, 8 cores, laminação brilho."
    x = extrair(texto, TABELA, ClienteFalso([json.dumps(bruto(resposta))]))
    r = classificar(x.especificacao, x.descartes, TABELA)
    assert _pares(r) == {
        ("papel", T.AMBIGUO),
        ("cores", T.FORA_DO_CATALOGO),
        ("acabamentos", T.FORA_DO_CATALOGO),
    }
    linhas = r.pergunta.splitlines()
    # Avisos de fora do catalogo primeiro (cores, depois acabamentos); uma pergunta so, sem cabecalho.
    assert len(linhas) == 3
    assert linhas[0].startswith("Imprimimos no máximo 4 cores por lado; '8 cores'")
    assert linhas[1].startswith("Não trabalhamos com 'laminação brilho'.")
    assert linhas[2] == "Entendi 'couchê'. Qual: Couché 150g ou Couché 250g?"


# ---------------------------------------------------------------- outros casos


def test_papel_fora_do_catalogo_lista_os_papeis():
    r = _classificar(papel={"valor": None, "tipo": None, "origem": "kraft"})
    assert _pares(r) == {("papel", T.FORA_DO_CATALOGO)}
    assert r.pergunta == "Não trabalhamos com 'kraft'. Temos Couché 150g, Couché 250g ou Offset 90g."


def test_papel_com_tipo_sem_papeis_vira_fora_do_catalogo():
    r = _classificar(papel={"valor": None, "tipo": "kraft", "origem": "kraft"})
    assert _pares(r) == {("papel", T.FORA_DO_CATALOGO)}


def test_dois_acabamentos_fora_numa_linha_so():
    r = _classificar(
        acabamentos=[{"valor": None, "origem": "bordado"}, {"valor": None, "origem": "relevo"}]
    )
    assert [(l.campo, l.tipo, l.origem) for l in r.faltando] == [
        ("acabamentos", "fora_do_catalogo", "bordado"),
        ("acabamentos", "fora_do_catalogo", "relevo"),
    ]
    assert len(r.pergunta.splitlines()) == 1
    assert r.pergunta.startswith("Não trabalhamos com 'bordado' nem 'relevo'.")


def test_campo_fora_de_obrigatorios_nao_vira_ausente(tmp_path):
    tabela = _tabela_alterada(tmp_path, lambda d: d.update(obrigatorios=["produto", "tiragem"]))
    r = _classificar(tabela=tabela, papel=_nulo(com_tipo=True), cores=_nulo())
    assert r.status == "orcado"


def test_acabamentos_obrigatorio_sem_nenhum_vira_ausente(tmp_path):
    tabela = _tabela_alterada(tmp_path, lambda d: d["obrigatorios"].append("acabamentos"))
    r = _classificar(tabela=tabela)
    assert _pares(r) == {("acabamentos", T.AUSENTE)}
    assert r.pergunta.startswith("Qual acabamento? Temos Corte e refile, Dobra,")


def test_opcoes_e_maximo_vem_da_tabela(tmp_path):
    def mudar(d):
        d["papeis"]["couche_300"] = {
            "nome": "Couché 300g", "tipo": "couche", "gramatura": 300, "preco_folha": 1,
        }
        d["impressao"]["cores_max_por_lado"] = 6

    tabela = _tabela_alterada(tmp_path, mudar)
    r = _classificar(
        tabela=tabela,
        papel={"valor": None, "tipo": "couche", "origem": "couché"},
        cores={"valor": None, "origem": "colorido"},
    )
    assert r.pergunta.splitlines() == [
        CABECALHO,
        "Entendi 'couché'. Qual: Couché 150g, Couché 250g ou Couché 300g?",
        "Entendi 'colorido'. Colorido só na frente (6x0) ou frente e verso (6x6)?",
    ]


def _tabela_alterada(tmp_path, mudar):
    dados = yaml.load(CAMINHO_PADRAO.read_text(encoding="utf-8"), Loader=_CarregadorDecimal)
    mudar(dados)
    arquivo = tmp_path / "tabela.yaml"
    arquivo.write_text(
        yaml.dump(dados, Dumper=_DumperDecimal, allow_unicode=True), encoding="utf-8"
    )
    return carregar_tabela(arquivo)


# ---------------------------------------------------------------- formato da pergunta


def test_uma_linha_so_nao_tem_cabecalho():
    r = _classificar(tiragem=_nulo())
    assert r.pergunta == "Quantas unidades?"


def test_produto_fora_do_catalogo_nao_tem_cabecalho():
    r = _classificar(produto={"valor": None, "origem": "canecas"}, tiragem=_nulo())
    assert CABECALHO not in r.pergunta
    assert len(r.pergunta.splitlines()) == 1


def test_dois_acabamentos_fora_sozinhos_sao_uma_linha_sem_cabecalho():
    r = _classificar(
        acabamentos=[{"valor": None, "origem": "bordado"}, {"valor": None, "origem": "relevo"}]
    )
    assert len(r.faltando) == 2
    assert CABECALHO not in r.pergunta


def test_fora_do_catalogo_antes_do_cabecalho_e_das_perguntas():
    descarte = Descarte(
        campo="cores", motivo=MotivoDescarte.ACIMA_DO_MAXIMO, valor_modelo=None, origem="6 cores"
    )
    r = _classificar(
        [descarte],
        produto=_nulo(),
        tiragem=_nulo(),
        papel={"valor": None, "tipo": None, "origem": "kraft"},
        cores={"valor": None, "origem": "6 cores"},
        acabamentos=[{"valor": None, "origem": "bordado"}],
    )
    linhas = r.pergunta.splitlines()
    assert [l.split(" ")[0:3] for l in linhas] == [
        ["Não", "trabalhamos", "com"],  # papel (fora)
        ["Imprimimos", "no", "máximo"],  # cores (fora)
        ["Não", "trabalhamos", "com"],  # acabamentos (fora)
        ["Para", "fazer", "o"],  # cabecalho: ha duas perguntas
        ["Qual", "produto?", "Fazemos"],  # produto (ausente)
        ["Quantas", "unidades?"],  # tiragem (ausente)
    ]
    assert "'kraft'" in linhas[0]
    assert "'bordado'" in linhas[2]
    assert linhas[3] == CABECALHO
    # A ordem de faltando continua sendo a dos campos.
    assert [l.campo for l in r.faltando] == ["produto", "tiragem", "papel", "cores", "acabamentos"]


def test_aviso_de_fora_mais_uma_pergunta_nao_tem_cabecalho():
    r = _classificar(
        papel={"valor": None, "tipo": None, "origem": "kraft"},
        cores={"valor": None, "origem": "colorido"},
    )
    assert r.pergunta.splitlines() == [
        "Não trabalhamos com 'kraft'. Temos Couché 150g, Couché 250g ou Offset 90g.",
        "Entendi 'colorido'. Colorido só na frente (4x0) ou frente e verso (4x4)?",
    ]


def test_varios_avisos_de_fora_sem_pergunta_nao_tem_cabecalho():
    descarte = Descarte(
        campo="cores", motivo=MotivoDescarte.ACIMA_DO_MAXIMO, valor_modelo=None, origem="6 cores"
    )
    r = _classificar(
        [descarte],
        papel={"valor": None, "tipo": None, "origem": "kraft"},
        cores={"valor": None, "origem": "6 cores"},
    )
    assert len(r.pergunta.splitlines()) == 2
    assert CABECALHO not in r.pergunta
