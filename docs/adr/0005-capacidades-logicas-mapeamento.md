# 0005. Expor capacidades lógicas no gateway e mapeá-las a modelos físicos

- Status: aceita
- Data: 2026-12-15
- Nível: solução

## Contexto

Os requisitos 4 e 5 exigem que `app/` não conheça nomes físicos de modelo nem
chaves de provider: a aplicação pede uma **capacidade** (um nome lógico) e o
gateway decide qual modelo físico atende. Na `v1-coupled` o inverso acontecia —
`app/helpdesk/config.py` fixava `CLASSIFICATION_MODEL = "gpt-fake-large"` e
similares, o que amarrava troca de modelo a código + rebuild (dor 4).

As quatro features têm contratos e consumidores diferentes (tabela "O contrato
do helpdesk" do README), e por isso já há duas decisões **feature a feature**
que dependem de existir uma capacidade por feature:

- o **fallback com modelo fraco** (ADR 0002): F1/F2/F3 aceitam `mini`, a F4
  **falha explicitamente** porque o `mini` erra o número do pedido;
- o **modo de execução** (ADR 0003): F1/F4 síncronas, F2 streaming, F3
  assíncrona.

O `provider-fake` expõe dois providers (`openai`, `anthropic`), cada um com um
modelo `large` e um `mini`. Os dois `large` são equivalentes entre si (mesma
saída); os `mini` são mais baratos e rápidos, porém piores — e, na tarefa
`extract`, produzem número de pedido trocado (evidência no ADR 0002).

## Opções consideradas

1. **Expor nomes físicos de modelo ao `app` (como na v1).** Rejeitada: mantém a
   dor 4 e viola o requisito de que `app/` não conhece modelos físicos nem
   chaves.
2. **Uma única capacidade genérica (ex.: `completion`) para as quatro
   features.** Rejeitada: apagaria a distinção por feature de que dependem o
   fallback fraco (F4 sem `mini`) e a escolha de primário — o gateway não teria
   como aplicar políticas diferentes por feature com um só nome.
3. **Uma capacidade lógica por feature, mapeada no gateway a um `large`
   primário + destinos de fallback.** Escolhida: é a granularidade mínima que
   sustenta as decisões por feature dos ADRs 0002 e 0003, mantendo `app/` sem
   nenhum nome físico.

## Decisão

Definir **quatro capacidades lógicas**, uma por feature, e mapeá-las **só** na
configuração do gateway (`gateway/config.yaml`). O `app/` passa o nome lógico
como `model` da chamada (ver `app/helpdesk/gateway.py`).

| Capacidade lógica | Feature | Tarefa (`TASK:`) | Primário | Fallback técnico | Fallback fraco |
|---|---|---|---|---|---|
| `classification` | F1 `/tickets/classification` | `classify` | `openai/gpt-fake-large` | `claude-fake-large` | `claude-fake-mini` |
| `extraction` | F4 `/tickets/extraction` | `extract` | `openai/gpt-fake-large` | `claude-fake-large` | — (falha explícita) |
| `reply-suggestion` | F2 `/tickets/reply-suggestion` | `suggest` | `anthropic/claude-fake-large` | `gpt-fake-large` | `gpt-fake-mini` |
| `topics-report` | F3 `/reports/topics` | `topics` | `anthropic/claude-fake-large` | `gpt-fake-large` | `gpt-fake-mini` |

Regras:

- **Um `large` por trás de cada capacidade.** Os dois `large` são equivalentes,
  então a troca de primário não muda a saída que a suíte de caracterização
  fixou; um `mini` como primário mudaria as saídas (o `mini` é pior) e foi
  rejeitado já na Etapa 4.
- O **mapeamento físico vive só no gateway**. Os destinos de fallback
  (`claude-fake-large`, `gpt-fake-large`, `*-mini`) não são capacidades expostas
  ao `app/`; aparecem apenas como alvos de `router_settings.fallbacks`.
- Os nomes `claude-fake-*`/`gpt-fake-*` aparecem **só** em `gateway/config.yaml`
  e nunca em `app/`.

## Consequências

- Trocar o modelo físico de uma capacidade = editar `gateway/config.yaml` e
  reiniciar só o `gateway`; o contrato `app`→gateway (nome lógico) não muda.
- O nome lógico é o contrato estável: o `app/` e o gateway podem evoluir
  independentemente, desde que a capacidade mantenha a mesma semântica de
  tarefa e o mesmo formato de resposta.
- As políticas de fallback (ADR 0002) e de modo de execução (ADR 0003) ficam
  amarradas por capacidade, o que exige manter a tabela acima consistente com
  `router_settings.fallbacks` e com os tempos por capacidade em
  `litellm_params`.
- Custos por token declarados por capacidade permitem que a governança de
  orçamento (ADR 0001) contabilize o gasto real.

## Evidência

- `gateway/config.yaml`, bloco `model_list`: as quatro capacidades com nome
  lógico (`classification`, `extraction`, `reply-suggestion`, `topics-report`),
  cada uma apontando para seu `model` físico; o bloco `router_settings.fallbacks`
  lista os destinos equivalentes e os `mini`.
- `app/helpdesk/gateway.py`: `model=capability` (nome lógico), nunca um nome
  físico.
- `grep -rE "gpt-fake|claude-fake" app/` → vazio; `grep -c "model_name:"
  gateway/config.yaml` lista as capacidades lógicas e os destinos de fallback.
