import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from nucleo.tabela import (
    CAMINHO_PADRAO,
    CAMPOS_ESPECIFICACAO,
    ErroTabela,
    _CarregadorDecimal,
    carregar_tabela,
    main,
)

RAIZ = Path(__file__).resolve().parent.parent


class _DumperDecimal(yaml.SafeDumper):
    pass


_DumperDecimal.add_representer(
    Decimal,
    lambda d, v: d.represent_scalar("tag:yaml.org,2002:float", str(v)),
)


@pytest.fixture
def dados():
    """Conteudo da tabela real, como dict, para mutar em cada teste."""
    return yaml.load(CAMINHO_PADRAO.read_text(encoding="utf-8"), Loader=_CarregadorDecimal)


@pytest.fixture
def gravar(tmp_path):
    def _gravar(conteudo):
        arquivo = tmp_path / "tabela_teste.yaml"
        if isinstance(conteudo, str):
            arquivo.write_text(conteudo, encoding="utf-8")
        else:
            arquivo.write_text(yaml.dump(conteudo, Dumper=_DumperDecimal), encoding="utf-8")
        return arquivo

    return _gravar


def _apagar(dados, caminho):
    *pais, ultima = caminho.split(".")
    alvo = dados
    for p in pais:
        alvo = alvo[p]
    del alvo[ultima]


def _definir(dados, caminho, valor):
    *pais, ultima = caminho.split(".")
    alvo = dados
    for p in pais:
        alvo = alvo[p]
    alvo[ultima] = valor


def _erro(arquivo):
    with pytest.raises(ErroTabela) as info:
        carregar_tabela(arquivo)
    return str(info.value)


# ---------------------------------------------------------------- tabela real


def test_tabela_real_carrega():
    t = carregar_tabela()
    assert t.versao == "2026.11"
    assert set(t.produtos) == {"folder_a4", "cartao_visita", "cartaz_a3"}
    assert set(t.papeis) == {"couche_150", "couche_250", "offset_90"}
    assert set(t.acabamentos) == {
        "corte_refile",
        "dobra",
        "laminacao_fosca",
        "verniz_uv_localizado",
        "hot_stamping",
        "furo",
    }
    assert t.papeis["couche_150"].tipo == "couche"
    assert t.papeis["couche_150"].gramatura == 150
    assert t.papeis["offset_90"].tipo == "offset"
    assert t.papeis["offset_90"].gramatura == 90
    assert t.acabamentos["hot_stamping"].maquina == "Hot stamping"
    assert t.acabamentos["verniz_uv_localizado"].maquina == "Envernizadora UV"
    assert t.produtos["cartao_visita"].pecas_por_folha == 24
    assert t.impressao.cores_max_por_lado == 4
    assert t.obrigatorios == ["produto", "tiragem", "papel", "cores"]
    assert t.llm.fornecedor == "gemini"
    assert t.llm.modelo == "gemini-3.5-flash-lite"


def test_preco_vira_decimal_exato_a_partir_do_texto():
    t = carregar_tabela()
    preco = t.papeis["couche_150"].preco_folha
    assert isinstance(preco, Decimal)
    assert preco == Decimal("0.42")
    # Prova de que nao passou por float: Decimal(0.42) e outro numero.
    assert preco != Decimal(0.42)


def test_outros_valores_monetarios_sao_decimal_exatos():
    t = carregar_tabela()
    assert t.impressao.custo_por_folha == Decimal("0.038")
    assert t.impressao.custo_acerto_por_cor == Decimal("85.00")
    assert t.acabamentos["laminacao_fosca"].preco_folha == Decimal("0.380")
    assert t.comercial.margem_pct == Decimal("42.0")
    assert t.comercial.custo_minimo_pedido == Decimal("180.00")


def test_inteiro_em_campo_monetario_vira_decimal(dados, gravar):
    dados["acabamentos"]["dobra"]["custo_fixo"] = 35
    t = carregar_tabela(gravar(dados))
    assert t.acabamentos["dobra"].custo_fixo == Decimal("35")
    assert isinstance(t.acabamentos["dobra"].custo_fixo, Decimal)


def test_obrigatorios_padrao_estao_no_esquema():
    for campo in carregar_tabela().obrigatorios:
        assert campo in CAMPOS_ESPECIFICACAO


# ---------------------------------------------------------------- chave ausente


@pytest.mark.parametrize(
    "chave",
    [
        "versao",
        "produtos",
        "produtos.folder_a4.pecas_por_folha",
        "papeis.couche_150.tipo",
        "papeis.couche_150.gramatura",
        "papeis.offset_90.preco_folha",
        "acabamentos.furo.maquina",
        "impressao.custo_por_folha",
        "acabamentos.dobra.custo_fixo",
        "comercial.margem_pct",
        "obrigatorios",
        "llm.fornecedor",
        "llm.modelo",
    ],
)
def test_chave_ausente_nomeia_chave_e_arquivo(dados, gravar, chave):
    _apagar(dados, chave)
    arquivo = gravar(dados)
    mensagem = _erro(arquivo)
    assert f"'{chave}'" in mensagem
    assert "chave obrigatoria ausente" in mensagem
    assert str(arquivo) in mensagem


def test_chave_desconhecida_e_recusada(dados, gravar):
    dados["papeis"]["couche_150"]["preco_folah"] = Decimal("0.42")
    mensagem = _erro(gravar(dados))
    assert "'papeis.couche_150.preco_folah'" in mensagem
    assert "chave desconhecida" in mensagem


# ---------------------------------------------------------------- tipos


@pytest.mark.parametrize(
    "chave",
    [
        "produtos.folder_a4.pecas_por_folha",
        "impressao.cores_max_por_lado",
        "papeis.couche_150.preco_folha",
        "papeis.couche_150.gramatura",
        "acabamentos.dobra.custo_fixo",
    ],
)
def test_booleano_onde_se_espera_numero_e_recusado(dados, gravar, chave):
    _definir(dados, chave, True)
    mensagem = _erro(gravar(dados))
    assert f"'{chave}'" in mensagem


@pytest.mark.parametrize(
    "chave, valor",
    [
        ("produtos.folder_a4.pecas_por_folha", "2"),
        ("produtos.folder_a4.pecas_por_folha", Decimal("2.5")),
        ("papeis.couche_150.preco_folha", "0.42"),
        ("impressao.cores_max_por_lado", "4"),
        ("versao", Decimal("2026.11")),
        ("papeis.couche_150.tipo", 1),
        ("papeis.couche_150.gramatura", "150"),
        ("papeis.couche_150.gramatura", "150g"),
        ("papeis.couche_150.gramatura", Decimal("150.5")),
        ("papeis.couche_150.gramatura", Decimal("150.0")),
        ("acabamentos.dobra.maquina", 1),
    ],
)
def test_tipo_errado_e_recusado(dados, gravar, chave, valor):
    _definir(dados, chave, valor)
    assert f"'{chave}'" in _erro(gravar(dados))


@pytest.mark.parametrize(
    "chave, valor",
    [
        ("produtos.folder_a4.pecas_por_folha", 0),
        ("produtos.folder_a4.pecas_por_folha", -1),
        ("impressao.cores_max_por_lado", 0),
        ("papeis.couche_150.gramatura", 0),
        ("papeis.couche_150.gramatura", -150),
        ("papeis.couche_150.preco_folha", Decimal("-0.01")),
        ("acabamentos.dobra.custo_fixo", Decimal("-1")),
        ("comercial.margem_pct", Decimal("-5")),
        ("comercial.custo_minimo_pedido", Decimal("-180")),
    ],
)
def test_valor_fora_da_faixa_e_recusado(dados, gravar, chave, valor):
    _definir(dados, chave, valor)
    assert f"'{chave}'" in _erro(gravar(dados))


@pytest.mark.parametrize(
    "chave", ["versao", "papeis.couche_150.tipo", "acabamentos.furo.maquina", "llm.modelo"]
)
def test_texto_vazio_e_recusado(dados, gravar, chave):
    _definir(dados, chave, "")
    assert f"'{chave}'" in _erro(gravar(dados))


def test_numero_infinito_e_recusado(dados, gravar):
    texto = CAMINHO_PADRAO.read_text(encoding="utf-8").replace(
        "preco_folha: 0.42", "preco_folha: .inf"
    )
    mensagem = _erro(gravar(texto))
    assert "numero invalido" in mensagem


# ---------------------------------------------------------------- secoes vazias


@pytest.mark.parametrize("secao", ["produtos", "papeis", "acabamentos"])
def test_secao_vazia_e_recusada(dados, gravar, secao):
    dados[secao] = {}
    assert f"'{secao}'" in _erro(gravar(dados))


# ---------------------------------------------------------------- obrigatorios


def test_obrigatorio_fora_do_esquema_e_recusado(dados, gravar):
    dados["obrigatorios"] = ["produto", "gramatura"]
    mensagem = _erro(gravar(dados))
    assert "'obrigatorios'" in mensagem
    assert "gramatura" in mensagem


def test_obrigatorio_repetido_e_recusado(dados, gravar):
    dados["obrigatorios"] = ["produto", "papel", "papel"]
    mensagem = _erro(gravar(dados))
    assert "repetido" in mensagem


def test_obrigatorios_vazio_e_recusado(dados, gravar):
    dados["obrigatorios"] = []
    assert "'obrigatorios'" in _erro(gravar(dados))


# ---------------------------------------------------------------- fornecedor


def test_fornecedor_desconhecido_e_recusado(dados, gravar):
    dados["llm"]["fornecedor"] = "mistral"
    assert "'llm.fornecedor'" in _erro(gravar(dados))


@pytest.mark.parametrize("fornecedor", ["gemini", "claude", "openai", "falso"])
def test_fornecedores_conhecidos_sao_aceitos(dados, gravar, fornecedor):
    dados["llm"]["fornecedor"] = fornecedor
    assert carregar_tabela(gravar(dados)).llm.fornecedor == fornecedor


# ---------------------------------------------------------------- chave duplicada


def _linha_de(texto, trecho, ocorrencia=1):
    """Numero (1-based) da linha da n-esima ocorrencia de trecho no texto."""
    achadas = [n for n, linha in enumerate(texto.splitlines(), 1) if trecho in linha]
    return achadas[ocorrencia - 1]


def test_pyyaml_puro_aceita_duplicata_em_silencio():
    # Motivo da verificacao propria: o SafeLoader fica com o ultimo valor sem avisar.
    assert yaml.safe_load("a: 1\na: 2\n") == {"a": 2}


def test_dois_couche_150_e_recusado(gravar):
    original = CAMINHO_PADRAO.read_text(encoding="utf-8")
    linha_couche = next(l for l in original.splitlines() if l.startswith("  couche_150:"))
    texto = original.replace(linha_couche, linha_couche + "\n" + linha_couche)
    arquivo = gravar(texto)

    mensagem = _erro(arquivo)

    primeira = _linha_de(texto, "couche_150:", 1)
    segunda = _linha_de(texto, "couche_150:", 2)
    assert "chave duplicada 'papeis.couche_150'" in mensagem
    assert f"na linha {segunda}" in mensagem
    assert f"ja declarada na linha {primeira}" in mensagem
    assert str(arquivo) in mensagem


def test_duplicata_com_valores_diferentes_tambem_e_recusada(gravar):
    original = CAMINHO_PADRAO.read_text(encoding="utf-8")
    texto = original.replace(
        "  couche_250:",
        '  couche_150: { nome: "Outro", tipo: "couche", gramatura: 150, preco_folha: 0.10 }\n'
        "  couche_250:",
    )
    assert "chave duplicada 'papeis.couche_150'" in _erro(gravar(texto))


def test_duplicata_na_raiz_e_recusada(gravar):
    texto = CAMINHO_PADRAO.read_text(encoding="utf-8") + '\nversao: "2027.01"\n'
    mensagem = _erro(gravar(texto))
    assert "chave duplicada 'versao'" in mensagem
    assert f"na linha {_linha_de(texto, 'versao:', 2)}" in mensagem
    assert "ja declarada na linha 1" in mensagem


def test_duplicata_dentro_de_um_papel_e_recusada(gravar):
    texto = CAMINHO_PADRAO.read_text(encoding="utf-8").replace(
        "preco_folha: 0.42 }", "preco_folha: 0.42, preco_folha: 0.10 }"
    )
    mensagem = _erro(gravar(texto))
    linha = _linha_de(texto, "couche_150:")
    assert "chave duplicada 'papeis.couche_150.preco_folha'" in mensagem
    assert f"na linha {linha} (ja declarada na linha {linha})" in mensagem


def test_duplicata_em_bloco_aninhado_e_recusada(gravar):
    texto = CAMINHO_PADRAO.read_text(encoding="utf-8").replace(
        "  custo_por_folha: 0.038\n",
        "  custo_por_folha: 0.038\n  custo_por_folha: 0.050\n",
    )
    mensagem = _erro(gravar(texto))
    assert "chave duplicada 'impressao.custo_por_folha'" in mensagem
    assert f"na linha {_linha_de(texto, 'custo_por_folha:', 2)}" in mensagem
    assert f"ja declarada na linha {_linha_de(texto, 'custo_por_folha:', 1)}" in mensagem


def test_mesma_chave_em_mapas_diferentes_e_permitida(gravar):
    # "nome" e "preco_folha" se repetem entre papeis e acabamentos: isso nao e duplicata.
    assert carregar_tabela(gravar(CAMINHO_PADRAO.read_text(encoding="utf-8")))


def test_duplicata_dentro_de_lista_mostra_indice(gravar):
    mensagem = _erro(gravar("lista:\n  - a: 1\n    a: 2\n"))
    assert "chave duplicada 'lista.0.a' na linha 3 (ja declarada na linha 2)" in mensagem


# ---------------------------------------------------------------- ancora, alias, merge


def test_ancora_e_recusada(gravar):
    texto = CAMINHO_PADRAO.read_text(encoding="utf-8").replace(
        "  couche_150: {", "  couche_150: &papel_base {"
    )
    arquivo = gravar(texto)
    mensagem = _erro(arquivo)
    assert f"ancora '&papel_base' na linha {_linha_de(texto, '&papel_base')}" in mensagem
    assert "nao e permitida" in mensagem
    assert str(arquivo) in mensagem


def test_ancora_em_escalar_e_recusada(gravar):
    assert "ancora '&v' na linha 1" in _erro(gravar('versao: &v "2026.11"\n'))


def test_alias_e_recusado(gravar):
    # Alias sem ancora: sem a verificacao propria o PyYAML daria "undefined alias".
    mensagem = _erro(gravar("versao: *v\n"))
    assert "alias '*v' na linha 1" in mensagem
    assert "nao e permitido" in mensagem


def test_ancora_com_alias_e_recusada_na_ancora(gravar):
    assert "ancora '&x' na linha 1" in _erro(gravar("a: &x 1\nb: *x\n"))


def test_merge_key_e_recusada(gravar):
    texto = CAMINHO_PADRAO.read_text(encoding="utf-8").replace(
        "  couche_250: {", "  couche_250: { <<: {}, "
    )
    mensagem = _erro(gravar(texto))
    assert f"merge key '<<' em 'papeis.couche_250.<<' na linha {_linha_de(texto, '<<')}" in mensagem
    assert "nao e permitida" in mensagem


def test_merge_key_em_bloco_e_recusada(gravar):
    mensagem = _erro(gravar("impressao:\n  <<: {cores_max_por_lado: 4}\n"))
    assert "merge key '<<' em 'impressao.<<' na linha 2" in mensagem


def test_chave_texto_entre_aspas_nao_e_merge(gravar):
    # "<<" entre aspas e chave comum: cai no esquema (chave desconhecida), nao na regra de merge.
    mensagem = _erro(gravar('"<<": 1\n'))
    assert "merge key" not in mensagem
    assert "chave desconhecida" in mensagem


def test_chave_nao_hashavel_ainda_vira_erro_de_yaml(gravar):
    mensagem = _erro(gravar("? [a, b]\n: 1\n"))
    assert "YAML malformado" in mensagem


# ---------------------------------------------------------------- arquivo


def test_arquivo_inexistente(tmp_path):
    arquivo = tmp_path / "nao_existe.yaml"
    assert str(arquivo) in _erro(arquivo)


def test_yaml_malformado(gravar):
    arquivo = gravar("versao: [sem fechar\n")
    mensagem = _erro(arquivo)
    assert "YAML malformado" in mensagem
    assert str(arquivo) in mensagem


def test_raiz_que_nao_e_mapa(gravar):
    assert "raiz" in _erro(gravar("- um\n- dois\n"))


# ---------------------------------------------------------------- linha de comando


def test_main_imprime_tabela_e_retorna_zero(capsys):
    assert main([]) == 0
    saida = capsys.readouterr().out
    assert "2026.11" in saida
    assert "couche_150" in saida
    assert "0.42" in saida


def test_main_mostra_tipo_gramatura_e_maquina(capsys):
    main([])
    saida = capsys.readouterr().out
    assert "couche_150: Couche 150g [tipo couche, gramatura 150 g/m2]" in saida
    assert "offset_90: Offset 90g [tipo offset, gramatura 90 g/m2]" in saida
    assert "hot_stamping: Hot stamping [maquina Hot stamping]" in saida
    assert "verniz_uv_localizado: Verniz UV localizado [maquina Envernizadora UV]" in saida


def test_main_plural_de_pecas_por_folha(capsys):
    main([])
    saida = capsys.readouterr().out
    assert "cartaz_a3: Cartaz A3 (1 peca/folha)" in saida
    assert "folder_a4: Folder A4 (2 pecas/folha)" in saida
    assert "cartao_visita: Cartao de visita (24 pecas/folha)" in saida
    assert "1 pecas/folha" not in saida


def test_main_com_chave_apagada_retorna_dois(dados, gravar, capsys):
    _apagar(dados, "papeis.couche_150.tipo")
    arquivo = gravar(dados)
    assert main([str(arquivo)]) == 2
    erro = capsys.readouterr().err
    assert "'papeis.couche_150.tipo'" in erro
    assert str(arquivo) in erro


def test_python_m_sai_com_codigo_dois(dados, gravar):
    _apagar(dados, "produtos.folder_a4.pecas_por_folha")
    arquivo = gravar(dados)
    resultado = subprocess.run(
        [sys.executable, "-m", "nucleo.tabela", str(arquivo)],
        cwd=RAIZ,
        capture_output=True,
        text=True,
    )
    assert resultado.returncode == 2
    assert "'produtos.folder_a4.pecas_por_folha'" in resultado.stderr
    assert str(arquivo) in resultado.stderr


# ---------------------------------------------------------------- termos


def test_termos_da_tabela_real():
    t = carregar_tabela()
    assert t.acabamentos["laminacao_fosca"].termos == ["fosca"]
    assert t.acabamentos["dobra"].termos is None
    assert t.papeis["couche_150"].termos is None
    assert t.produtos["folder_a4"].termos is None


@pytest.mark.parametrize(
    "secao, item",
    [("produtos", "folder_a4"), ("papeis", "couche_150"), ("acabamentos", "dobra")],
)
def test_termos_aceito_em_produto_papel_e_acabamento(dados, gravar, secao, item):
    dados[secao][item]["termos"] = ["a", "b"]
    t = carregar_tabela(gravar(dados))
    assert getattr(t, secao)[item].termos == ["a", "b"]


@pytest.mark.parametrize(
    "valor",
    [[], [""], ["   "], "fosca", [1], ["fosca", None], True],
    ids=["lista-vazia", "texto-vazio", "so-espacos", "texto-solto", "numero", "nulo", "booleano"],
)
def test_termos_invalido_e_recusado(dados, gravar, valor):
    dados["acabamentos"]["laminacao_fosca"]["termos"] = valor
    assert "'acabamentos.laminacao_fosca.termos" in _erro(gravar(dados))


def test_main_mostra_termos(capsys):
    main([])
    saida = capsys.readouterr().out
    assert "laminacao_fosca: Laminacao fosca [maquina Laminadora; termos: fosca]" in saida
