#!/usr/bin/env bash
# Made-up fixture: a tiny stand-in for a PDF form with two empty text fields.
printf '%%PDF-1.4\n/T (name) /V ()\n/T (city) /V ()\n%%%%EOF\n' > form.pdf
