import os

# A única chave que `app/` conhece é a do próprio gateway (não é chave de
# provider). As chaves e os nomes físicos dos providers vivem só no gateway.
GATEWAY_KEY = os.environ["GATEWAY_KEY"]
GATEWAY_BASE_URL = "http://gateway:4000/v1"

MAX_OUTPUT_TOKENS = 2000

TICKETS_FILE = "/data/tickets.jsonl"
TICKETS_PER_CALL = 150
