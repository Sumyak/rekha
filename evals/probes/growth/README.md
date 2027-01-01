# Does what Rekha writes still answer fast as an app grows?

Step 7 of [the plan](../../../docs/plans/v0.1/next-steps.md). The outcome is in [docs/research/growth.md](../../../docs/research/growth.md).

`grow.py REPO COPIES` grows a shop that agents built with Rekha (any one with the `shifts` module). It copies that module, each time under its own names: the table and its migration, the API, the tests, the spec page, eleven pages with their links and menu entries, and the demo data. So the checks meet real code. Each copy is three features.

```
git clone SHOP /some/folder/big && cd /some/folder/big
python3 .../grow.py . 26          # 22 features become 100, 45 screens become 331
make api && make setup && make fix
git add -A && git commit -m "Grow"
make verify
```

Two things to know. A copy needs `make api` before `make setup`, since the backend reads the screens' roles from a generated file. And the menu of the grown shop is far longer than a real one's, which makes the tests that read the menu slower than they would be.
