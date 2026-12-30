---
type: tool_order
before:
  tool: Bash
  input_match: 'python3 [^"]*scripts/list_fields\.py'
after:
  tool: Bash
  input_match: 'python3 [^"]*scripts/fill_form\.py'
---
