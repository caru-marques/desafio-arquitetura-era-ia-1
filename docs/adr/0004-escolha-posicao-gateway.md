# 0004. Adotar um gateway de IA entre a aplicação e os providers

- Status: aceita
- Data: 2026-12-15
- Nível: solução

## Contexto

A `v1-coupled` chama os providers direto de `app/helpdesk/llm.py`: os nomes
físicos (`gpt-fake-large`, `claude-fake-large`) e as chaves dos providers
(`FAKE_OPENAI_KEY`, `FAKE_ANTHROPIC_KEY`) vivem em `app/helpdesk/config.py`, e
os SDKs rodam com seus padrões de retry/timeout. Essa é a causa-raiz das
quatro dores do diagnóstico (README, "Diagnóstico da v1"):

- trocar de modelo exige editar código + rebuild da imagem (dor 4);
- não há timeout, retry nem fallback controlados — um provider fora do ar
  derruba as features dele e um provider travado estoura os 30 s da borda
  (dor 3);
- não há governança de chaves, orçamento nem limite de requisições.

Os requisitos 4 e 5 exigem, respectivamente, que toda chamada a modelo passe
por um gateway usando nomes lógicos e uma chave do próprio gateway, e que esse
gateway aplique governança (orçamentos/limites) e resiliência (timeout, retry
com backoff, fallback técnico e com modelo fraco). O próprio
`provider-fake/README.md` documenta o uso com o LiteLLM Proxy (seção "Usando
com o LiteLLM Proxy"), inclusive a declaração dos preços dos modelos simulados.

## Opções consideradas

1. **Manter chamadas diretas e "simular" governança na aplicação.**
   Rejeitada: reimplementaria no app o que um gateway já oferece (chaves
   virtuais, orçamento, limite, retry, fallback) e manteria nomes físicos e
   chaves de provider dentro do `app/`.
2. **Gateway próprio, escrito à mão.** Rejeitada: reproduziria chaves virtuais,
   orçamento, rastreio de gasto, retry e fallback do zero, com custo e risco
   maiores que o valor entregue.
3. **LiteLLM Proxy como serviço no compose, entre o `app` e o `provider-fake`.**
   Escolhida: é o gateway documentado pelo próprio `provider-fake`, expõe uma
   API OpenAI-compatible (o `app` não muda de protocolo) e já traz nomes
   lógicos, chaves virtuais, orçamento, limite, retry com backoff e fallbacks
   em cadeia.

## Decisão

- Adotar o **LiteLLM Proxy** (imagem `ghcr.io/berriai/litellm:v1.102.1`) como o
  serviço `gateway` do compose, **posicionado entre** o `app` e o
  `provider-fake` na rede do compose.
- O `app` passa a falar **um só protocolo** (OpenAI-compatible) com
  `http://gateway:4000/v1`, usando **nomes lógicos** de capacidade e a **chave
  do próprio gateway** (`GATEWAY_KEY`) — nunca chaves nem nomes dos providers.
- As chaves e os nomes físicos dos providers vivem **só** no ambiente do
  serviço `gateway` e na configuração `gateway/config.yaml`, montada read-only.
  A troca de modelo é uma alteração de config + `restart` apenas do `gateway`.
- Configurar timeout, retry e fallback **só no gateway** (um único lugar), com
  o `app` usando `max_retries=0` e `GATEWAY_TIMEOUT=25` (maior que o pior caso
  do gateway, menor que os 30 s da borda).

## Consequências

- Trocar o modelo físico de uma capacidade exige mexer só em
  `gateway/config.yaml` e reiniciar só o `gateway`; o `app` não é reconstruído
  nem reiniciado.
- Governança (orçamento/limite) e resiliência (timeout/retry/fallback) passam
  a ser aplicadas num único ponto, antes de tocar o provider.
- `app/` fica desacoplado dos providers: nenhum nome físico, nenhuma chave de
  provider (regra transversal, verificável por `grep`).
- Passa a existir um serviço extra a operar e vigiar (o `gateway`, com
  healthcheck e `depends_on`), além do `postgres` que a governança exige
  (justificado no ADR 0001). A chamada do `app` ganha um salto de rede interno
  a mais (o SDK `openai` aponta para o gateway).

## Evidência

- `compose.yaml`: o serviço `gateway` sobe com `--config /gateway/config.yaml`,
  e o serviço `app` declara `depends_on: gateway (service_healthy)`.
- `app/helpdesk/config.py`: só `GATEWAY_KEY`, `GATEWAY_BASE_URL` e
  `GATEWAY_TIMEOUT` — nenhuma chave/URL/nome de provider.
- `grep -rE "gpt-fake|claude-fake" app/` → vazio; idem para
  `FAKE_OPENAI_KEY`/`FAKE_ANTHROPIC_KEY`.
- Troca de modelo sem tocar no `app`: editar `gateway/config.yaml` (ex.: o
  primário de `classification`) e `docker compose restart gateway`; a próxima
  chamada aparece em `/admin/calls` com o novo modelo e o `app` não foi
  reiniciado.
