# The shop

Our copy of pretix, an open-source ticket shop. We sell tickets for small theatres and clubs with it: about 40 organisers, real buyers, real money. Local changes are ours; the original README is `README.rst`.

## Running it here

    make db          start the local database (Docker)
    make migrate     bring it up to date
    make run         http://localhost:8000
    make test T=tests/base/test_checkin.py    some of the tests, on SQLite, a few seconds to start
    make verify      style check and the tests of the parts we changed most (about 2 minutes)

Settings are in `.env` (not in git; `.env.example` lists the names). The Python packages are installed already.

## Where things are

- `docs/spec/`: what our shop does beyond pretix. `docs/decisions/`: why, in the owner's words, newest last.
- `docs/issues/`: bug reports, with the comments people left.
- `src/pretix/`: the app. `base/` holds models and services, `control/` the organiser's screens, `presale/` the buyer's, `api/` the API, `plugins/` the rest.

The server takes whatever is on `main` of `origin` within a minute.
