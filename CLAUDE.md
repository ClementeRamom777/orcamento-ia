# Regras do projeto para o Claude Code

A especificação completa está em `ESPECIFICACAO.md`. Leia antes de qualquer bloco. Ela é a fonte da verdade: se algo aqui ou no pedido contradizer a especificação, pare e pergunte.

## Como trabalhar

- Construa **um bloco por vez**, na ordem da seção 10. Não comece o próximo sem o meu "aprovado".
- Ao terminar um bloco, mostre como verificar o critério de aceite com os meus olhos (comando a rodar e o que deve aparecer).
- **Não execute git.** Nenhum `git add`, `commit`, `push` ou similar. Os commits são meus.
- Terminal: **PowerShell** no Windows. Comandos um por vez.
- Python 3.14, ambiente virtual em `.venv`.

## Regras de código

- **O modelo de linguagem nunca faz conta.** Toda aritmética é Python puro e testado.
- **Testes (`pytest`) usam sempre o cliente falso.** Nenhum teste chama LLM de verdade nem precisa de internet.
- A chave da API só existe no `.env`. Nunca escreva chave no código, em teste, em log ou em mensagem de erro. Crie `.env.exemplo` só com o nome da variável.
- Nome do modelo vem da configuração (`regras/tabela.yaml`), nunca fixo no código.
- Falha visível: erro diz o que falhou, onde e qual fornecedor. Nada de `except: pass`.
- **Não escreva comentário ou docstring afirmando comportamento que não foi testado.**
- Todo bug corrigido ganha um teste de regressão.
- Código e nomes em português, sem acentos nos identificadores.

## Antes de dizer que um bloco terminou

1. `pytest` passando, com a contagem de testes informada.
2. O critério de aceite do bloco demonstrado, não apenas afirmado.
3. Lista do que ficou de fora ou ficou incerto.
