"""Avaliacao do extrator com as frases de avaliacao/frases.yaml.

Uso: python -m avaliacao.rodar [--modelo NOME] [--tabela caminho] [--frases caminho] [--saida pasta]

Bloco 3: o placar mede so `extraido`. `status` e `faltando` dependem da classificacao
do Bloco 4 e aparecem como "nao avaliado".
Grava um JSON por execucao em avaliacao/resultados/ e imprime o resumo.
"""

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

import yaml

from ia.cliente import ClienteLLM, ErroLLM, criar_cliente
from ia.extracao import extrair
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
        if not isinstance(f, dict) or not {"id", "texto", "esperado"} <= f.keys():
            raise ErroFrases(f"{caminho}: frase na posicao {i} precisa de id, texto e esperado")
        desconhecidos = set(f["esperado"].get("extraido") or {}) - set(CAMPOS)
        if desconhecidos:
            raise ErroFrases(
                f"{caminho}: frase {f['id']} com campo(s) desconhecido(s) em extraido: "
                f"{sorted(desconhecidos)}"
            )
    return frases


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


def comparar(esperado: dict, obtido: dict | None) -> dict:
    """Compara so os campos listados em esperado.extraido (regra do topo do frases.yaml)."""
    campos = {}
    for campo, valor_esperado in (esperado.get("extraido") or {}).items():
        valor_obtido = None if obtido is None else obtido[campo]
        if campo == "acabamentos":
            acertou = valor_obtido is not None and sorted(valor_obtido) == sorted(valor_esperado)
        else:
            acertou = valor_obtido == valor_esperado
        campos[campo] = {"esperado": valor_esperado, "obtido": valor_obtido, "acertou": acertou}
    return {
        "campos": campos,
        "acertou_tudo": all(c["acertou"] for c in campos.values()),
        "status": NAO_AVALIADO,
        "faltando": NAO_AVALIADO,
    }


# ---------------------------------------------------------------- execucao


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
        registro = {"id": frase["id"], "texto": frase["texto"]}
        try:
            r = extrair(frase["texto"], tabela, cliente)
        except ErroLLM as erro:
            registro.update(erro=str(erro), resposta_bruta=None, descartes=[], extraido=None)
        else:
            registro.update(
                erro=None,
                resposta_bruta=r.resposta_bruta,
                especificacao=r.especificacao.model_dump(),
                descartes=[d.model_dump(mode="json") for d in r.descartes],
                extraido=resumir(r.especificacao),
            )
        registro["comparacao"] = comparar(frase["esperado"], registro["extraido"])
        resultados.append(registro)

    campos_total = sum(len(r["comparacao"]["campos"]) for r in resultados)
    campos_certos = sum(
        c["acertou"] for r in resultados for c in r["comparacao"]["campos"].values()
    )
    return {
        "placar": {
            "frases": len(resultados),
            "frases_com_extraido_todo_certo": sum(
                r["comparacao"]["acertou_tudo"] for r in resultados
            ),
            "campos_avaliados": campos_total,
            "campos_certos": campos_certos,
            "frases_com_erro": sum(r["erro"] is not None for r in resultados),
            "status": NAO_AVALIADO,
            "faltando": NAO_AVALIADO,
        },
        "frases": resultados,
    }


def _imprimir(relatorio: dict) -> None:
    print(f"Modelo: {relatorio['modelo']}  |  tabela {relatorio['versao_tabela']}")
    for r in relatorio["frases"]:
        comp = r["comparacao"]
        marca = "OK  " if comp["acertou_tudo"] else "FALHA"
        print(f"\n[{marca}] frase {r['id']}: {r['texto'][:70]}")
        if r["erro"]:
            print(f"    erro: {r['erro']}")
        for campo, c in comp["campos"].items():
            sinal = "ok" if c["acertou"] else "XX"
            print(f"    {sinal} {campo}: esperado {c['esperado']!r}, obtido {c['obtido']!r}")
        for d in r["descartes"]:
            print(f"    descarte: {d['campo']} {d['motivo']} (modelo: {d['valor_modelo']!r}, origem {d['origem']!r})")
    p = relatorio["placar"]
    print(
        f"\nPlacar: {p['frases_com_extraido_todo_certo']}/{p['frases']} frases com extraido "
        f"todo certo; {p['campos_certos']}/{p['campos_avaliados']} campos certos; "
        f"{p['frases_com_erro']} frase(s) com erro."
    )
    print("status e faltando: nao avaliado (Bloco 4).")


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
