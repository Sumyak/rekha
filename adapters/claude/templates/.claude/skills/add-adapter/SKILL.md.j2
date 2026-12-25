---
name: add-adapter
description: "Use when connecting an outside service (an API, a payment provider, email, storage) or any network call."
---

# Add an adapter

1. **Scaffold:** `make new-adapter MODULE=<module> NAME=<service>` writes a real one and a fake in `backend/modules/<module>/adapters.py`, the only place network calls may be. A service the owner hasn't named, and that gets people's data or costs money, is theirs to agree to first.
2. **The fake first:** tests and local runs never call the real service. Test a timeout, an error answer and a repeated call against the fake.
3. **The real one:** a timeout on every call; retry only what is safe to repeat; turn the service's errors into the module's own.
4. **Something that changes the outside** takes an `idempotency_key` and passes it on. Where a rule guards it, only that rule's gateway file uses the adapter (`docs/rules.md`).
5. **Keys** are read only through `backend/config/env.py`; list their names, never values, in `docs/deploy.md`. If one is missing, ask the owner to set it, never for the key itself.
