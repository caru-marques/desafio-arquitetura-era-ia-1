# 0007. Aceitar apenas OpenAI e Anthropic e limitar o gasto mensal com IA

- Status: aceita
- Data: 2026-12-15
- Nível: corporativa

## Contexto

O nível corporativo decide **quais problemas** a empresa resolve com IA e, para
isso, **quais providers** estão autorizados e **quanto** a empresa aceita gastar.
Sem essa política, cada equipe poderia adicionar providers ou consumir sem
teto — o que derruba a governança exigida pelo requisito 5 e deixa sem base as
decisões de solução (fallback técnico, orçamentos) registradas nos ADRs 0001 e
0002.

O repositório simula exatamente dois providers (`openai` e `anthropic`), cada um
com um modelo `large` e um `mini`, com preços declarados no
`provider-fake/README.md` (US$/1M tokens):

| Modelo | Entrada | Saída |
|---|---|---|
| `gpt-fake-large` | 2,50 | 10,00 |
| `claude-fake-large` | 3,00 | 15,00 |
| `gpt-fake-mini` | 0,15 | 0,60 |
| `claude-fake-mini` | 0,80 | 4,00 |

## Opções consideradas

1. **Sem política** — cada equipe escolhe provider e gasta sem teto.
   Rejeitada: perde-se o teto de gasto e a lista de providers autorizados, e o
   requisito 5 (governança) não fica ancorado numa decisão corporativa.
2. **Um único provider.** Rejeitada: ponto único de falha; o fallback técnico
   (ADR 0002) exige um segundo provider equivalente para sobreviver à queda de
   um `large`.
3. **Dois providers aceitos (OpenAI e Anthropic) + teto mensal de US$ 100 por
   projeto.** Escolhida.

## Decisão

- **Providers aceitos:** somente **OpenAI** e **Anthropic** (os dois simulados
  pelo `provider-fake`). Nenhum outro provider pode ser usado pelo helpdesk.
- **Teto mensal de gasto com IA:** **US$ 100 por mês por projeto/equipe**.
- **Aplicação:** o teto é materializado pelos orçamentos do gateway
  (`max_budget` + `budget_duration`), segundo o mecanismo do ADR 0001 — a
  requisição que estouraria o teto é recusada pelo gateway **antes** de chegar
  ao provider.

## Consequências

- O fallback técnico (ADR 0002) opera dentro dos dois providers aceitos, sem
  precisar de um terceiro; a lista fechada mantém as decisões de solução
  coerentes com a política corporativa.
- O teto vira uma restrição de solução: novas capacidades e features precisam
  caber no orçamento, e o rastreio de gasto do gateway (ADR 0001) torna o teto
  verificável.
- Mudar a lista de providers ou o valor do teto é decisão do fórum corporativo,
  não do time do helpdesk — fica registrado aqui como o único lugar que autoriza
  essa mudança.

## Evidência

- Os dois providers aceitos são exatamente os dois que têm `api_base`/`api_key`
  em `gateway/config.yaml`; não há configuração para nenhum outro provider.
- O mecanismo de teto é o do ADR 0001: uma chave com `max_budget` esgotado
  devolve `429` sem nova entrada em `/admin/calls` (demonstrado pela chave
  `demo-budget`).
- Os preços que balizam o teto vêm da tabela de Modelos do
  `provider-fake/README.md` (reproduzida no Contexto).
