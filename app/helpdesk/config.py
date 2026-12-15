import os

# A única chave que `app/` conhece é a do próprio gateway (não é chave de
# provider). As chaves e os nomes físicos dos providers vivem só no gateway.
GATEWAY_KEY = os.environ["GATEWAY_KEY"]
GATEWAY_BASE_URL = "http://gateway:4000/v1"

# Timeout explícito da chamada ao gateway. Precisa ser maior que o pior caso
# do gateway (timeout de 20 s do provider + fallback ~2 s) e menor que os 30 s
# da borda, para a borda nunca 504 antes do app desistir.
GATEWAY_TIMEOUT = 25.0

MAX_OUTPUT_TOKENS = 2000

TICKETS_FILE = "/data/tickets.jsonl"
TICKETS_PER_CALL = 150
