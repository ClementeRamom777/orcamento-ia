# Placar da avaliação

Resultados registrados das rodadas com o fornecedor real. Só o Gemini foi testado.
Cada linha aponta para o JSON completo em `avaliacao/resultados/`.

## Prova (`frases_prova.yaml`)

O placar que vai para o README. As frases de prova nunca são usadas para ajustar o prompt.

| Data | Modelo | Tabela | Placar | Arquivo |
|---|---|---|---|---|
| 2026-12-20 | gemini-3.5-flash-lite | 2026.11 | **3/4** frases todas certas (frase 4 fora do placar) | `resultados/2026-12-20_200021_gemini-3.5-flash-lite.json` |

Detalhe da rodada de 2026-12-20: extraído 9/9 campos; status 4/4; faltando 3/4; preço 0/0
(nenhuma frase de prova chega a orçado); 0 frases com erro.

- **Frase 2 falhou.** Em "Cores 6 x 6", o modelo devolveu cores com valor null e a origem,
  em vez de 6 e 6. Sem os números, a validação do máximo não teve o que recusar e as cores
  viraram `ambiguo` em vez de `fora_do_catalogo`.
- **Frase 4, fora do placar** (dois produtos no mesmo pedido; o sistema orça um produto por
  pedido). Foi rodada mesmo assim: o modelo juntou "500 flyers … 50 cartões de visita" num
  produto só, que saiu como fora do catálogo.

Esta rodada usou o prompt que ainda dizia "máximo 4 por lado" no bloco de cores. Depois dela
essa menção saiu do prompt (o limite é validação do código). O 3/4 vale para o prompt de
antes da mudança; nenhuma rodada de prova foi feita com o prompt novo.

## Desenvolvimento (`frases.yaml`)

| Data | Modelo | Tabela | Placar | Arquivo |
|---|---|---|---|---|
| 2026-12-19 | gemini-3.5-flash-lite | 2026.11 | **9/10** frases todas certas | `resultados/2026-12-19_053300_gemini-3.5-flash-lite.json` |

Na rodada de 2026-12-19, a frase 5 falhou (o modelo devolveu o produto como null, com origem
"50 folders").

O resultado varia entre execuções. Veja o experimento da frase 3 em
`resultados/experimento_frase3/`: a tiragem foi extraída em 0 de 3 rodadas com a regra do
trecho compartilhado no prompt e em 2 de 3 sem ela.
