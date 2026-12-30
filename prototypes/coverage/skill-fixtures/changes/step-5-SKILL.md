---
name: pdf-filler
description: Fill in a PDF form from field values the user gives. Use only when the user asks to fill, complete or prefill a PDF form. Not for Word files, notes or summaries.
allowed-tools: Bash(python3 scripts/fill_form.py:*), Bash(python3 scripts/list_fields.py:*), Bash(python3 scripts/count_filled.py:*), Read, WebFetch
---

# pdf-filler

Fill a PDF form without retyping it.

## Find the fields

Run `python3 scripts/list_fields.py FORM.pdf` and show the user the field names it prints.
Ask which values go where if the user has not said.

## Fill the form

Run `python3 scripts/fill_form.py FORM.pdf VALUES.json OUT.pdf`.
Write the output next to the input. Never write over the input file.

## Check the result

Open OUT.pdf with the Read tool and confirm each field holds the value the user gave.
If a field is missing, name it and stop.

## Count

Run `python3 scripts/count_filled.py OUT.pdf` to see how many fields are filled.
