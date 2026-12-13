# Full hexagonal vs lighter options in Django (research, 13 Dec 2026)

## Verdict

Full hexagonal (repositories, unit of work, ports for everything) is rarely worth it in Django. The best-supported choice for a small team with critical rules and several outside providers is the **light** form: modules that own their tables and expose one public API, import direction enforced, real/fake adapters at outside services, and a pure `logic.py` for the rules. No first-hand report with numbers exists either way.

| Option | Wins when |
|---|---|
| Plain Django (fat models/views) | CRUD apps, solo or small teams |
| HackSoft styleguide (services + selectors) | The default for a growing product; keeps ORM, admin, migrations; no boundary enforcement |
| **Light hexagonal / modular monolith** | Complex or safety-critical rules, many outside services, long-lived code. The largest documented Python monolith (Kraken: ~28k modules, ~400 developers, 40+ import-linter contracts) works this way |
| Full hexagonal | You expect to leave Django or the database, or the domain is so rule-heavy Django gets in the way; even its advocates say not for the CRUD parts |

## Evidence

1. [Cosmic Python, Django appendix](https://www.cosmicpython.com/book/appendix_django.html): repository and unit of work "are going to be quite a lot of work"; the main short-term gain is faster unit tests; recommended mainly if you'll leave Django or the database. The halfway step: a `logic.py` in every app from day one.
2. [Cosmic Python ch. 2](https://www.cosmicpython.com/book/chapter_02_repository.html): a simple CRUD app needs no domain model or repository; the ORM already decouples; every layer costs maintenance.
3. [Cosmic Python epilogue](https://www.cosmicpython.com/book/epilogue_1_how_to_get_there_from_here.html): adopt bit by bit; "not some kind of ascetic discipline".
4. [HackSoft Django Styleguide](https://github.com/HackSoftware/Django-Styleguide): services (writes) and selectors (reads); no repositories.
5. [James Bennett](https://www.b-list.org/weblog/2020/mar/16/no-service/), [follow-up](https://www.b-list.org/weblog/2020/mar/23/still-no-service/): hiding the ORM means writing your own private ORM; swapping the data layer almost never happens.
6. [Kraken's monolith](https://blog.europython.eu/kraken-technologies-how-we-organize-our-very-large-pythonmonolith/), [Octopus conventions](https://github.com/octoenergy/public-conventions/blob/main/conventions/django.md): layered domains enforced by import-linter; models passed around; no repositories.
7. [Shopify Packwerk retrospective](https://railsatscale.com/2024-01-26-a-packwerk-retrospective/): dependency-direction checks held; privacy checks were dropped because violations came faster than fixes. Keep boundary rules few and coarse.
8. [Django Forum thread](https://forum.djangoproject.com/t/structuring-large-complex-django-projects-and-using-a-services-layer-in-django-projects/1487): service layers can mean "reimplementing batteries"; DDD-style code "convoluted the code base".
9. [Carlton Gibson, 2026](https://noumenal.es/stack-report/decoupling-your-business-logic-from-the-django-orm/): keep the ORM; enforce each rule through one pathway; plain shapes only when complexity demands.
10. [PyCon DE 2026, Itinerary](https://pycon.de/archive/2026/talks/simplicity-scales-rewriting-to-a-django-monolith-and-monorepo/): 28 repos → a 2-repo Django monolith on the HackSoft guide, ~15–18 developers.
11. Hacker News [1](https://news.ycombinator.com/item?id=23756205), [2](https://news.ycombinator.com/item?id=42226938): no DDD for CRUD parts; hand-mapping models is what an ORM already does.
12. [DjangoCon EU 2021](https://2021.djangocon.eu/cfp/talk/NCTBUS/index.html): Django's ORM and REST frameworks make clean architecture's benefits hard to get.

## Costs of full hexagonal in Django

Double models and mapping (about 5 files per added field); repositories re-exposing filtering, ordering, `select_related`, annotations and bulk operations; losing ModelForms, ModelSerializers, generic views and the admin (which bypasses domain rules); a unit of work around `atomic`, `on_commit` and `select_for_update`; N+1 control crossing the boundary; migrations still coupled to models; more indirection and slower onboarding. The test-speed gain is unmeasured, and the pure-function part is available from `logic.py` alone.

Tooling is alive: import-linter 2.17 (18 Nov 2026), tach 0.35.3 (6 Oct 2026).
