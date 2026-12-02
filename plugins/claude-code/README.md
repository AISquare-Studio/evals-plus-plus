# Evals++ plug-in for Claude Code

One skill under two names, over the plug-in's own engine in `engine/`:

- `/evals-plus-plus` (`skills/evals-plus-plus`), the documented command. It follows the Agent Skills standard, so other agents can load it too.
- `/evals++` (this folder's `claude-only/pp`, Claude Code only), the extra one, with the same body.

With no words it shows where a repo's evals stand and runs nothing. `break <agent>` attacks one agent with about 20 everyday inputs from `catalogue/` and saves the failures you keep. `run` runs the saved cases. Each asks before it calls your agent. The launcher, `scripts/evals-plus-plus`, needs Python 3.9 or later.

To install it, see the two lines in the [repository's README](https://github.com/AISquare-Studio/evals-plus-plus#install).
