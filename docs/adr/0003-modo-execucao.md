# 0003. Modo de execução de cada feature (síncrono, streaming ou assíncrono)

- Status: aceita
- Data: 2026-12-14
- Nível: software

## Contexto

O Requisito 6 pede que cada feature escolha, deliberadamente, **como** a chamada a
modelo é executada: síncrono, streaming ou assíncrono. Uma chamada a LLM não se
comporta como uma chamada HTTP comum — demora segundos, custa por token, chega aos
poucos e prende conexões. A pergunta certa não é "qual adotar", é "qual para cada
caso de uso".

A árvore de decisão parte das características do contrato de cada feature (tabela
"O contrato do helpdesk" do README) e de três perguntas:

1. **Alguém está esperando agora?** Um consumidor humano/automação está bloqueado
   aguardando a resposta?
2. **Cabe no orçamento de latência?** A geração completa termina dentro do limite
   aceitável para quem espera (3 s para a resposta completa; o item do requisito 6
   fixa F1 em ≤ 3 s)?
3. **É consumível aos poucos?** O resultado faz sentido se entregue em trechos
   (streaming) ou só como um todo?

As latências abaixo foram medidas pela borda (`localhost:8000`), provider em modo
normal, e os tempos até o primeiro token/velocidade vêm da tabela de Modelos do
`provider-fake/README.md`.

## Opções consideradas

1. **Síncrono (Request-Reply)** — a rota espera a geração completa e devolve o
   resultado no corpo. Simples, sem estado; prende a conexão pelo tempo total da
   geração.
2. **Streaming (SSE)** — a rota devolve `200` com `Content-Type: text/event-stream`
   e entrega a saída em trechos conforme é gerada. Reduz a espera percebida, mas
   mantém a conexão aberta.
3. **Assíncrono (Asynchronous Request-Reply)** — a rota aceita o pedido (`202` +
   `Location` + `Retry-After`), devolve a conexão, e o resultado fica disponível
   depois numa URL de status/resultado. Libera a conexão, mas cobra estado e peças
   para operar.

## Decisão

### F1 — Classificar ticket → **síncrono**

Pergunta da árvore que sustentou: **"cabe no orçamento de latência?"** (sim).

- Alguém espera: sim — o cliente aguarda a confirmação na abertura do ticket.
- Cabe no orçamento: sim — saída curta (valores fixos), resposta completa em ~1,2 s
  (medido), dentro dos 3 s exigidos.
- Consumível aos poucos: irrelevante, pois já cabe no orçamento.

Streaming e assíncrono adicionariam complexidade sem benefício para uma resposta
curta e imediata.

### F2 — Sugerir resposta → **streaming**

Pergunta da árvore que sustentou: **"é consumível aos poucos?"** (sim), somada a
"cabe no orçamento?" (não).

- Alguém espera: sim — o atendente está olhando a tela.
- Cabe no orçamento: não — a sugestão é longa (~2.400 caracteres ≈ 600 tokens; a
  `40 tokens/s` leva ~16 s de geração, ~19 s até a resposta completa, medido).
- Consumível aos poucos: sim — o atendente começa a ler e editar assim que o texto
  aparece; o primeiro trecho chega em ~0,84 s (medido), dentro dos 1,5 s exigidos.

Streaming reduz a espera percebida sem liberar a conexão. Contrato:
`Content-Type: text/event-stream`, eventos `data: {"chunk": "..."}`, `event: end`
com `{"ticket_id": ...}` ao terminar e `event: error` com
`{"ticket_id": ..., "message": "A geração foi interrompida"}` se a geração falhar
no meio (o status `200` já foi enviado).

### F3 — Relatório de temas → **assíncrono**

Pergunta da árvore que sustentou: **"alguém está esperando agora?"** (não) +
"cabe no orçamento?" (não) + "é consumível aos poucos?" (não).

- Alguém espera: não — o consumidor é um painel interno no navegador, sem callback,
  e ninguém fica olhando para ele.
- Cabe no orçamento: não — o mês inteiro são 5.000 tickets = 34 lotes de 150, cada
  lote ~9,7 s de geração, ~330 s no total (muito além dos 3 s e dos 30 s da borda).
- Consumível aos poucos: não — o relatório é um todo agregado (contagens por tema);
  entregar "aos poucos" não tem valor para o painel.

Assíncrono libera a conexão e aceita o pedido em ~0,01 s (≤ 1 s exigido). Contrato
(Asynchronous Request-Reply): `POST /reports/topics` → `202 Accepted` com `Location`
e `Retry-After: 5`; `GET .../status/{id}` responde `200` com `state` (`pending`,
`running` com `progress` `"N/total"`, ou `failed` com `reason`) enquanto não termina
com sucesso; quando `done`, responde `303 See Other` apontando para
`GET .../{id}` com o relatório completo.

### F4 — Extrair dados do pedido → **síncrono**

Pergunta da árvore que sustentou: **"cabe no orçamento de latência?"** (sim).

- Alguém espera: a automação de troca/devolução espera a resposta (consumidor
  síncrono, sem revisão humana), mas não é uma pessoa.
- Cabe no orçamento: sim — saída curta, resposta completa em ~1,2 s (medido).
- Consumível aos poucos: irrelevante (cabe no orçamento).

Como F1, é um Request-Reply curto e rápido; streaming/assíncrono só adicionariam
peças móveis a uma automação que quer a resposta completa e imediata.

## Consequências

- **F1 e F4** permanecem síncronas: nenhuma mudança estrutural além do timeout
  explícito já existente no cliente do gateway.
- **F2** passa a expor streaming: o cliente precisa consumir `text/event-stream`
  (o `curl -N` do README mostra o uso). Um erro no meio do stream chega como evento
  `error`, nunca como `504` — o que exige que a aplicação emita os trechos e trate a
  exceção do SDK dentro do stream.
- **F3** passa a cobrar estado: o relatório roda em segundo plano e o estado vive em
  memória no processo do `app` (um dicionário com lock). Sobreviver a um reinício do
  `app` com tarefa em andamento está **fora de escopo** (ver README, "Fora de
  escopo"), então não há fila/banco/worker novo no compose — o único serviço extra
  continua sendo o Postgres, já justificado pelo ADR 0001.
- O fallback do gateway (ADR 0002) segue valendo para as três capacidades; na F3 a
  cadeia é percorrida uma vez por lote e, se um lote falhar, o relatório inteiro
  passa a `failed` com motivo (não há relatório parcial).
- O acoplamento não muda: a mudança de modo é uma questão de contrato HTTP, tratada
  em `main.py` e no cliente do gateway; a métrica da `main` fica idêntica à da
  `v2-decoupled`.

## Evidência

Provider em modo normal, pela borda `localhost:8000`:

- F1/F4: `POST` responde `200` em ~1,2 s (dentro dos 3 s).
- F2: `Content-Type: text/event-stream`; primeiro `data: {"chunk": ...}` em 0,84 s
  (≤ 1,5 s); 603 trechos; termina com `event: end` `{"ticket_id": ...}`.
- F2 com `midstream_error` no primário (`claude-fake-large`): 150 trechos e depois
  `event: error` `{"ticket_id": ..., "message": "A geração foi interrompida"}`; o
  `/admin/calls` registra uma única chamada `suggest` no primário com `status=500`
  (o gateway não engole o erro no meio do stream para tentar fallback).
- F3 (dia 2026-08-01): `POST` → `202` em 0,008 s com `Location` e `Retry-After: 5`;
  `status` → `200` `{"state": "running", "progress": "0/137"}` e depois `303 See
  Other` → `Location: /reports/topics/<id>`; o resultado tem `total_tickets = 137`.
- F3 (mês 2026-08-01..31): `POST` → `202`; primeiro `status` mostra
  `progress: "0/5000"` (os 5.000 tickets foram selecionados).
- F3 com os dois providers inteiros em `error_500`: o `status` chega a
  `{"state": "failed", "reason": "Nenhum modelo disponível para esta capacidade"}`
  em ~8 s (≤ 60 s).
