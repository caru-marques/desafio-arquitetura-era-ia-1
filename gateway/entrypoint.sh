#!/bin/sh
# Inicializa o gateway LiteLLM e, assim que ele responde, cria as chaves
# virtuais de governança (idempotente). Mantém o litellm em foreground para o
# container continuar vivo — assim o `docker compose up --wait` enxerga o
# serviço `gateway` como saudável e não há um serviço one-shot separado.
litellm "$@" &
pid=$!

# Encaminha sinais de parada ao litellm (docker compose stop/restart).
trap 'kill -TERM "$pid" 2>/dev/null || true' TERM INT

# create_keys.py já espera o gateway ficar saudável antes de criar as chaves.
# Falha aqui não derruba o gateway: o app só precisa da master key.
if ! GATEWAY_URL="http://127.0.0.1:4000" python /gateway/create_keys.py; then
    echo "aviso: criacao das chaves de governanca falhou" >&2
fi

wait "$pid"
