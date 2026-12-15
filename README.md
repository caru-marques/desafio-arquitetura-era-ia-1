# Da integração frágil à arquitetura resiliente: IA em produção num helpdesk

## Visão geral

O helpdesk expõe quatro features de IA — classificar ticket (F1), sugerir resposta (F2), relatório de temas (F3) e extrair dados do pedido (F4) — que nasceram acopladas aos providers: cada feature chamava o SDK da OpenAI ou da Anthropic diretamente, com nomes físicos de modelo e chaves dentro do código, sem timeout, retry nem fallback. Na versão final, `app/` fala um único protocolo (OpenAI-compatible) com um AI Gateway (LiteLLM Proxy, serviço `gateway` no compose) que expõe quatro **capacidades lógicas** — `classification`, `reply-suggestion`, `topics-report` e `extraction`. Credenciais, orçamentos, limites e toda a política de resiliência vivem só no gateway, e o `app` não conhece nenhum nome físico de modelo nem chave de provider. Trocar o modelo por trás de uma capacidade é uma alteração de configuração, sem reconstruir nem reiniciar o `app`. Cada feature tem um modo de execução decidido a partir do seu contrato: F1 e F4 síncronas, F2 em streaming e F3 assíncrona (Asynchronous Request-Reply).

Quando um provider cai, a degradação é automática e em degraus. Primeiro o gateway aplica o **fallback técnico**: se o modelo `large` primário falha (uma tentativa + um retry para falhas transitórias `5xx`/`429`; em `timeout` vai direto, sem retry), a capacidade migra para o modelo `large` equivalente no outro provider, que produz a mesma saída. Se os dois `large` estiverem fora do ar, entra o **fallback com modelo fraco**, decidido feature a feature: F1, F2 e F3 seguem respondendo com um modelo `mini` (mais barato e rápido, com saída correta ou aceitável), enquanto a F4 **falha explicitamente** com `503` — o `mini` erra o número do pedido, e uma troca/devolução automática com o número trocado é pior que nenhuma resposta. Em nenhum cenário uma requisição termina em `504` da borda: as features síncronas têm timeout explícito e resolvem em até 15 s, e o relatório assíncrono chega a `failed` com motivo em até 60 s.

## Diagnóstico da v1

As quatro dores do cenário foram reproduzidas pela borda (`localhost:8000`), com o `provider-fake` em modo normal salvo indicação. Cada uma registra o comando, o que foi observado e a causa no código de `app/`. A prova observável de todas é o `GET /admin/calls`, cujos itens trazem `provider`, `model`, `task`, `stream`, `status`, `input_tokens`, `output_tokens` e `duration_ms`.

> **Nota sobre os caminhos citados:** os arquivos abaixo descrevem a **v1** como ela estava neste diagnóstico, antes de qualquer refatoração. `llm.py` — o cliente direto dos providers — não existe mais na versão final: virou [gateway.py](app/helpdesk/gateway.py) (que fala só com o AI Gateway) e as features passaram a depender do protocolo [interfaces.py](app/helpdesk/interfaces.py). `report.py`, `suggestion.py`, `config.py` e `edge/nginx.conf` continuam existindo com o mesmo nome.

### Dor 1 — o relatório do mês não chega

**Comando:**

```bash
curl -s -w "HTTP %{http_code} em %{time_total}s | 1º byte %{time_starttransfer}s\n" \
  -X POST localhost:8000/reports/topics -H "Content-Type: application/json" \
  -d '{"start": "2026-08-01", "end": "2026-08-31"}'
```

**Observado:** `HTTP 504`, tempo total `30,03 s`, primeiro byte aos `30,03 s` (nada chega até o timeout). O corpo é a página `504 Gateway Time-out` do nginx. No `/admin/calls`, aparecem chamadas `topics` no `claude-fake-large`, em lote, uma depois da outra, cada uma com `duration_ms` de ~`9.7–9.8 s`, ~`6600` tokens de entrada e ~`360` de saída, todas com `stream=False`. Em 30 s só ~5 lotes concluem; o 6º fica com `status=null`/`duration_ms=null` quando a borda corta. O mês inteiro são 5.000 tickets = 34 lotes de 150.

**Causa:** [report.py](app/helpdesk/report.py) itera os lotes de `TICKETS_PER_CALL=150` ([config.py](app/helpdesk/config.py)) e chama `llm.call_anthropic` **um depois do outro, sem timeout e sem streaming**. O total (~34 × ~9,7 s ≈ 330 s) passa muito dos 30 s de `proxy_read_timeout` do [edge/nginx.conf](edge/nginx.conf). Bônus observado: mesmo depois do `504`, o `app` continua processando os lotes restantes (novas chamadas `topics` seguem aparecendo no `/admin/calls`) — desistir não é cancelar.

### Dor 2 — a sugestão de resposta deixa o atendente esperando sem ver nada

**Comando:**

```bash
curl -s -w "HTTP %{http_code} em %{time_total}s | 1º byte %{time_starttransfer}s\n" \
  -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00001", "text": "O código de rastreio do pedido não mostra nenhuma atualização."}'
```

**Observado:** `HTTP 200`, tempo total `15,84 s` e primeiro byte também aos `15,84 s` — ou seja, nada é enviado antes da resposta completa. No `/admin/calls`: uma única chamada `suggest` no `claude-fake-large`, `stream=False`, `duration_ms=15829`, `output_tokens=601`.

**Causa:** [suggestion.py](app/helpdesk/suggestion.py) chama `llm.call_anthropic`, que usa `anthropic_client.messages.create` **sem streaming** ([llm.py](app/helpdesk/llm.py)). O SDK acumula a geração inteira e a rota só responde no fim. A latência do modelo (`800 ms` até o 1º token + `40 tokens/s` → ~15 s para 601 tokens) é invisível para o atendente.

### Dor 3 — provider fora do ar ou travado derruba parte do helpdesk

**Comando (fora do ar):**

```bash
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider": "openai", "mode": "error_500"}'
curl -s -w "HTTP %{http_code} em %{time_total}s\n" \
  -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00001", "text": "Meu pedido não chegou, é urgente"}'
```

**Observado (`error_500` no `openai`):** F1 (classificação) e F4 (extração) respondem `HTTP 500` em ~`1,3–1,5 s`; F2 (sugestão, que usa `anthropic`) segue `200`. No `/admin/calls`, cada uma de F1 e F4 gerou **3 tentativas** com `status=500` (`1` + `2` retries do SDK `openai`), sem tokens de saída.

**Comando (travado):**

```bash
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider": "anthropic", "mode": "timeout"}'
curl -s -w "HTTP %{http_code} em %{time_total}s\n" \
  -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00004", "text": "O rastreio não atualiza"}'
```

**Observado (`timeout` no `anthropic`):** F2 fica pendurada e a borda devolve `HTTP 504` aos `30,04 s`. Um único provider fora do ar derruba todas as features que dependem dele (`openai` → F1/F4; `anthropic` → F2/F3), sem fallback para o outro provider.

**Causa:** a aplicação não configura timeout nem política de retry — [llm.py](app/helpdesk/llm.py) cria os clientes com os padrões dos SDKs. O SDK `openai` repete `5xx`/`429` algumas vezes e então estoura; em `timeout` a chamada fica pendurada e é a borda (`30 s`) quem corta. Não há caminho alternativo entre providers.

### Dor 4 — trocar de modelo exige código + rebuild

**Passos executados:**

```bash
# 1. editar app/helpdesk/config.py: CLASSIFICATION_MODEL = "gpt-fake-large" -> "gpt-fake-mini"
docker compose build app && docker compose up -d app
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00001", "text": "Meu pedido não chegou, é urgente"}'
```

**Observado:** após editar + rebuild + recriar o container, a F1 passou a usar `gpt-fake-mini` (o `/admin/calls` mostra `model=gpt-fake-mini`, `duration_ms=379`). A alteração foi **desfeita** em seguida (com novo `build`/`up`) e o `/admin/calls` voltou a `gpt-fake-large`. Nenhum diff permaneceu em `app/`.

**Causa:** os nomes de modelo são constantes fixas em [config.py](app/helpdesk/config.py) e o código é embutido na imagem (`COPY helpdesk ./helpdesk` no [Dockerfile](app/Dockerfile)). Não existe configuração em runtime nem variável de ambiente para o nome do modelo: qualquer troca exige editar código, reconstruir a imagem e recriar o container.

## Como rodar

### Subida

```bash
cp .env.example .env
docker compose up -d --build --wait
curl -s localhost:8000/health
```

- `cp .env.example .env` cria o `.env` local com a `GATEWAY_KEY` (a chave do próprio gateway) e as chaves dos providers simulados (`FAKE_OPENAI_KEY`, `FAKE_ANTHROPIC_KEY`). As chaves dos providers vivem **só** no serviço `gateway`; o serviço `app` recebe apenas `GATEWAY_KEY`.
- `docker compose up -d --build --wait` sobe os cinco serviços — `provider-fake`, `postgres`, `gateway`, `edge` e `app` — e só retorna quando todos estão saudáveis. Na subida, o próprio `gateway` roda **sem passo manual** a criação das chaves virtuais `demo-budget` e `demo-rate-limit` via `/key/generate` (idempotente).
- `curl -s localhost:8000/health` deve responder `{"status":"ok"}` com `HTTP 200`.

### Testes de caracterização

A suíte em [tests/characterization/](tests/characterization/) exercita as 4 features pela borda HTTP pública (`localhost:8000`) e fixa, para cada caso, o status **e** o corpo completo da resposta (campos e valores). São 8 casos — um de sucesso e um de erro de entrada por feature — cobrindo o contrato da `main`: F1 e F4 síncronas (JSON), F2 em streaming (`text/event-stream`) e F3 assíncrona (`202` → status → `303` → resultado). Roda contra a aplicação já em execução no compose, com o provider em modo normal:

```bash
python3 -m unittest discover -s tests/characterization -v
```

O host pode ser sobrescrito com a variável `HELPDESK_BASE_URL` (padrão `http://localhost:8000`). Para voltar o provider ao modo normal antes de rodar: `curl -s -X POST localhost:8090/admin/reset`.

### Script de métrica

```bash
python3 metrics/measure.py app/helpdesk main --package helpdesk
```

O script [metrics/measure.py](metrics/measure.py) recebe a pasta a medir (`app/helpdesk/` de qualquer checkout), calcula `ca`, `ce`, `i`, `a` e `d` por componente segundo a régua do requisito 3 e grava `metrics/results/<nome>.csv` (cabeçalho exato `component,ca,ce,i,a,d`) e `metrics/results/<nome>.svg` (gráfico A × I com a Main Sequence). Os três resultados já versionados — `v1-coupled`, `v2-decoupled` e `main` — estão em [metrics/results/](metrics/results/).

## Métrica

A régua do requisito 3 mede, por componente (cada módulo `.py` de `app/helpdesk/`), `Ca` (quantos componentes o importam), `Ce` (quantos ele importa), `I = Ce/(Ce+Ca)`, `A` (classes abstratas ÷ total de classes) e `D = |A + I - 1|`. A **zona de dor** é `A < 0,5`, `I < 0,5` e `D ≥ 0,5`: um componente concreto e estável ao mesmo tempo. Os três gráficos A × I estão em [metrics/results/](metrics/results/).

| component | v1 (i / a / d) | v2 e main (i / a / d) | Leitura |
|---|---|---|---|
| `llm` → `gateway` | 0,20 / 0,00 / 0,80 | 0,67 / 0,00 / 0,33 | o concreto-estável saiu da zona de dor |
| `interfaces` | — | 0,00 / 1,00 / 0,00 | abstração nova, sobre a Main Sequence |
| `config` | 0,00 / 0,00 / 1,00 (`Ca=6`) | 0,00 / 0,00 / 1,00 (`Ca=3`) | exceção — estável por natureza |
| `schemas` | 0,00 / 0,00 / 1,00 | 0,00 / 0,00 / 1,00 | exceção — estável por natureza |
| `classification` / `extraction` / `suggestion` | 0,75 / 0,00 / 0,25 | 0,67 / 0,00 / 0,33 | `Ce` caiu (deixaram de importar `config`) |

**O que saiu de onde, e por quê:**

- **`llm` → `gateway`.** Na `v1`, o cliente dos providers (`llm`) era o único componente com comportamento na zona de dor: `Ca=4` (as quatro features o importavam) e `Ce=1` (só importava `config`), `D=0,80`. A refatoração inverteu a dependência — criou o protocolo `interfaces.LLM`, que as features passaram a importar, e o cliente concreto virou [gateway.py](app/helpdesk/gateway.py), composto **só** por `main.py` (`Ca=1`). Com `Ce=2` (importa `config` e `interfaces`), `I` subiu para 0,67 e `D` caiu para 0,33: saiu da zona de dor. É a prova numérica de que o acoplamento aos providers deixou o coração da aplicação.
- **`interfaces`** (novo). O protocolo `LLM` tem `A=1,00` e `I=0,00` — exatamente sobre a Main Sequence (`D=0,00`). As features passaram a depender só dele.
- **Features.** `classification`, `extraction` e `suggestion` deixaram de importar `config` (o mapeamento físico foi para o gateway), e `Ce` caiu de 3 para 2. `report` manteve `Ce=4` porque ainda lê `config` (caminho do arquivo de tickets e tamanho do lote).
- **`main` é idêntica à `v2-decoupled`.** A mudança de modo de execução (Etapa 6) é contrato HTTP tratado em `main.py` e no cliente do gateway, sem alterar o grafo de imports — por isso `main.csv` é igual a `v2-decoupled.csv`.

**Exceções declaradas** (estáveis por natureza, permanecem na zona de dor — ver [ADR 0006](docs/adr/0006-leitura-metrica-excecoes.md)):

- **`config`** (`Ca=3, Ce=0, I=0, A=0, D=1,00`): módulo de constantes — URL e chave do gateway, timeout, caminho do arquivo de tickets, tamanho do lote e `max_tokens`. Não há comportamento a abstrair; `A=0` é consequência de não ter classes, não de ter comportamento concreto. (Na `v1` ele também concentrava chaves, URLs e nomes físicos dos providers — `Ca=6`; a refatoração moveu isso para o gateway.)
- **`schemas`** (`Ca=5, Ce=0, I=0, A=0, D=1,00`): tipos de valor de domínio (Pydantic), o contrato consumido por todos. Estáveis por natureza; nenhuma mudança necessária.

Fronteira (fora da zona de dor): **`tickets`** (`Ca=1, Ce=1, I=0,50, D=0,50`) — `I=0,50` não satisfaz `I < 0,5`. Acesso a dados, inalterado.

O componente que chama o gateway (`gateway.py`) e os componentes de feature **não** são exceção: o primeiro saiu da zona de dor, e os demais nunca estiveram nela.

## Tabela de capacidades

O `app/` só conhece quatro **capacidades lógicas**; o mapeamento para modelos físicos vive apenas em [gateway/config.yaml](gateway/config.yaml). O modelo primário é sempre um `large`; o fallback técnico é o `large` equivalente no outro provider (mesma saída); o modelo fraco (`mini`) só entra quando os dois `large` estão indisponíveis.

| Capacidade lógica | Feature | Modelo primário | Fallback técnico | Modelo fraco (sem `large`) |
|---|---|---|---|---|
| `classification` | F1 `POST /tickets/classification` | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | `anthropic/claude-fake-mini` |
| `extraction` | F4 `POST /tickets/extraction` | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | — (falha explícita) |
| `reply-suggestion` | F2 `POST /tickets/reply-suggestion` | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | `openai/gpt-fake-mini` |
| `topics-report` | F3 `POST /reports/topics` | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | `openai/gpt-fake-mini` |

Número máximo de tentativas por destino (igual para primário, fallback técnico e modelo fraco):

| Destino | Falha transitória (`5xx`/`429`) | Timeout |
|---|---|---|
| Primário | 2 (1 inicial + 1 retry com backoff) | 1 (não é retentado; segue ao fallback) |
| Fallback técnico | 2 (1 inicial + 1 retry com backoff) | 1 |
| Modelo fraco (`mini`) | 2 (1 inicial + 1 retry com backoff) | 1 |

Esses valores refletem a política de retry do gateway: no máximo **1 retry** apenas para falhas transitórias (`5xx`/`429`), com backoff exponencial; `timeout`, `401`/`403` e `400` **não** são retentados. O `app` usa `max_retries=0`, então os retries não se multiplicam (SDK do app × gateway × SDK do provider) — o `/admin/calls` confirma.

## Tabela de fallback

Quando **não há nenhum `large` disponível** (os dois providers com os modelos `large` em falha), o comportamento é decidido feature a feature — [ADR 0002](docs/adr/0002-politica-fallback.md). A evidência vem da comparação direta `large` vs `mini` no provider simulado: para `classify` e `topics` as saídas são idênticas; para `suggest` o `mini` produz uma sugestão válida e mais curta; para `extract` o `mini` **erra** (devolve a nota fiscal `#530720` em vez do pedido `#605065`).

| Feature | Status | Resposta sem `large` |
|---|---|---|
| F1 Classificar ticket | `200` | `category`/`priority` corretos, via `mini` (idêntico ao `large`) |
| F2 Sugerir resposta | `200` | sugestão válida e mais curta, via `mini`, em streaming até `event: end` |
| F3 Relatório de temas | `200` (resultado, após o `303`) | relatório correto, via `mini` (idêntico ao `large`) |
| F4 Extrair dados do pedido | `503` | `{"detail": "Nenhum modelo disponível para esta capacidade"}` — o `mini` erraria o número do pedido |

A F4 é a única que **falha explicitamente**: ela alimenta uma automação de troca/devolução sem revisão humana, então uma resposta errada (número de pedido trocado) é pior que nenhuma.

## Fluxos

Cada feature executa no modo decidido a partir das características do seu contrato — [ADR 0003](docs/adr/0003-modo-execucao.md). Os exemplos usam a borda `localhost:8000`, com o provider em modo normal.

### F1 — Classificar ticket (síncrono)

"Alguém espera" e "cabe no orçamento de latência" (saída curta, ~1,2 s ≤ 3 s). O `POST` devolve o resultado completo no corpo.

```bash
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00002", "text": "O produto veio quebrado na caixa, pedido #605065."}'
# 200 OK
# {"ticket_id": "TK-00002", "category": "product_defect", "priority": "medium"}
```

### F2 — Sugerir resposta (streaming)

"Alguém espera", "não cabe no orçamento" (saída longa) e "é consumível aos poucos". Responde `Content-Type: text/event-stream`; o texto chega em trechos e termina com `event: end`. Use `curl -N` para ver os trechos chegando (o primeiro em ≤ 1,5 s).

```bash
curl -N -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
# 200 OK
# Content-Type: text/event-stream
# data: {"chunk": "Olá! Sinto muito pelo atraso"}
# data: {"chunk": " na entrega do seu pedido"}
# ...
# event: end
# data: {"ticket_id": "TK-00042"}
```

Se a geração falhar no meio, o cliente recebe um evento `error` dentro do próprio stream (o `200` já foi enviado):

```
event: error
data: {"ticket_id": "TK-00042", "message": "A geração foi interrompida"}
```

### F3 — Relatório de temas (assíncrono)

"Ninguém está esperando", "não cabe no orçamento" (o mês inteiro ≈ 330 s) e "não é consumível aos poucos". O `POST` aceita o pedido (`202`) e libera a conexão; o resultado fica disponível numa URL de status. `<id>` é o valor devolvido no header `Location`.

```bash
# 1. aceitar o pedido (o mês inteiro)
curl -s -D - -X POST localhost:8000/reports/topics -H "Content-Type: application/json" \
  -d '{"start": "2026-08-01", "end": "2026-08-31"}'
# 202 Accepted
# Location: /reports/topics/status/<id>
# Retry-After: 5

# 2. acompanhar o estado (200 enquanto não termina)
curl -s localhost:8000/reports/topics/status/<id>
# {"state": "running", "progress": "1800/5000"}

# 3. quando pronto: 303 See Other para o resultado
curl -s -D - localhost:8000/reports/topics/status/<id>
# 303 See Other
# Location: /reports/topics/<id>

# 4. o relatório completo
curl -s localhost:8000/reports/topics/<id>
# {"start": "2026-08-01", "end": "2026-08-31", "total_tickets": 5000, "topics": [...]}
```

Se a tarefa não conseguir terminar, o `status` chega a `failed` com `reason` em até 60 s (nunca fica presa em `running`).

### F4 — Extrair dados do pedido (síncrono)

"Cabe no orçamento de latência" (saída curta, ~1,2 s). O `POST` devolve o resultado completo no corpo.

```bash
curl -s -X POST localhost:8000/tickets/extraction -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-X", "text": "Quero trocar o notebook 14 polegadas do pedido #481516 porque veio pequeno."}'
# 200 OK
# {"ticket_id": "TK-X", "order_number": "#481516", "product": "notebook 14 polegadas"}
```

## Troca de modelo

Trocar o modelo físico por trás de uma capacidade é uma alteração **só de configuração**: edita-se [gateway/config.yaml](gateway/config.yaml) e reinicia-se **apenas** o serviço `gateway`. O `app` não é reconstruído nem reiniciado, e o contrato `app`→gateway (o nome lógico) não muda.

**O que alterar:** a linha `model:` dentro do `litellm_params` da capacidade. Exemplo — trocar o primário da capacidade `classification` de `openai/gpt-fake-large` para `openai/gpt-fake-mini` (mesmo provider, então só a linha `model:` muda):

```yaml
  - model_name: classification
    litellm_params:
      model: openai/gpt-fake-mini   # era openai/gpt-fake-large
      # api_base e api_key permanecem iguais (mesmo provider)
```

**Comando:**

```bash
docker compose restart gateway
```

**Verificação:** a próxima chamada à F1 aparece em `GET /admin/calls` com `model=gpt-fake-mini`, e o serviço `app` não foi reiniciado. Para voltar, reverta a linha e rode `docker compose restart gateway` de novo.

Para trocar entre providers (ex.: `openai/gpt-fake-large` → `anthropic/claude-fake-large`), altere também `api_base` e `api_key` para os do provider de destino — esses valores já existem no próprio arquivo, nas entradas de fallback.

## Roteiro de governança

A governança mora no gateway: duas chaves virtuais de demonstração são criadas **sem passo manual** pelo próprio serviço `gateway` na subida — [ADR 0001](docs/adr/0001-governanca-chaves-orcamentos-limites.md). As recusas acontecem **antes** de chegar ao provider: o `GET /admin/calls` **não** cresce com as requisições recusadas.

Recupere (ou recrie, idempotente) as chaves e seus valores:

```bash
docker compose exec gateway python /gateway/create_keys.py
# demo-budget=sk-...       → use como $BUDGET_KEY abaixo
# demo-rate-limit=sk-...   → use como $RATE_KEY abaixo
```

### Recusa por orçamento (`demo-budget`)

A chave `demo-budget` tem `max_budget` menor que o custo de uma chamada: a **primeira** passa e esgota o orçamento; a **segunda** é recusada.

```bash
BUDGET_KEY=sk-...   # valor impresso acima

# 1ª chamada — aceita (consome o orçamento inteiro)
curl -s -X POST localhost:4000/v1/chat/completions \
  -H "Authorization: Bearer $BUDGET_KEY" -H "Content-Type: application/json" \
  -d '{"model": "classification", "messages": [{"role": "user", "content": "TASK: classify\nMeu pedido não chegou"}]}'

# 2ª chamada — recusada pelo gateway (orçamento excedido), sem tocar o provider
curl -s -w "\nHTTP %{http_code}\n" -X POST localhost:4000/v1/chat/completions \
  -H "Authorization: Bearer $BUDGET_KEY" -H "Content-Type: application/json" \
  -d '{"model": "classification", "messages": [{"role": "user", "content": "TASK: classify\nMeu pedido não chegou"}]}'
# HTTP 429
```

### Recusa por limite de requisições (`demo-rate-limit`)

A chave `demo-rate-limit` tem `rpm_limit: 1`: a **segunda** chamada no mesmo minuto é recusada.

```bash
RATE_KEY=sk-...   # valor impresso acima

# 1ª chamada — aceita
curl -s -X POST localhost:4000/v1/chat/completions \
  -H "Authorization: Bearer $RATE_KEY" -H "Content-Type: application/json" \
  -d '{"model": "classification", "messages": [{"role": "user", "content": "TASK: classify\nMeu pedido não chegou"}]}'

# 2ª chamada (mesmo minuto) — recusada pelo gateway (limite de requisições)
curl -s -w "\nHTTP %{http_code}\n" -X POST localhost:4000/v1/chat/completions \
  -H "Authorization: Bearer $RATE_KEY" -H "Content-Type: application/json" \
  -d '{"model": "classification", "messages": [{"role": "user", "content": "TASK: classify\nMeu pedido não chegou"}]}'
# HTTP 429
```

Em ambos os casos, confirme em `GET /admin/calls` que as requisições recusadas **não** geraram chamadas ao provider.

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001 — Governar chaves, orçamentos e limites](docs/adr/0001-governanca-chaves-orcamentos-limites.md) | solução | Postgres no compose + chaves virtuais criadas sem passo manual; `demo-budget` (orçamento) e `demo-rate-limit` (rpm) recusam antes de tocar o provider. |
| [0002 — Política de fallback](docs/adr/0002-politica-fallback.md) | solução | Fallback técnico (`large` equivalente no outro provider) para toda capacidade; fallback com `mini` feature a feature — F1/F2/F3 aceitam, F4 falha explícita. |
| [0003 — Modo de execução](docs/adr/0003-modo-execucao.md) | software | F1/F4 síncronas, F2 streaming (SSE), F3 assíncrona (Asynchronous Request-Reply). |
| [0004 — Escolha e posição do gateway](docs/adr/0004-escolha-posicao-gateway.md) | solução | LiteLLM Proxy como serviço `gateway` entre `app` e providers; `app` fala OpenAI-compatible com nomes lógicos e chave própria. |
| [0005 — Capacidades lógicas e mapeamento](docs/adr/0005-capacidades-logicas-mapeamento.md) | solução | Uma capacidade lógica por feature, mapeada a modelos físicos só na config do gateway. |
| [0006 — Leitura da métrica e exceções](docs/adr/0006-leitura-metrica-excecoes.md) | software | Zona de dor = concreto e estável com comportamento; exceções `config` e `schemas` (estáveis por natureza). |
| [0007 — Política corporativa de providers e teto](docs/adr/0007-politica-corporativa-providers-teto.md) | corporativa | Aceitar apenas OpenAI e Anthropic, com teto mensal de US$ 100 por projeto. |

Os três níveis estão cobertos: **corporativa** (0007), **solução** (0001, 0002, 0004, 0005) e **software** (0003, 0006).
