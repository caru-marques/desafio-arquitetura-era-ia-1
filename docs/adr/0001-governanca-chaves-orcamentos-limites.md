# 0001. Governar chaves, orçamentos e limites no gateway

- Status: aceita
- Data: 2026-12-14
- Nível: solução

## Contexto

O Requisito 5 pede que o gateway aplique governança sobre as chaves que
acessam os modelos: pelo menos uma chave com orçamento (teto de gasto) e uma
com limite de requisições, e que uma requisição fora do limite seja recusada
pelo gateway **antes** de chegar ao provider.

O LiteLLM Proxy só materializa chaves virtuais, orçamentos e rastreio de
gasto com um banco de dados. Sem `DATABASE_URL`, `/key/generate` não cria
chave virtual (só existe a master key). Além disso, o LiteLLM não conhece o
preço dos modelos simulados do `provider-fake`: sem declarar o custo por
token, todo gasto é contabilizado como zero e nenhum orçamento estoura
(`provider-fake/README.md`, seção "Usando com o LiteLLM Proxy").

Preços (US$ por 1M tokens), da tabela de Modelos do `provider-fake/README.md`:

| Modelo | Entrada | Saída |
|---|---|---|
| `gpt-fake-large` | 2,50 | 10,00 |
| `claude-fake-large` | 3,00 | 15,00 |

## Opções consideradas

1. Usar só a master key e "simular" governança na aplicação. Rejeitada: não
   governa de fato, e a master key não tem teto/limite por escopo.
2. Banco em memória / sem persistência. Rejeitada: o LiteLLM exige Postgres
   para virtual keys e rastreio de gasto.
3. Postgres no compose + chaves virtuais criadas via API (`/key/generate`),
   com preços declarados na config. Escolhida.

## Decisão

- Adicionar o serviço `postgres` ao compose (imagem `postgres:16-alpine`,
  volume nomeado) e ligá-lo ao gateway via `general_settings.database_url`.
- Declarar `input_cost_per_token` e `output_cost_per_token` de cada modelo na
  `model_list`, copiando os preços do README do provider.
- Criar as chaves de demonstração via `/key/generate` a partir de um script
  versionado (`gateway/create_keys.py`), executado sem passo manual pelo
  serviço `gateway-init` que sobe junto com o compose (idempotente: recria os
  aliases fixos).
- Uma chave `demo-budget` com `max_budget` menor que o custo de uma chamada
  (permite exatamente uma, recusa a seguinte); uma chave `demo-rate-limit`
  com `rpm_limit: 1`.

## Consequências

- Ganha-se teto de gasto e limite de requisições por chave, aplicados pelo
  gateway antes de tocar o provider.
- Passa a existir um banco (serviço extra) para operar e vigiar; o volume
  nomeado persiste o estado entre `up`/`down`.
- Os preços precisam ser mantidos manualmente em `gateway/config.yaml` se o
  provider simulado mudar.

## Evidência

- `docker compose exec gateway python /gateway/create_keys.py` cria as duas
  chaves e imprime seus valores.
- Uma requisição com a chave `demo-budget` esgotada retorna `429` (orçamento
  excedido) sem nova entrada em `/admin/calls`.
- Uma rajada com a chave `demo-rate-limit` retorna `429` (limite de
  requisições) na segunda chamada dentro do mesmo minuto, também sem crescer
  `/admin/calls`.
