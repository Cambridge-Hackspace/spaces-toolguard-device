"""References for SKiDL tags, from carrier.net: `refs.py K1 J_STOP` -> `K1 J9`.
References are numbered in the order carrier.py makes its parts, so they move
when a part is added; tags do not."""

import re
import sys

tags = {}
for block in re.split(r"\(comp\s*\n", open("carrier.net").read())[1:]:
    tag = re.search(r'\(name "SKiDL Tag"\) "([^"]+)"', block).group(1)
    tags[tag] = re.search(r'\(ref "([^"]+)"\)', block).group(1)
print(" ".join(tags[t] for t in sys.argv[1:]))
