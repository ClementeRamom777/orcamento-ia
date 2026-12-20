"""Avaliacao do extrator e da classificacao com as frases de avaliacao/frases.yaml.

Uso: python -m avaliacao.rodar [--modelo NOME] [--tabela caminho] [--frases caminho] [--saida pasta]

Mede `extraido`, `status`, `faltando` e `preco` pelas regras do topo do frases.yaml.
Frase com `avaliar: false` (e um `motivo`) e rodada e aparece no relatorio, fora do placar.
Grava um JSON por execucao em avaliacao/resultados/ e imprime o resumo.
"""

import argparse
import json
import sys
import time
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable

import yaml

from ia.cliente import ClienteLLM, ErroLLM, criar_cliente
from ia.extracao import extrair
from nucleo.calculo import ErroCalculo, calcular
from nucleo.lacunas import classificar
from nucleo.modelos import Especificacao
from nucleo.tabela import CAMINHO_PADRAO, ErroTabela, Tabela, carregar_tabela

PASTA = Path(__file__).resolve().parent
CAMINHO_FRASES = PASTA / "frases.yaml"
PASTA_RESULTADOS = PASTA / "resultados"
PAUSA_S = 5.0  # entre chamadas: a cota gratuita e de 15 por minuto
CAMPOS = ("produto", "tiragem", "papel", "cores", "acabamentos")
NAO_AVALIADO = "nao avaliado"


class ErroFrases(Exception):
    """Arquivo de frases ausente ou fora do formato."""


# ---------------------------------------------------------------- frases


def carregar_frases(caminho: Path | str = CAMINHO_FRASES) -> list[dict]:
    caminho = Path(caminho)
    try:
        dados = yaml.safe_load(caminho.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as erro:
        raise ErroFrases(f"Nao consegui ler {caminho}: {erro}") from erro
    frases = dados.get("frases") if isinstance(dados, dict) else None
    if not isinstance(frases, list) or not frases:
        raise ErroFrases(f"{caminho}: esperada a chave 'frases' com uma lista nao vazia")
    for i, f in enumerate(frases):
        if not isinstance(f, dict) or not {"id", "texto"} <= f.keys():
            raise ErroFrases(f"{caminho}: frase na posicao {i} precisa de id e texto")
        if not _no_placar(f, caminho):
            continue
        if not isinstance(f.get("esperado"), dict):
            raise ErroFrases(f"{caminho}: frase {f['id']} precisa de esperado")
        desconhecidos = set(f["esperado"].get("extraido") or {}) - set(CAMPOS)
        if desconhecidos:
            raise ErroFrases(
                f"{caminho}: frase {f['id']} com campo(s) desconhecido(s) em extraido: "
                f"{sorted(desconhecidos)}"
            )
        if "preco" in f["esperado"]:
            _preco_esperado(f["esperado"]["preco"], caminho, f["id"])
    return frases


def _no_placar(f: dict, caminho) -> bool:
    """`avaliar: false` tira a frase do placar e exige um `motivo` em texto.
    A frase continua sendo rodada e aparece no relatorio."""
    avaliar = f.get("avaliar", True)
    if not isinstance(avaliar, bool):
        raise ErroFrases(
            f"{caminho}: frase {f['id']}: avaliar precisa ser true ou false, recebido {avaliar!r}"
        )
    motivo = f.get("motivo")
    if avaliar:
        if motivo is not None:
            raise ErroFrases(f"{caminho}: frase {f['id']}: motivo so vale com avaliar: false")
        return True
    if not isinstance(motivo, str) or not motivo.strip():
        raise ErroFrases(
            f"{caminho}: frase {f['id']}: avaliar: false precisa de um motivo em texto"
        )
    if "esperado" in f:
        raise ErroFrases(
            f"{caminho}: frase {f['id']}: frase fora do placar nao leva esperado"
        )
    return False


def _preco_esperado(texto, caminho, id_frase) -> Decimal:
    # Texto, nunca numero do YAML: 1128.19 sem aspas viraria float.
    if not isinstance(texto, str):
        raise ErroFrases(
            f"{caminho}: frase {id_frase}: preco precisa ser texto entre aspas "
            f"(ex.: \"1128.19\"), recebido {texto!r}"
        )
    try:
        valor = Decimal(texto.strip())
    except InvalidOperation:
        valor = None
    if valor is None or not valor.is_finite():
        raise ErroFrases(f"{caminho}: frase {id_frase}: preco {texto!r} nao e numero")
    return valor


# ---------------------------------------------------------------- comparacao


def resumir(e: Especificacao) -> dict:
    """Especificacao validada no formato de `extraido` do frases.yaml."""
    return {
        "produto": e.produto.valor,
        "tiragem": e.tiragem.valor,
        "papel": e.papel.valor,
        "cores": e.cores.valor.model_dump() if e.cores.valor else None,
        "acabamentos": [a.valor for a in e.acabamentos if a.valor is not None],
    }


def _pares(faltando: list[dict]) -> list[list[str]]:
    return [list(p) for p in sorted({(f["campo"], f["tipo"]) for f in faltando})]


def comparar(
    esperado: dict,
    obtido: dict | None,
    lacunas: dict | None = None,
    preco: Decimal | None = None,
) -> dict:
    """Regras do topo do frases.yaml: campos listados em extraido com o valor exato,
    status igual, faltando como conjunto de pares (campo, tipo) e preco total igual,
    comparado como Decimal. O que o esperado nao traz fica como "nao avaliado"."""
    campos = {}
    for campo, valor_esperado in (esperado.get("extraido") or {}).items():
        valor_obtido = None if obtido is None else obtido[campo]
        if campo == "acabamentos":
            acertou = valor_obtido is not None and sorted(valor_obtido) == sorted(valor_esperado)
        else:
            acertou = valor_obtido == valor_esperado
        campos[campo] = {"esperado": valor_esperado, "obtido": valor_obtido, "acertou": acertou}

    status = NAO_AVALIADO
    if "status" in esperado:
        obtido_status = None if lacunas is None else lacunas["status"]
        status = {
            "esperado": esperado["status"],
            "obtido": obtido_status,
            "acertou": obtido_status == esperado["status"],
        }

    faltando = NAO_AVALIADO
    if "faltando" in esperado:
        esperado_pares = _pares(esperado["faltando"] or [])
        obtido_pares = None if lacunas is None else _pares(lacunas["faltando"])
        faltando = {
            "esperado": esperado_pares,
            "obtido": obtido_pares,
            "acertou": obtido_pares == esperado_pares,
        }

    comp_preco = NAO_AVALIADO
    if "preco" in esperado:
        esperado_preco = Decimal(esperado["preco"].strip())
        comp_preco = {
            "esperado": format(esperado_preco, "f"),
            "obtido": None if preco is None else format(preco, "f"),
            "acertou": preco is not None and preco == esperado_preco,
        }

    avaliados = [c["acertou"] for c in campos.values()]
    avaliados += [
        x["acertou"] for x in (status, faltando, comp_preco) if x != NAO_AVALIADO
    ]
    return {
        "campos": campos,
        "status": status,
        "faltando": faltando,
        "preco": comp_preco,
        "acertou_tudo": all(avaliados),
    }


# ---------------------------------------------------------------- execucao


def _orcamento_json(orcamento) -> dict:
    """Valores do orcamento como texto (Decimal nao vira float) e a memoria impressa."""
    return {
        "custos": {k: format(v, "f") for k, v in orcamento.custos.model_dump().items()},
        "custo_total": format(orcamento.custo_total, "f"),
        "preco": format(orcamento.preco, "f"),
        "preco_unitario": format(orcamento.preco_unitario, "f"),
        "minimo_aplicado": orcamento.minimo_aplicado,
        "memoria": orcamento.memoria_texto(),
    }


def avaliar(
    frases: list[dict],
    tabela: Tabela,
    cliente: ClienteLLM,
    dormir: Callable[[float], None] | None = None,
) -> dict:
    dormir = dormir or time.sleep
    resultados = []
    for i, frase in enumerate(frases):
        if i > 0:
            dormir(PAUSA_S)
        no_placar = frase.get("avaliar", True)
        esperado = frase.get("esperado") or {}
        registro = {"id": frase["id"], "texto": frase["texto"], "avaliar": no_placar}
        if not no_placar:
            registro["motivo"] = frase["motivo"]
        preco_obtido = None
        try:
            r = extrair(frase["texto"], tabela, cliente)
        except ErroLLM as erro:
            registro.update(
                erro=str(erro),
                resposta_bruta=None,
                descartes=[],
                extraido=None,
                lacunas=None,
                orcamento=None,
                erro_calculo=None,
            )
        else:
            lacunas = classificar(r.especificacao, r.descartes, tabela)
            # Orcamento so quando a frase chega a orcado e o esperado traz preco.
            orcamento, erro_calculo = None, None
            if lacunas.status == "orcado" and "preco" in esperado:
                try:
                    orcamento = calcular(r.especificacao, tabela)
                except ErroCalculo as erro:
                    erro_calculo = str(erro)
            registro.update(
                erro=None,
                resposta_bruta=r.resposta_bruta,
                especificacao=r.especificacao.model_dump(),
                descartes=[d.model_dump(mode="json") for d in r.descartes],
                extraido=resumir(r.especificacao),
                lacunas=lacunas.model_dump(mode="json"),
                orcamento=None if orcamento is None else _orcamento_json(orcamento),
                erro_calculo=erro_calculo,
            )
            preco_obtido = None if orcamento is None else orcamento.preco
        registro["comparacao"] = (
            comparar(esperado, registro["extraido"], registro["lacunas"], preco_obtido)
            if no_placar
            else None
        )
        resultados.append(registro)

    # O placar conta so as frases avaliadas; as de avaliar: false ficam no relatorio.
    placar = [r for r in resultados if r["avaliar"]]

    def _contar(chave):
        avaliados = [r["comparacao"][chave] for r in placar]
        avaliados = [a for a in avaliados if a != NAO_AVALIADO]
        return sum(a["acertou"] for a in avaliados), len(avaliados)

    status_certos, status_total = _contar("status")
    faltando_certos, faltando_total = _contar("faltando")
    preco_certos, preco_total = _contar("preco")
    campos_total = sum(len(r["comparacao"]["campos"]) for r in placar)
    campos_certos = sum(
        c["acertou"] for r in placar for c in r["comparacao"]["campos"].values()
    )
    return {
        "placar": {
            "frases": len(placar),
            "frases_fora_do_placar": len(resultados) - len(placar),
            "frases_todas_certas": sum(r["comparacao"]["acertou_tudo"] for r in placar),
            "campos_avaliados": campos_total,
            "campos_certos": campos_certos,
            "status_avaliados": status_total,
            "status_certos": status_certos,
            "faltando_avaliados": faltando_total,
            "faltando_certos": faltando_certos,
            "preco_avaliados": preco_total,
            "preco_certos": preco_certos,
            "frases_com_erro": sum(r["erro"] is not None for r in placar),
        },
        "frases": resultados,
    }


def _imprimir(relatorio: dict) -> None:
    print(f"Modelo: {relatorio['modelo']}  |  tabela {relatorio['versao_tabela']}")
    for r in relatorio["frases"]:
        comp = r["comparacao"]
        if comp is None:
            marca = "FORA "
        else:
            marca = "OK   " if comp["acertou_tudo"] else "FALHA"
        print(f"\n[{marca}] frase {r['id']}: {r['texto'][:70]}")
        if comp is None:
            print(f"    fora do placar: {r['motivo']}")
        if r["erro"]:
            print(f"    erro: {r['erro']}")
        if r.get("erro_calculo"):
            print(f"    erro no calculo: {r['erro_calculo']}")
        if comp is None:
            if r["extraido"] is not None:
                print(f"    extraido: {r['extraido']!r}")
                print(f"    status: {r['lacunas']['status']}")
        else:
            for campo, c in comp["campos"].items():
                sinal = "ok" if c["acertou"] else "XX"
                print(f"    {sinal} {campo}: esperado {c['esperado']!r}, obtido {c['obtido']!r}")
            for chave in ("status", "faltando", "preco"):
                c = comp[chave]
                if c == NAO_AVALIADO:
                    print(f"    -- {chave}: {NAO_AVALIADO}")
                    continue
                sinal = "ok" if c["acertou"] else "XX"
                print(f"    {sinal} {chave}: esperado {c['esperado']!r}, obtido {c['obtido']!r}")
        for d in r["descartes"]:
            print(
                f"    descarte: {d['campo']} {d['motivo']} "
                f"(modelo: {d['valor_modelo']!r}, origem {d['origem']!r})"
            )
        if r["lacunas"] and r["lacunas"]["pergunta"]:
            for linha in r["lacunas"]["pergunta"].splitlines():
                print(f"    pergunta> {linha}")
    p = relatorio["placar"]
    print(
        f"\nPlacar: {p['frases_todas_certas']}/{p['frases']} frases todas certas; "
        f"extraido {p['campos_certos']}/{p['campos_avaliados']} campos; "
        f"status {p['status_certos']}/{p['status_avaliados']}; "
        f"faltando {p['faltando_certos']}/{p['faltando_avaliados']}; "
        f"preco {p['preco_certos']}/{p['preco_avaliados']}; "
        f"{p['frases_com_erro']} frase(s) com erro; "
        f"{p['frases_fora_do_placar']} frase(s) fora do placar."
    )


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m avaliacao.rodar")
    parser.add_argument("--modelo", help="troca o modelo so nesta execucao")
    parser.add_argument("--tabela", default=str(CAMINHO_PADRAO))
    parser.add_argument("--frases", default=str(CAMINHO_FRASES))
    parser.add_argument("--saida", default=str(PASTA_RESULTADOS))
    args = parser.parse_args(argv)

    try:
        tabela = carregar_tabela(args.tabela)
        frases = carregar_frases(args.frases)
        config = tabela.llm
        if args.modelo:
            config = config.model_copy(update={"modelo": args.modelo})
        cliente = criar_cliente(config)
    except (ErroTabela, ErroFrases, ErroLLM) as erro:
        print(erro, file=sys.stderr)
        return 2

    inicio = datetime.now()
    relatorio = {
        "data": inicio.isoformat(timespec="seconds"),
        "fornecedor": cliente.fornecedor,
        "modelo": cliente.modelo,
        "versao_tabela": tabela.versao,
        **avaliar(frases, tabela, cliente),
    }

    pasta = Path(args.saida)
    pasta.mkdir(parents=True, exist_ok=True)
    nome_modelo = "".join(c if c.isalnum() or c in "-." else "_" for c in cliente.modelo)
    arquivo = pasta / f"{inicio:%Y-%m-%d_%H%M%S}_{nome_modelo}.json"
    arquivo.write_text(json.dumps(relatorio, ensure_ascii=False, indent=2), encoding="utf-8")

    _imprimir(relatorio)
    print(f"\nResultado gravado em {arquivo}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
