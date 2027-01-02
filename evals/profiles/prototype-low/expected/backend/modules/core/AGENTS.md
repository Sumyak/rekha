# core

Shared plumbing every module may use: the clock, the base class for outside services, events, the append-only guard and, where organisations share the app, organisation scoping. It sits at the bottom of the layer map and imports no other module.

- Before changing `core`: `make context MODULE=core`. It prints the spec, the rules (pending ones too), the callers and the tests that apply here.
- Import only from `modules.core.api`.
- Ask for the time with `now()` and `today()`; never call `datetime.now()` elsewhere. Tests move the clock with `time_machine`. `today()` follows `TIME_ZONE`, which is UTC until it is set: before the first feature that counts by day or month, ask the owner for the product's time zone, and make it the default in `backend/config/settings/base.py`.
- An adapter needs a real class and a `fake()`; `Adapter.build()` picks the fake in tests and local runs.
- Events are synchronous: a failing handler raises to whoever called `notify`. A module's subscribers live in `<module>/handlers.py`, which `apps.py` loads in every process.
- An uploaded file is a plain `models.FileField()`: it is kept in the database (`files/storage.py`), so a release doesn't lose it. Replacing one is `record.photo = upload` and `save()`; a file that no record's `FileField` holds is deleted within two days, so keep its name nowhere else. It has no address: an endpoint finds the record as this user may, then returns `send_file(record.photo, name)`.
- Where the app holds health data, a table about a person is a `SensitiveModel` (the module `seen` in `core`): every row of it that a request reads is written down with who read it. So read rows (`.only(...)`, `.select_related(...)`), not loose columns (`.values(...)`, raw SQL), which are refused; for numbers about a whole group, `with unnamed("why"):`.
- Every log line passes through `logging.py`'s filter, which masks emails and phone numbers. Still log ids, never a person's details; `mask()` hides them where text must be shown.
- A table whose rows never change or get deleted gets `AppendOnly("module.Model")` in its migration, after the table is made: a Postgres trigger then refuses every UPDATE, DELETE and TRUNCATE. A correction is a new row pointing to the old one.
- `append_only.py`, `apps.py`, `files/` and, where organisations share the app, the organisation guard (scoping.py) are Rekha's: change them only when the owner asked for it.
- Where organisations share the app (the organisation rule in `docs/rules.md`, if this repo has one):
  - Every model outside accounts and core subclasses `ScopedModel` (with `class Meta(ScopedModel.Meta)` if it has a Meta). Its queries run inside `with scoped(organisation):`; work across organisations goes in `with unscoped("why"):`, which is logged. `ScopedModel` names `accounts.Organisation` by label only.
  - While a route answers somebody who is signed in, only their own organisation opens: `unscoped` and another organisation's `scoped` are refused, through any helper, and `User.objects` and `Organisation.objects` give their own. A page that is meant to read across (a head office's totals) says so on its own route, `auth=require_screen("earnings", across=True)`, with the owner's decision (`docs/decisions/README.md`) and a test that nobody else gets it. Somebody above the organisations is a user with no organisation.
  - Inside the scope, finish the work: read the rows (`list(...)`), follow their keys, and never `yield` there. A query, or a key followed, after the block is refused. Deleting a user or an organisation needs a scope too, since it looks for their rows.
  - A key from a scoped model to a shared table (a user, an organisation) is hidden: `related_name="+"`. Find the rows from the scoped side: `Order.objects.filter(buyer=user)`.
