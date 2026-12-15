# 0002. Política de fallback: técnico e com modelo fraco, feature a feature

- Status: aceita
- Data: 2026-12-14
- Nível: solução

## Contexto

O Requisito 5 pede dois degraus de fallback no gateway:

1. **Fallback técnico** — quando o modelo primário falha, a capacidade migra
   para um destino equivalente em outro provider. Os dois `large`
   (`gpt-fake-large` e `claude-fake-large`) são equivalentes entre si
   (`provider-fake/README.md`), então essa troca preserva a saída.
2. **Fallback com modelo fraco** — quando nenhum `large` está disponível,
   decide-se, **feature a feature**, se vale responder com um `mini` (mais
   barato e rápido, porém pior) ou falhar explicitamente. Essa é uma decisão
   de produto: uma resposta pior pode ser melhor que nenhuma resposta para
   quem espera, e pior que nenhuma para quem age sem revisão humana.

A evidência abaixo foi medida direto no provider simulado (modo `normal`),
chamando cada tarefa nos modelos `large` e `mini`:

| Tarefa | `large` | `mini` | Igual? |
|---|---|---|---|
| `classify` | `{"category": "delivery", "priority": "high"}` | `{"category": "delivery", "priority": "high"}` | sim |
| `topics` | `{"topics": [{"topic": "Atraso na entrega", ...}, ...]}` | idem | sim |
| `suggest` | 2412 caracteres | 1066 caracteres | não (ambas válidas) |
| `extract` | `{"order_number": "#605065", "product": null}` | `{"order_number": "#530720", "product": null}` | **não — o mini erra** |

O caso decisivo é o `extract`: para o ticket `TK-00002` ("Tenho aqui a nota
fiscal 530720. O produto veio quebrado na caixa, pedido #605065."), o `large`
devolve o **pedido** (`#605065`) e o `mini` devolve a **nota fiscal**
(`#530720`). A F4 alimenta uma automação de troca/devolução sem revisão
humana; um número trocado gera troca errada, com custo de frete, estoque e
cliente.

## Opções consideradas

1. **Fallback com `mini` para todas as features.** Rejeitada: a F4 erraria o
   número do pedido e produziria uma troca errada de forma silenciosa.
2. **Falhar explicitamente em todas as features quando não há `large`.**
   Rejeitada: para F1/F2/F3 uma resposta `mini` correta (ou aceitável) é
   melhor que derrubar o atendimento — a alternativa é o helpdesk parado.
3. **Decidir feature a feature, com base na saída observada do `mini`.**
   Escolhida.

## Decisão

### Fallback técnico (todas as features)

Toda capacidade tem um destino equivalente no outro provider:

| Capacidade | Feature | Primário | Fallback técnico |
|---|---|---|---|
| `classification` | F1 | `openai/gpt-fake-large` | `anthropic/claude-fake-large` |
| `extraction` | F4 | `openai/gpt-fake-large` | `anthropic/claude-fake-large` |
| `reply-suggestion` | F2 | `anthropic/claude-fake-large` | `openai/gpt-fake-large` |
| `topics-report` | F3 | `anthropic/claude-fake-large` | `openai/gpt-fake-large` |

### Fallback com modelo fraco (feature a feature)

#### F1 — `classification` → responde com `mini`

`mini == large` para `classify` (mesmo `category`/`priority`). O consumidor é
a abertura do ticket, com o cliente esperando a confirmação; uma resposta
correta e mais rápida (`mini`: ~0,4 s contra ~1,1 s do `large`) mantém o fluxo
no ar. **Decisão: fallback com `mini`.**

#### F2 — `reply-suggestion` → responde com `mini`

`mini` produz uma sugestão válida em português, mais curta (1066 caracteres)
que a do `large` (2412). O atendente lê e edita antes de enviar, então uma
resposta mais enxuta é aceitável — e chega antes. **Decisão: fallback com
`mini`.**

#### F3 — `topics-report` → responde com `mini`

`mini == large` para `topics` (mesmos temas, contagens e exemplos). O relatório
é consumido por um painel interno, sem ninguém olhando no instante; a saída
correta é o que importa. **Decisão: fallback com `mini`.**

#### F4 — `extraction` → falha explicitamente

`mini` **erra**: devolve a nota fiscal (`#530720`) em vez do pedido (`#605065`).
A F4 alimenta uma automação sem revisão humana, então uma resposta errada é
pior que nenhuma. **Decisão: sem fallback com `mini`; falha explícita.**

## Limitação do gateway e solução na aplicação

O LiteLLM não tem como configurar, por capacidade, uma resposta de erro quando
a cadeia de fallback se esgota: ele apenas propaga um `500` opaco do último
provider. Para a F4 isso significaria um `500 Internal Server Error` genérico,
indistinguível de um bug.

Resolver o efeito exigido na aplicação: `app/helpdesk/main.py` registra um
`exception_handler` para `openai.APIError`. Erros `5xx` (incluindo o `500` do
gateway), `timeout` e falha de conexão viram `503` com
`{"detail": "Nenhum modelo disponível para esta capacidade"}`; `4xx` vira `502`.
Assim a F4, sem `large` e sem `mini`, responde uma falha deliberada e
documentada em vez de um erro opaco.

## Consequências

- F1, F2 e F3 seguem disponíveis mesmo com os dois `large` fora do ar,
  degradadas para `mini` (mais barato e rápido).
- F4 continua **não confiável por construção** sem `large`: falha rápido e
  visível, em vez de trocar o pedido errado.
- O número de tentativas é o mesmo em qualquer destino (retry do gateway):
  1 inicial + 1 retry para falha transitória (`5xx`/`429`); 1 para `timeout`.
- A política passa a ser vigiada por dois lugares: a cadeia em
  `gateway/config.yaml` e o mapeamento de erro em `app/helpdesk/main.py`.

## Evidência

Comparação direta (provider em modo `normal`):

```bash
curl -s localhost:8090/openai/v1/chat/completions \
  -H "Authorization: Bearer sk-fake-openai-0001" -H "Content-Type: application/json" \
  -d '{"model":"gpt-fake-mini","messages":[{"role":"user","content":"TASK: extract\nTenho aqui a nota fiscal 530720. O produto veio quebrado na caixa, pedido #605065."}]}'
# mini -> {"order_number": "#530720", ...}  (nota fiscal, ERRADO)
# large -> {"order_number": "#605065", ...}  (pedido, correto)
```

Cenário "os dois `large` em `error_500`" (os `mini` seguem em `normal`), via
borda `localhost:8000`:

```bash
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider":"openai","model":"gpt-fake-large","mode":"error_500"}'
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider":"anthropic","model":"claude-fake-large","mode":"error_500"}'
```

`GET /admin/calls` mostra a cadeia por capacidade:

- F1/F2/F3: primário `large` `500` ×2 → fallback técnico `large` `500` ×2 →
  `mini` `200` (sucesso).
- F4: primário `large` `500` ×2 → fallback técnico `large` `500` ×2 → **sem
  `mini`** → a aplicação responde `503` com
  `{"detail": "Nenhum modelo disponível para esta capacidade"}`.
