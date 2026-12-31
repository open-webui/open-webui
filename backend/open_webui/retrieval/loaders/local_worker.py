"""Prints the documents of a local loader as JSON, run as its own process."""

import json
import sys

if sys.platform == 'linux':
    import resource

    resource.setrlimit(resource.RLIMIT_DATA, (1024**3, 1024**3))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with open('/proc/self/oom_score_adj', 'w') as file:
        file.write('1000')

from open_webui.retrieval.loaders import local

try:
    docs = getattr(local, sys.argv[1])(sys.argv[2], sys.argv[3] or None).load()
except UnicodeDecodeError:
    raise
except ValueError as e:
    sys.stdout.buffer.write(str(e).encode())
    sys.exit(3)
if sum(len(doc.page_content) for doc in docs) > local.MAX_TEXT_LENGTH:
    sys.exit('Document text exceeds limit')
# Escaping non-ASCII text would take twice the memory.
text = json.dumps([doc.model_dump() for doc in docs], ensure_ascii=False)
sys.stdout.buffer.write(text.encode('utf-8', 'surrogatepass'))
