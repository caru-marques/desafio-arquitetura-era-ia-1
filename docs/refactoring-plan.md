# Plano de refatoração — da `app/` acoplada ao gateway (`v2-decoupled`)

## 1. Objetivo

Refatorar `app/helpdesk/` para que toda chamada a modelo passe por um **gateway**, usando **nomes lógicos** e **uma chave do próprio gateway**, sem as chaves nem os nomes físicos dos providers. O comportamento externo (mesmas rotas, mesmos modos e corpos de resposta) permanece idêntico: a suíte de caracterização passa **sem alteração** entre `v1-coupled` e `v2-decoupled`.

O gateway escolhido é o **LiteLLM Proxy** (imagem `ghcr.io/berriai/litellm`), cujo uso é documentado no próprio `provider-fake/README.md` ("Usando com o LiteLLM Proxy"). Ele expõe uma API OpenAI-compatible, oferece nomes lógicos, chaves virtuais, orçamentos, limites, retries e fallbacks — exatamente o que as Etapas 4 e 5 exigem.

## 2. Estado atual (`v1-coupled`)

Métrica de `metrics/results/v1-coupled.csv` (régua do requisito 3):

| component | ca | ce | i | a | d |
|---|---|---|---|---|---|
| classification | 1 | 3 | 0.75 | 0.00 | 0.25 |
| config | 6 | 0 | 0.00 | 0.00 | 1.00 |
| extraction | 1 | 3 | 0.75 | 0.00 | 0.25 |
| llm | 4 | 1 | 0.20 | 0.00 | 0.80 |
| main | 0 | 5 | 1.00 | 0.00 | 0.00 |
| report | 1 | 4 | 0.80 | 0.00 | 0.20 |
| schemas | 5 | 0 | 0.00 | 0.00 | 1.00 |
| suggestion | 1 | 3 | 0.75 | 0.00 | 0.25 |
| tickets | 1 | 1 | 0.50 | 0.00 | 0.50 |

**Zona de dor** (A < 0.5, I < 0.5 e D ≥ 0.5): `config` (D = 1.00), `llm` (D = 0.80) e `schemas` (D = 1.00). `tickets` fica na fronteira (I = 0.50, D = 0.50).

Leitura do acoplamento:

- **`llm`** é o problema central: um módulo **concreto** (A = 0) que fala direto com os dois providers (OpenAI e Anthropic) e é importado pelas 4 features (Ca = 4). É o "componente concreto e estável" clássico da zona de dor.
- **`config`** concentra as chaves dos providers (`FAKE_OPENAI_KEY`, `FAKE_ANTHROPIC_KEY`), as base URLs e os nomes físicos (`gpt-fake-large`, `claude-fake-large`). É um sorvedouro concreto (Ca = 6, A = 0).
- **`schemas`** são os tipos de valor de domínio (Pydantic) — estáveis por natureza.
- As **features** (`classification`, `extraction`, `suggestion`, `report`) já estão perto da Main Sequence, mas dependem de concreto (`llm` + `config`).

## 3. Arquitetura-alvo

```
main.py (único ponto de composição)
 ├─► gateway.py (cliente concreto do gateway) ──► config.py
 ├─► classification.py ──► interfaces.py (Protocol LLM), schemas.py
 ├─► extraction.py    ──► interfaces.py, schemas.py
 ├─► suggestion.py    ──► interfaces.py, schemas.py
 └─► report.py        ──► interfaces.py, schemas.py, tickets.py ──► config.py
```

Princípios:

1. **Inversão de dependência**: as features dependem de `interfaces.LLM` (um `typing.Protocol`), nunca do cliente concreto do gateway.
2. **Único ponto de composição**: só `main.py` importa o cliente concreto (`gateway.py`) e o injeta nas features.
3. **Um único componente chama o gateway** (`gateway.py`); nenhum componente de feature o importa.
4. **Composição em vez de herança**: o cliente do gateway é uma classe concreta composta por injeção (não há herança a eliminar; a injeção é a escolha deliberada).

## 4. Componentes-alvo e estratégia de cada um

### 4.1 `llm.py` → `gateway.py` (o componente que chama o gateway) — D atual 0.80
- **Problema**: concreto (A = 0) com 4 dependentes (Ca = 4) → zona de dor.
- **Estratégia**: **reduzir `Ca`** (4 → 1) por **inversão de dependência** + **composição**. O módulo deixa de expor funções livres por provider (`call_openai`, `call_anthropic`) e vira um único cliente (`GatewayLLM`) que fala **um só protocolo** (OpenAI-compatible) com o gateway. Importado **apenas** por `main.py`.
- **Efeito**: Ca = 1, Ce = 2 (`config` + `interfaces`) → I = 0.67, D = 0.33 (fora da zona de dor).

### 4.2 `config.py` — D atual 1.00 (estável por natureza)
- **Problema**: sorvedouro concreto de configuração, hoje com chaves/base URLs/nomes físicos dos providers.
- **Estratégia**: **remover** chaves dos providers, base URLs dos providers e nomes físicos de modelo (vão para a configuração do gateway). Restam apenas: URL do gateway, chave **do próprio gateway** (não é chave de provider), caminho do arquivo de tickets, tamanho de lote e `max_tokens`.
- **Efeito**: continua Ca > 0 e A = 0 → permanece na zona de dor **por natureza** (módulo de constantes, sem comportamento). Declarado como exceção no ADR da métrica (Etapa 7).

### 4.3 `schemas.py` — D atual 1.00 (estável por natureza)
- **Estratégia**: **inalterado**. Tipos de valor de domínio (Pydantic) — o contrato consumido por todos. Declarado como exceção no ADR da métrica.

### 4.4 `interfaces.py` (novo) — aumenta `A`
- **Estratégia**: **aumentar `A`** introduzindo a abstração. Define `class LLM(Protocol)` com o único método que as features usam (`complete(capability, task, content) -> str`). Módulo 100% abstrato.
- **Efeito**: A = 1.0, I = 0 → D = 0 (Main Sequence).

### 4.5 Features (`classification`, `extraction`, `suggestion`, `report`)
- **Problema**: dependem de concreto (`llm` + `config`).
- **Estratégia**: **inverter dependência** — passam a receber `LLM` por injeção (não importam o cliente concreto). **Reduzir `Ce`** — deixam de importar `config`, pois o nome físico de modelo desaparece; o nome lógico da capacidade vira constante do próprio módulo. Permanecem concretas, mas fora da zona de dor.
- **Efeito**: Ca = 1, Ce = 2 (features simples) ou Ce = 4 (`report`) → I ≈ 0.67–0.80, D ≈ 0.20–0.33.

### 4.6 `tickets.py` — fronteira (D = 0.50)
- **Estratégia**: **inalterado**. Acesso a dados (lê o arquivo de tickets). I = 0.50 o mantém fora da zona de dor; nenhuma mudança necessária.

### 4.7 `main.py` — composição
- **Estratégia**: **compor em vez de herdar** — `main.py` vira o único ponto de composição: instancia `GatewayLLM` e injeta nas features. Continua I = 1.0 (só dependências de saída).

### 4.8 Capacidades lógicas (nomes que `app/` passa ao gateway)

Cada feature passa ao gateway um **nome lógico** (nunca `gpt-fake-*`/`claude-fake-*`), mapeado na configuração do gateway para um modelo `large`:

| Capacidade lógica | Feature | Tarefa (`TASK:`) | Modelo físico por trás |
|---|---|---|---|
| `classification` | F1 `/tickets/classification` | `classify` | um `large` (OpenAI) |
| `extraction` | F4 `/tickets/extraction` | `extract` | um `large` (OpenAI) |
| `reply-suggestion` | F2 `/tickets/reply-suggestion` | `suggest` | um `large` (Anthropic) |
| `topics-report` | F3 `/reports/topics` | `topics` | um `large` (Anthropic) |

Os nomes exatos e o mapeamento físico são finalizados na configuração do gateway (Etapa 5). A regra aqui: **nenhum nome físico em `app/`** e **um `large` por trás de cada capacidade** (os dois `large` são equivalentes entre si).

## 5. Critério de pronto (baseado na métrica)

Após a refatoração, medir `app/helpdesk/` com `metrics/measure.py` (mesma régua) e gerar `metrics/results/v2-decoupled.csv` + gráfico. Critérios objetivos:

1. **O componente que chama o gateway (`gateway.py`) sai da zona de dor**: I ≥ 0.5 (esperado 0.67, D = 0.33).
2. **Nenhum componente de feature cai na zona de dor** (todos com D < 0.5).
3. **Os únicos componentes ainda na zona de dor são `config` e `schemas`**, declarados como "estáveis por natureza" — exceções justificadas no ADR da métrica (o componente que chama o gateway e os de feature **não** são exceção).
4. **`main.py`** permanece com I = 1.0 (só saída) e **`interfaces.py`** fica na Main Sequence (A = 1, D = 0).
5. **Regras transversais**: `grep -rE "gpt-fake|claude-fake" app/` → vazio; nenhuma chave de provider em `app/`; o cliente do gateway vive num único componente importado só por `main.py`.

Alvo esperado (a confirmar pela medição real no piloto):

| component | ca | ce | i | a | d |
|---|---|---|---|---|---|
| classification | 1 | 2 | 0.67 | 0.00 | 0.33 |
| config | 3 | 0 | 0.00 | 0.00 | 1.00 |
| extraction | 1 | 2 | 0.67 | 0.00 | 0.33 |
| gateway | 1 | 2 | 0.67 | 0.00 | 0.33 |
| interfaces | 5 | 0 | 0.00 | 1.00 | 0.00 |
| main | 0 | 6 | 1.00 | 0.00 | 0.00 |
| report | 1 | 4 | 0.80 | 0.00 | 0.20 |
| schemas | 5 | 0 | 0.00 | 0.00 | 1.00 |
| suggestion | 1 | 2 | 0.67 | 0.00 | 0.33 |
| tickets | 1 | 1 | 0.50 | 0.00 | 0.50 |

## 6. Piloto

**Componente escolhido**: `llm.py` (o componente central concreto, D = 0.80) → substituído por `gateway.py` + `interfaces.py`. Foi o piloto porque era o "componente concreto e estável" da zona de dor e o único cuja mudança valida, de ponta a ponta, as duas hipóteses do plano: (1) o gateway LiteLLM roteia nomes lógicos para o `provider-fake` com saída idêntica; (2) a inversão de dependência + composição tira o cliente concreto da zona de dor.

**Medição antes** (componente-alvo em `v1-coupled`, de `metrics/results/v1-coupled.csv`):

| component | ca | ce | i | a | d |
|---|---|---|---|---|---|
| llm | 4 | 1 | 0.20 | 0.00 | 0.80 |

**Medição depois** (componente substituto, mesmo script `metrics/measure.py` sobre `app/helpdesk/`):

| component | ca | ce | i | a | d |
|---|---|---|---|---|---|
| gateway | 1 | 2 | 0.67 | 0.00 | 0.33 |

**Tabela completa depois do piloto** (a tabela completa do "antes" está na seção 2):

| component | ca | ce | i | a | d |
|---|---|---|---|---|---|
| classification | 1 | 2 | 0.67 | 0.00 | 0.33 |
| config | 3 | 0 | 0.00 | 0.00 | 1.00 |
| extraction | 1 | 2 | 0.67 | 0.00 | 0.33 |
| gateway | 1 | 2 | 0.67 | 0.00 | 0.33 |
| interfaces | 5 | 0 | 0.00 | 1.00 | 0.00 |
| main | 0 | 6 | 1.00 | 0.00 | 0.00 |
| report | 1 | 4 | 0.80 | 0.00 | 0.20 |
| schemas | 5 | 0 | 0.00 | 0.00 | 1.00 |
| suggestion | 1 | 2 | 0.67 | 0.00 | 0.33 |
| tickets | 1 | 1 | 0.50 | 0.00 | 0.50 |

Leitura: o cliente concreto saiu da zona de dor (D 0.80 → 0.33; Ca 4 → 1) sem criar nenhuma feature na zona de dor; a nova abstração `interfaces` ficou na Main Sequence (A = 1.00, D = 0). Os únicos componentes ainda na zona de dor são `config` e `schemas`, as exceções "estáveis por natureza" previstas na seção 4. A suíte de caracterização passou sem alteração (8/8), confirmando que o roteamento pelo gateway preserva o comportamento externo.

## 7. Revisão

O que mudou do plano original, com base no piloto/medição:

1. **Destino do `parse_json` (não previsto no plano).** O `llm.py` da v1 expunha um helper `parse_json` usado por `classification`, `extraction` e `report`. O plano não dizia para onde ele iria após remover o `llm.py`. Decisão do piloto: **inline `json.loads`** em cada feature. Por quê: mantém `schemas.py` inalterado (seção 4.3), mantém `interfaces.py` como abstração pura (A = 1.00, sem implementação), e evita criar um componente utilitário novo — o que preserva a tabela-alvo (Ce das features em 2/2/4) sem perda de legibilidade.

2. **`max_tokens` unificado no cliente do gateway.** Na v1, só o caminho Anthropic passava `max_tokens`; o caminho OpenAI não passava. No cliente único do gateway, `max_tokens` é passado para **todas** as capacidades. Por quê: as capacidades roteadas para o provider Anthropic exigem `max_tokens`, e passar `2000` também para as roteadas à OpenAI é inofensivo (sem truncamento). A suíte (8/8) confirmou saída idêntica.

3. **`report.py` ainda importa `config`.** A seção 4.5 dizia que as features "deixam de importar `config`"; o piloto confirmou que isso vale para as três features simples, mas **não** para `report`, que continua lendo `config.TICKETS_PER_CALL` no laço de lotes. A tabela-alvo da seção 5 já refletia isso (Ce = 4); a redação da seção 4.5 é que estava imprecisa.

4. **`anthropic` ficou como dependência não usada em `requirements.txt`.** O cliente do gateway usa só `openai`; o SDK `anthropic` deixou de ser importado por `app/`. Mantido por ora: remover é limpeza opcional, não afeta a régua nem o comportamento. Pode ser removido numa passada de limpeza sem risco.

## 8. Handoff do agente

**O que foi entregue ao agente.** O agente de IA (Claude Code) recebeu como contrato de trabalho as seções 1–5 deste documento — o objetivo (seção 1), o estado atual com a métrica de `v1-coupled` (seção 2), a arquitetura-alvo (seção 3), a estratégia de cada componente-alvo (seção 4) e o critério de pronto baseado na métrica (seção 5) — mais as regras transversais do plano de desenvolvimento: nenhum nome físico (`gpt-fake-*`/`claude-fake-*`) e nenhuma chave de provider (`FAKE_OPENAI_KEY`/`FAKE_ANTHROPIC_KEY`) em `app/`; não alterar `provider-fake/`, `edge/` nem `data/`; não alterar a suíte de caracterização; e toda chamada a modelo passa pelo gateway, com nome lógico e chave do próprio gateway.

**O que o agente produziu.** A refatoração de `app/helpdesk/`: `llm.py` removido; criados `gateway.py` (único cliente do gateway, importado só por `main.py`) e `interfaces.py` (`class LLM(Protocol)`); `config.py` reduzido a URL/chave do gateway + tickets/lote/`max_tokens`; `classification`, `extraction`, `suggestion` e `report` passaram a receber `LLM` por injeção; `main.py` virou o único ponto de composição.

**Como o resultado foi aceito (ou seria rejeitado).** Duas portas de verificação, as mesmas do critério de pronto:

1. **Testes** — a suíte de caracterização (`tests/characterization/`, via HTTP na borda) é o contrato de comportamento: precisa passar **sem nenhuma alteração** em relação a `v1-coupled` (mesmos status e corpos/valores fixados). Resultado: **8/8**.
2. **Métrica** — `metrics/measure.py` (mesma régua) sobre `app/helpdesk/`, comparando o antes (`v1-coupled.csv`, seção 2) com o depois. Critério de aceite: `gateway.py` fora da zona de dor (I ≥ 0.5) e nenhum componente de feature na zona de dor; só `config`/`schemas` permanecem como exceções "estáveis por natureza". Resultado medido: `gateway` com D 0.80 → 0.33 (Ca 4 → 1), `interfaces` na Main Sequence (A = 1.00, D = 0) e as features com D < 0.5 — igual à tabela-alvo da seção 5.

A produção do agente seria **rejeitada** e devolvida para ajuste se qualquer teste falhasse, se o `grep` das regras transversais acusasse nome físico ou chave de provider em `app/`, ou se a métrica não atingisse o critério de pronto. O que de fato divergiu do plano original nesse ciclo está registrado na seção 7 (Revisão).
