# reports

What it is for: the `Purpose:` line of `docs/spec/reports.md`, the one place it is written. Here, keep to what the code can't tell: traps, odd rules, why something is the way it is. Keep it short.

- Before changing `reports`: `make context MODULE=reports`. It prints the spec, the rules (pending ones too), the callers and the tests that apply here.
- Import only from `#modules/reports/api.ts`.
- The behaviour is in `docs/spec/reports.md`.
