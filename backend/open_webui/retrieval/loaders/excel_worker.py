"""Prints the text of every sheet of a workbook, run as its own process."""

import re
import sys

if sys.platform == 'linux':
    import resource

    resource.setrlimit(resource.RLIMIT_DATA, (1024**3, 1024**3))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with open('/proc/self/oom_score_adj', 'w') as file:
        file.write('1000')

import pandas as pd

MAX_TEXT_LENGTH: int = 100 * 1024 * 1024

xls = pd.ExcelFile(sys.argv[1], engine='calamine')
text_parts = []
for sheet_name in xls.sheet_names:
    df = pd.read_excel(xls, sheet_name=sheet_name)
    text_parts.append(f'Sheet: {sheet_name}\n{df.to_string(index=False)}')
text = '\n\n'.join(text_parts)
if len(text) > MAX_TEXT_LENGTH:
    text = re.sub(' {2,}', '  ', text)
if len(text) > MAX_TEXT_LENGTH:
    sys.exit('Spreadsheet text exceeds limit')
sys.stdout.buffer.write(text.encode())
