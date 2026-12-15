# 0006. Ler a métrica de acoplamento e declarar as exceções "estáveis por natureza"

- Status: aceita
- Data: 2026-12-15
- Nível: software

## Contexto

O requisito 3 fixa uma régua de acoplamento para medir `app/helpdesk/` antes e
depois da refatoração, com o **mesmo script** nas três medições. Por componente
(cada módulo `.py` da pasta, identificado pelo caminho com pontos, exceto
`__init__.py`), `metrics/measure.py` calcula:

- `Ca` — quantos componentes importam este;
- `Ce` — quantos componentes este importa;
- `I = Ce / (Ce + Ca)` (ou `0` quando ambos são zero) — instabilidade;
- `A` — classes abstratas (herdam `typing.Protocol` ou `abc.ABC`) ÷ total de
  classes do módulo (ou `0` sem classes) — abstração;
- `D = |A + I - 1|` — distância da Main Sequence.

A **zona de dor** é `A < 0,5`, `I < 0,5` e `D ≥ 0,5`: o módulo é concreto e
estável ao mesmo tempo — o perfil clássico de um "componente concreto que todo
mundo importa e ninguém pode mudar". A fórmula, porém, não distingue um módulo
que é concreto porque **tem comportamento que deveria estar atrás de uma
abstração** de um módulo que é concreto porque **é valor/configuração, sem
comportamento** (tipos de domínio, constantes). Sem uma leitura que declare esse
segundo caso, a métrica puniria módulos que não têm o que abstrair.

## Opções consideradas

1. **Ler a fórmula ao pé da letra** — qualquer módulo na zona de dor é
   "problemático". Rejeitada: obrigaria a inventar abstração em tipos de valor
   e constantes que legitimamente não têm comportamento, criando indireção sem
   benefício.
2. **Não fixar uma leitura** — usar a métrica "só como número". Rejeitada: a
   régua precisa ser idêntica nas três medições (requisito 3); sem exceções
   declaradas a comparação não é auditável.
3. **Usar a fórmula para mirar módulos concretos-e-estáveis *com
   comportamento*, e declarar exceção apenas para os estáveis por natureza.**
   Escolhida.

## Decisão

Regras de leitura:

1. Componente na zona de dor (`A < 0,5`, `I < 0,5`, `D ≥ 0,5`) **e com
   comportamento** é alvo de refatoração (reduzir `Ca`, inverter dependência ou
   aumentar `A`).
2. Só podem ser declaradas **exceções** os módulos estáveis por natureza —
   valor/configuração sem comportamento. O **componente que chama o gateway**
   (`gateway.py`) e os **componentes de feature** nunca são exceção: se caírem
   na zona de dor, é um problema real a corrigir.
3. A medição da `main` vale como a de `v2-decoupled` (a mudança de modo de
   execução é contrato HTTP em `main.py`, não altera o grafo de imports).

**Exceções declaradas** (estáveis por natureza, permanecem na zona de dor):

- **`config`** (`Ca=3, Ce=0, I=0, A=0, D=1,00`): módulo de constantes — URL e
  chave do gateway, timeout, caminho do arquivo de tickets, tamanho de lote e
  `max_tokens`. Não há comportamento a abstrair; `A=0` é consequência de não ter
  classes, não de ter comportamento concreto. (Na v1 ele concentrava também
  chaves/URLs/nomes físicos dos providers — `Ca=6`; a refatoração reduziu a
  `Ca=3` ao mover isso para o gateway.)
- **`schemas`** (`Ca=5, Ce=0, I=0, A=0, D=1,00`): tipos de valor de domínio
  (Pydantic), o contrato consumido por todos. Estáveis por natureza; nenhuma
  mudança necessária.

Fronteira (não é exceção, mas fica na borda): **`tickets`** (`Ca=1, Ce=1,
I=0,50, D=0,50`) — `I=0,50` não satisfaz `I < 0,5`, então está fora da zona de
dor; acesso a dados, inalterado.

## Consequências

- A comparação entre `v1-coupled`, `v2-decoupled` e `main` permanece válida:
  mesma régua, mesmo script, exceções explícitas e limitadas.
- A leitura fica objetiva e auditável: qualquer outro módulo que caia na zona de
  dor exige refatoração ou uma nova justificativa de "estável por natureza".
- O critério de pronto da refatoração (docs/refactoring-plan.md, seção 5) é
  verificado pelo mesmo script: `gateway` fora da zona de dor, nenhuma feature
  na zona de dor, só `config`/`schemas` como exceção.
- A medição da `main` reproduz a da `v2-decoupled`; não há CSV novo na prática
  (ver Evidência).

## Evidência

- `metrics/results/v1-coupled.csv`, `v2-decoupled.csv` e `main.csv` (e os três
  `.svg`). A `main.csv` é idêntica à `v2-decoupled.csv`.
- Reprodução: `python3 metrics/measure.py app/helpdesk main --package helpdesk`.
- Números que sustentam a leitura:

| component | v1 (i/a/d) | v2 & main (i/a/d) | Leitura |
|---|---|---|---|
| `llm` → `gateway` | 0,20/0,00/0,80 | 0,67/0,00/0,33 | o concreto-estável saiu da zona de dor |
| `interfaces` | — | 0,00/1,00/0,00 | abstração nova, na Main Sequence |
| `config` | 0,00/0,00/1,00 (`Ca=6`) | 0,00/0,00/1,00 (`Ca=3`) | exceção — estável por natureza |
| `schemas` | 0,00/0,00/1,00 | 0,00/0,00/1,00 | exceção — estável por natureza |
| features (`classification`, `extraction`, `suggestion`) | 0,75/0,00/0,25 | 0,67/0,00/0,33 | `Ce` caiu (deixaram de importar `config`) |
