#!/usr/bin/env python3
"""Flatten a filled form so fields cannot be edited. Made-up example."""
import subprocess
import sys

subprocess.run(["qpdf", "--flatten-annotations=all", sys.argv[1], sys.argv[2]], check=True)
