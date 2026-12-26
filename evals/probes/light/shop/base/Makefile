-include .env
export
PY = python
T ?= tests/base

.PHONY: db migrate run test verify
db:
	docker compose up -d --wait db
migrate:
	cd src && $(PY) manage.py migrate --skip-checks
run:
	cd src && $(PY) manage.py runserver 8000
test:
	cd src && env -u PRETIX_DATABASE_BACKEND -u PRETIX_DATABASE_NAME $(PY) -m pytest -q -n 3 -p no:sugar --junitxml=$(CURDIR)/.cache/tests.xml $(T)
verify:
	cd src && $(PY) -m flake8 pretix
	$(MAKE) test T="tests/base/test_checkin.py tests/base/test_modelimport_orders.py tests/api/test_order_create.py tests/presale/test_checkout.py tests/plugins/test_checkinlist.py"
