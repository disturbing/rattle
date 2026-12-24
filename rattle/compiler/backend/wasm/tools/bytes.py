#!/usr/bin/env python3
"""bytes.py OUTPUT FILE: writes the list of bytes that `antt nf` printed as a binary file."""
import re
import sys

text = open(sys.argv[1], encoding='utf-8').read()
body = text.split('=', 1)[1] if '=' in text else text
numbers = [int(n) for n in re.findall(r'(?<![\w.])[0-9]+(?![\w.])', body)]
if not numbers or any(n > 255 for n in numbers):
    sys.exit('error: the output is not a list of bytes: ' + text[:200])
open(sys.argv[2], 'wb').write(bytes(numbers))
