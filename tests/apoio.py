"""Apoio aos testes: monta a resposta bruta do modelo (origem em lista de trechos).

Para os testes ficarem legiveis, a origem pode ser escrita como texto ("x" vira ["x"])
ou None (vira []); uma lista e usada como esta.
"""

import json


def _trechos(origem):
    if origem is None:
        return []
    if isinstance(origem, str):
        return [origem]
    return origem


def _campo(campo: dict) -> dict:
    return {**campo, "origem": _trechos(campo.get("origem"))}


def bruto(campos: dict) -> dict:
    base = {
        "produto": {"valor": None, "origem": []},
        "tiragem": {"valor": None, "origem": []},
        "papel": {"valor": None, "tipo": None, "origem": []},
        "cores": {"valor": None, "origem": []},
        "acabamentos": [],
    }
    for nome, valor in campos.items():
        if nome == "acabamentos":
            base[nome] = [_campo(item) for item in valor]
        elif isinstance(valor, dict):
            base[nome] = _campo(valor)
        else:
            base[nome] = valor
    return base


def resposta_json(**campos) -> str:
    return json.dumps(bruto(campos))
