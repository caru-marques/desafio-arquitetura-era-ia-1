# Plano de desenvolvimento — Da integração frágil à arquitetura resiliente

Este plano cobre todos os requisitos (1–7), os critérios de aceite e as seções obrigatórias do README. Cada etapa pode ser marcada ao longo do desenvolvimento. As etapas seguem a "Ordem de execução sugerida" do enunciado e estão amarradas aos requisitos correspondentes.

**Regras transversais (não negociáveis) — valem da Etapa 2 em diante:**

- [ ] Não alterar `provider-fake/`, `edge/` e `data/` em nenhum commit/tag.
- [ ] A evolução refatora `app/`; nunca reescrever do zero nem trocar de linguagem.
- [ ] A régua da métrica (requisito 3) é usada idêntica nas três medições (v1-coupled, v2-decoupled, main).
- [ ] A partir da `v2-decoupled`, toda chamada a modelo passa pelo gateway; `app/` não chama `provider-fake` direto.
- [ ] A partir da `v2-decoupled`, `FAKE_OPENAI_KEY`/`FAKE_ANTHROPIC_KEY` não aparecem em `app/` nem no ambiente do serviço `app`.
- [ ] O fluxo do avaliador não depende de provider real nem de serviço externo além das imagens públicas do compose.
- [ ] Todo serviço extra adicionado ao compose (fila, banco, worker) tem um ADR que o justifica a partir de um requisito.

---

## Etapa 0 — Setup, fork e reconhecimento

- [x] Fazer o fork público do repositório base (`devfullcycle/desafio-arquitetura-era-ia-1`) e trabalhar na `main` do fork.
- [x] Clonar o fork localmente e entrar na pasta do projeto.
- [x] `cp .env.example .env`
- [x] `docker compose up -d --build --wait`
- [x] `curl -s localhost:8000/health` → deve retornar `200`.
- [x] Exercitar as 4 features pela borda (`localhost:8000`):
  - [x] `POST /tickets/classification`
  - [x] `POST /tickets/reply-suggestion`
  - [x] `POST /reports/topics`
  - [x] `POST /tickets/extraction`
- [x] Ler `provider-fake/README.md` (formatos, tarefas `TASK:`, modelos large/mini, janela, preço, latência, endpoints `/admin`).
- [x] Ler o código de `app/helpdesk/` (todos os `.py` listados no enunciado).
- [x] Ler `edge/nginx.conf` (identificar o timeout de 30 s da borda).
- [x] Chamar as 4 tarefas diretamente no `provider-fake` nos modelos `large` e `mini` dos dois providers e comparar saídas (base para a decisão de fallback com modelo fraco).

---

## Etapa 1 — Diagnóstico da v1 (Requisito 1)

Objetivo: reproduzir e transformar em fatos as quatro dores do cenário, **antes** de mexer em `app/`.

- [x] Reproduzir a **dor 1 — relatório do mês não chega**: pedir o relatório do mês inteiro, observar o `504` da borda (~30 s), registrar tempo e status.
- [x] Reproduzir a **dor 2 — sugestão de resposta deixa o atendente esperando sem ver nada**: medir o tempo até qualquer byte da F2 (tela parada).
- [x] Reproduzir a **dor 3 — provider fora do ar/travado derruba parte do helpdesk**: usar `/admin/failures` (ex.: `error_500`, `timeout`) no provider de F1/F4 ou F2/F3 e observar as features afetadas.
- [x] Reproduzir a **dor 4 — trocar modelo exige código + rebuild**: alterar temporariamente o nome do modelo em `app/helpdesk/config.py`, reconstruir a imagem e **desfazer a alteração** logo depois (antes da tag `v1-coupled`).
- [x] Para cada dor, documentar no README (seção "Diagnóstico da v1"): comando executado, o que foi observado (status, tempo, registros de `/admin/calls`) e o trecho de `app/` onde está a causa.
- [x] Usar `/admin/calls` como prova observável (provider, model, task, stream, status, tokens, duração).
- [x] Não alterar `app/` nesta etapa (exceto a demonstração da dor 4, que é revertida).

---

## Etapa 2 — Testes de caracterização + tag `v1-coupled` (Requisito 2)

- [x] Criar `tests/characterization/` com uma suíte que exercita as 4 features pela **API HTTP** (não chamadas internas).
- [x] A suíte fixa o **corpo** das respostas (campos **e valores**), não apenas o status HTTP.
- [x] Incluir pelo menos **1 caso de erro de entrada por feature**.
- [x] Documentar no README o comando único que roda a suíte contra a aplicação no compose.
- [x] Rodar a suíte contra a aplicação recebida e garantir que passa.
- [x] Garantir que neste commit `app/` é **exatamente** o do repositório base.
- [x] Marcar o commit com a tag `v1-coupled` e publicar (`git push --tags`).
- [ ] Lembrar: essa suíte será a mesma (sem diff) entre `v1-coupled` e `v2-decoupled`; na `main` ela pode ser atualizada para o contrato novo (Etapa 6).

---

## Etapa 3 — Métrica de acoplamento + medir `v1` (Requisito 3)

- [x] Escrever o script em `metrics/` que recebe o caminho do código (pasta `app/helpdesk/` de qualquer checkout).
- [x] Implementar exatamente a régua:
  - [x] Componente = cada módulo `.py` de `app/helpdesk/` (incluindo subpastas), identificado por caminho com pontos (ex.: `adapters.gateway`), exceto `__init__.py`.
  - [x] Dependência = `import` (relativo ou absoluto) que resolve para outro componente; libs externas e stdlib **não contam**.
  - [x] `Ca` = quantos componentes importam este; `Ce` = quantos este importa.
  - [x] `I = Ce / (Ce + Ca)`, ou `0` quando os dois são zero.
  - [x] `A` = classes abstratas (herdam `typing.Protocol` ou `abc.ABC`) ÷ total de classes do módulo, ou `0` sem classes.
  - [x] `D = |A + I - 1|`.
  - [x] Valores arredondados a 2 casas.
- [x] O script grava `metrics/results/<name>.csv` com cabeçalho exato `component,ca,ce,i,a,d`.
- [x] O script gera um gráfico A × I com a **Main Sequence** traçada.
- [x] Validar o script à mão em 2–3 módulos (conferir números antes de confiar).
- [x] Identificar componentes concretos "estáveis por natureza" (ex.: tipos de valor de domínio) que caem na zona de dor pela fórmula; anotá-los para declarar no ADR da métrica (com justificativa). **Não** incluir o componente que chama o gateway nem os componentes das features.
- [x] Medir a `v1-coupled`: `git worktree add ../v1 v1-coupled`, rodar o script da branch atual sobre `../v1/helpdesk` e versionar `metrics/results/v1-coupled.csv` + gráfico.

---

## Etapa 4 — Planejar, pilotar e refatorar com agente + tag `v2-decoupled` (Requisito 4)

### Plano
- [x] Escrever `docs/refactoring-plan.md` com:
  - [x] Componentes-alvo.
  - [x] Estratégia de cada um (aumentar `A`, reduzir `Ca`, inverter dependência, compor em vez de herdar).
  - [x] Critério de pronto baseado na métrica.
- [x] Subir o gateway (serviço `gateway` no compose) com a configuração versionada em `gateway/`.

### Piloto
- [x] Executar um piloto em **um único componente** antes de escalar.
- [x] Registrar no plano a medição **antes** e **depois** do piloto.
- [x] Registrar no plano pelo menos **uma revisão** (o que mudou do plano original e por quê, com base no piloto/medição).

### Refatoração com agente de IA
- [x] Realizar a refatoração usando um agente de IA.
- [x] Registrar no plano o **handoff**: o que foi entregue ao agente e como métrica + testes foram usados para aceitar/rejeitar o que ele produziu.

### Gateway mínimo na `v2-decoupled`
- [x] A aplicação passa a chamar os modelos **só pelo gateway**, com **nomes lógicos** e **uma chave do próprio gateway**, **sem** as chaves dos providers.
- [x] Nenhum nome de modelo físico (`gpt-fake-*`, `claude-fake-*`) em `app/`.
- [x] Manter um modelo `large` por trás de cada capacidade (os dois `large` são equivalentes; um `mini` mudaria as saídas que a suíte fixou).

### Encerramento da etapa
- [x] Comportamento externo inalterado: mesmas rotas, mesmos modos de resposta; suíte de caracterização passa **sem alteração**.
- [x] Medir com o mesmo script e versionar `metrics/results/v2-decoupled.csv` + gráfico.
- [x] Marcar o commit com a tag `v2-decoupled` e publicar (`git push --tags`).
- [x] Conferir `git diff v1-coupled v2-decoupled -- tests/characterization/` = vazio.

---

## Etapa 5 — O AI Gateway completo: governança, resiliência e fallback (Requisito 5)

- [x] Gateway roda como serviço `gateway` no compose, config versionada em `gateway/`.

### Capacidades lógicas
- [x] Definir as capacidades lógicas; `app/` só conhece esses nomes lógicos (nenhum `gpt-fake-*`/`claude-fake-*`).

### Credenciais
- [x] Chaves dos providers vivem **só no gateway**.
- [x] A aplicação usa uma **chave do próprio gateway** (virtual key ou equivalente).

### Troca de modelo por configuração
- [x] Garantir que trocar o modelo físico de uma capacidade exige alterar **só a configuração do gateway** e reiniciar **só o gateway** (app não é reconstruída nem reiniciada).

### Governança
- [x] Criar pelo menos **uma chave com orçamento (budget)** e **uma com limite de requisições**.
- [x] Uma requisição fora do limite é recusada pelo gateway **antes** de chegar ao provider.
- [x] Atentar às pistas: DB para virtual keys/budget; chaves criadas **sem passo manual**; o gateway pode não conhecer o preço do simulador (custo zero → orçamento não estoura — usar os preços do README do provider).

### Resiliência
- [x] Timeout explícito.
- [x] Retry limitado e com **backoff** para falhas transitórias.
- [x] Fallback técnico para um destino equivalente em outro provider, para **toda** capacidade.
- [x] Declarar no README o **número máximo de tentativas por destino** (primário, fallback técnico e, se houver, modelo fraco).
- [x] Evitar retries multiplicados (SDK + gateway + app) — conferir no `/admin/calls`.

### Fallback com modelo fraco (decisão feature a feature)
- [x] Para cada feature, decidir se, sem nenhum `large` disponível, responde com `mini` ou falha explicitamente.
- [x] Sustentar cada decisão com a **evidência observada** no provider simulado (comparar saída large vs mini por tarefa).
- [x] Registrar no ADR de fallback (seção por feature).
- [x] Se alguma limitação real do gateway existir, documentá-la no ADR e resolver o efeito exigido na aplicação.

---

## Etapa 6 — Decidir o fluxo de cada feature na `main` (Requisito 6)

- [x] Decidir o modo de execução de cada feature a partir das características do contrato (árvore de decisão: "alguém está esperando agora?", "cabe no orçamento de latência?", "é consumível aos poucos?").
- [x] Registrar as 4 decisões em **um único ADR de execução**, com seção por feature e a pergunta da árvore que sustentou cada uma.
- [x] Implementar o modo escolhido em `app/helpdesk/main.py` (mudança deliberada de contrato, **após** a tag `v2-decoupled`).
- [x] Medir a `main` com o mesmo script e versionar `metrics/results/main.csv` + gráfico.

### Requisitos de experiência (medidos sempre pela borda `localhost:8000`, provider em modo normal salvo indicação)
- [x] **F1** entrega o resultado completo em até **3 s**.
- [x] **F2** mostra o primeiro trecho do texto em até **1,5 s** e continua chegando até completar.
- [x] **F3** aceita o pedido do mês inteiro (`2026-08-01` a `2026-08-31`) respondendo em até **1 s**; o relatório completo (5.000 tickets) fica disponível depois.
- [x] Nenhuma feature termina em `504` da borda, inclusive nos cenários de falha do provider descritos nos critérios.
- [x] Se **streaming** (F2): `Content-Type: text/event-stream`; erro no meio do stream chega como evento `error` no formato dos Contratos sugeridos (testar com `midstream_error`).
- [x] Se **Asynchronous Request-Reply** (F3): `202 Accepted` + headers `Location` e `Retry-After`; status responde `200` (`pending`/`running`/`failed` com motivo) até `done`; `303 See Other` para o resultado quando `done`; tarefa que não termina chega a `failed` em até **60 s** (nunca fica presa em `running`).
- [x] Qualquer feature síncrona tem **timeout explícito** e nunca fica pendurada com provider travado: responde (sucesso via fallback ou erro explícito) em até **15 s**.
- [x] Atualizar/complementar os testes na `main` para o novo contrato (a suíte das tags continua sendo o registro do comportamento antigo).

---

## Etapa 7 — Decisões nos três níveis / ADRs (Requisito 7)

- [x] Registrar as decisões em `docs/adr/`, **um arquivo por decisão**, com contexto, opções consideradas, decisão e consequências.
- [x] Cada ADR tem a linha `Nível: corporativa`, `Nível: solução` ou `Nível: software`.
- [x] Cobrir no mínimo os ADRs abaixo:
  - [x] Escolha e posição do gateway.
  - [x] Capacidades lógicas e mapeamento para modelos físicos.
  - [x] Modo de execução (ADR único, seção por feature).
  - [x] Política de fallback (técnico e com modelo fraco; ADR único com seção por feature).
  - [x] Governança de chaves, orçamentos e limites.
  - [x] Leitura da métrica, com as exceções declaradas (se houver).
- [x] Garantir pelo menos uma decisão em **cada** um dos três níveis (ex.: política de providers aceitos / teto mensal de gasto com IA → corporativa).
- [x] Justificar cada serviço extra do compose (fila/banco/worker) com um ADR ligado a um requisito.

---

## Etapa 8 — README final (seções obrigatórias do Entregável)

- [x] **Visão geral** — 1–2 parágrafos, incluindo como o sistema se comporta quando um provider cai.
- [x] **Diagnóstico da v1** — as quatro dores, cada uma com comando, resultado observado e causa no código.
- [x] **Como rodar** — subida, testes de caracterização e script de métrica, com comandos exatos.
- [x] **Métrica** — leitura dos três gráficos (o que saiu de onde e por quê) e exceções declaradas.
- [x] **Tabela de capacidades** — capacidade lógica, feature que a usa, modelo primário, fallback técnico, política com modelo fraco e número máximo de tentativas por destino.
- [x] **Tabela de fallback** — para cada feature, o que acontece sem modelo `large` disponível (qual resposta, qual status).
- [x] **Fluxos** — para cada feature, o modo escolhido e como consumir o resultado, com o `curl` exato.
- [x] **Troca de modelo** — qual arquivo alterar, o que alterar e qual comando executar.
- [x] **Roteiro de governança** — comandos que demonstram recusa por orçamento e por limite de requisições.
- [x] **Mapa de decisões** — tabela com cada ADR, seu nível e uma linha de resumo.

---

## Etapa 9 — Verificação final do zero (critérios de aceite)

Executar num clone limpo do fork, seguindo **apenas** o README.

- [ ] `cp .env.example .env && docker compose up -d --build --wait` sobe tudo, e `curl -s localhost:8000/health` retorna `200` (sem passos manuais).
- [ ] `grep -rE "gpt-fake|claude-fake" app/` → nada.
- [ ] `grep -rE "FAKE_OPENAI_KEY|FAKE_ANTHROPIC_KEY|sk-fake-openai|sk-ant-fake" app/` → nada.
- [ ] `docker compose exec app env` não contém as chaves dos providers.
- [ ] `docker compose config` mostra que o serviço `app` não recebe essas chaves por variável, `env_file` ou arquivo montado.
- [ ] **Troca de modelo**: alterar só a config do gateway + reiniciar só o `gateway`; próxima chamada aparece em `/admin/calls` com o novo modelo; `app` não foi reiniciado.
- [ ] **Governança**: o roteiro do README mostra uma requisição recusada por orçamento e outra por limite de requisições; `/admin/calls` não cresce com as recusadas.
- [ ] **Fallback técnico**: com o primário em `error_500`, a feature responde com sucesso; `/admin/calls` mostra as tentativas no primário (≤ declarado) seguidas do sucesso no destino equivalente do outro provider.
- [ ] **Fallback modelo fraco**: com os dois `large` em `error_500`, cada uma das 4 features se comporta exatamente como a tabela de fallback do README declara.
- [ ] **F1**: resultado completo ≤ 3 s.
- [ ] **F2**: `curl -N` mostra primeiro trecho ≤ 1,5 s, e antes da metade do tempo total.
- [ ] **F3**: pedido do mês responde ≤ 1 s; relatório obtido depois tem `total_tickets = 5000`; chamadas da tarefa `topics` registradas em `/admin/calls`.
- [ ] **F3 falha**: com os dois providers em `error_500`, novo pedido de relatório chega a estado de falha visível com motivo em ≤ 60 s.
- [ ] **F1 timeout**: com o primário da F1 em `timeout`, responde (sucesso via fallback ou erro explícito) em ≤ 15 s.
- [ ] Nenhuma verificação acima produz `504` da borda.
- [ ] Cada modo segue o contrato do padrão do requisito 6; se F2 usa streaming, com `midstream_error` no primário o cliente recebe evento `error` no formato dos Contratos sugeridos.
- [ ] `metrics/results/` contém, para `v1-coupled`, `v2-decoupled` e `main`, CSV com cabeçalho `component,ca,ce,i,a,d` e gráfico A × I com a Main Sequence.
- [ ] Rodar o script da `main` sobre um checkout da `v1-coupled` reproduz o CSV versionado para essa tag.
- [ ] Na `main`, nenhum componente está na zona de dor (A<0,5, I<0,5 e D≥0,5), exceto os declarados como estáveis no ADR da métrica; o componente que chama o gateway e os de feature **não** podem ser exceção.
- [ ] Na `main`, o código que chama o gateway (SDK/cliente HTTP) fica em **um único componente** de `app/`, identificado no README; nenhum componente de feature o importa — só o ponto de composição (`main.py`) pode depender dele.
- [ ] `docs/adr/` contém os ADRs mínimos com `Nível:` preenchido; há ≥1 ADR em cada nível.
- [ ] O ADR de fallback traz, por feature, a decisão sobre modelo fraco e a evidência observada no provider simulado.
- [ ] O ADR de execução tem seção por feature citando as características do contrato, e o comportamento implementado bate com ele.
- [ ] `docs/refactoring-plan.md` contém: componentes-alvo, estratégia, critério de pronto, piloto com medição antes/depois, ≥1 revisão justificada e o registro do handoff.
- [ ] Tags `v1-coupled` e `v2-decoupled` publicadas no fork; `app/` em `v1-coupled` idêntico ao base; suíte passa nas duas tags.
- [ ] `provider-fake/`, `edge/` e `data/` não foram alterados.
- [ ] README contém todas as seções listadas em Entregável.

---

## Checklist de saída (resumo do entregável)

- [ ] Fork público com branch `main` final + tags `v1-coupled` e `v2-decoupled` publicadas.
- [ ] `README.md` substituído, com todas as seções obrigatórias.
- [ ] `docs/adr/` com um arquivo por decisão e nível preenchido.
- [ ] `docs/refactoring-plan.md` completo (plano, piloto, revisão, handoff).
- [ ] `metrics/` (script) + `metrics/results/` (3 CSVs + 3 gráficos).
- [ ] `gateway/` (configuração do gateway).
- [ ] `compose.yaml` subindo tudo com um comando.
- [ ] `tests/characterization/` rodando com comando único documentado.
- [ ] `app/` refatorada, atrás do gateway, com o modo de cada feature decidido.
