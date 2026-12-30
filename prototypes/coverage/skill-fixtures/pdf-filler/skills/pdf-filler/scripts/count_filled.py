#!/usr/bin/env python3
"""Count filled fields. Made-up example."""
import sys
print(open(sys.argv[1], "rb").read().count(b"/V ("))
