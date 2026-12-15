"""The guards: plain scripts that read an agent's tool call and decide (sections 05 and 07).

Agent-neutral and standard library only. Copied into every rendered repo as tools/guard/; the agent's
hook shims (.claude/hooks/) call hook.py. Configured by tools/guard/config.toml (from the rules) and
tools/guard/stack.toml (the stack's paths and commands, from the pack).
"""
