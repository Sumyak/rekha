# Rendered by Rekha: the one list of commands for people, agents and CI. Run these, never the
# bare tools. Nothing is read from environment files: the database name and ports come from
# tools/worktree_env.py (from this folder's name) and are passed on as plain variables. The tools themselves are
# Rekha's: every command first unpacks them from .rekha/tools.pyz, so a new version or a hand edit can't linger.

# -P: a file beside a tool never stands in for a part of Python the tool imports (tools/argparse.py).
TOOL := uv run --no-project --python 3.13 python -P
UV := uv run
# -E: nor does a module that PYTHONPATH names.
WT_ENV := $(shell $(TOOL) -E .rekha/tools.pyz tools/worktree_env.py)
$(foreach line,$(WT_ENV),$(eval export $(line)))
# The pnpm package.json pins, once `make setup` has installed it (tools/worktree_env.py names its folder).
ifneq ($(REKHA_TOOLS_PATH),)
export PATH := $(REKHA_TOOLS_PATH):$(PATH)
endif
FRONTEND_PORT = $(shell echo $$(( $(APP_WEB_PORT) + 1000 )))

# `make` with no goal runs the quick check.
.DEFAULT_GOAL := verify-fast

comma := ,
need = $(if $($(1)),,$(error $(1) is missing. Fix: $(2)))

.PHONY: setup dev worker fix lint typecheck test verify-fast verify e2e verify-full api health cleanup screens db-reset try-image decision new-module new-feature new-screen new-adapter new-migration new-job new-ai-job ai-eval context plan plan-clarify plan-resume plan-done new-workflow rules rule-activate later seen merge check-pr nightly-on nightly-off nightly-status


setup:
	@$(TOOL) tools/setup.py

dev:
	@$(TOOL) tools/setup.py --dev
	@$(UV) python backend/manage.py migrate --noinput
	@$(UV) python backend/seed.py
	@if [ -f frontend/package.json ]; then app=$(FRONTEND_PORT); else app=$(APP_WEB_PORT); fi; \
	echo ""; echo "Open the app: http://127.0.0.1:$$app"; \
	echo "(Django's own address, http://127.0.0.1:$(APP_WEB_PORT), serves the API and the admin, not the app: its start page is an error page.)"; \
	echo ""
	@trap 'kill 0' INT TERM EXIT; \
	$(UV) python backend/manage.py runserver 127.0.0.1:$(APP_WEB_PORT) & \
	if [ -f frontend/package.json ]; then pnpm --dir frontend dev --port $(FRONTEND_PORT) & fi; \
	wait

worker:
	@$(TOOL) tools/setup.py --db-only
	@$(UV) python backend/manage.py procrastinate worker

db-reset:
	@$(TOOL) tools/db_reset.py

# The live site's image (Dockerfile), built and run here as a host runs it, with a database that is thrown away (docs/deploy.md).
try-image:
	@$(TOOL) tools/try_image.py

# For a repository where GitHub's checks don't run (docs/facts.md, Merge): this computer runs them on the pull request
# as main would be with it, and merges it when they pass.
merge:
	$(call need,PR,make merge PR=12)
	@$(TOOL) tools/merge.py "$(PR)"

# The same checks, and nothing merged: for an agent, where merging is the owner's.
check-pr:
	$(call need,PR,make check-pr PR=12)
	@$(TOOL) tools/merge.py "$(PR)" --check

# R099: the night run on this computer, where GitHub doesn't run it (docs/deploy.md). On and off change this computer's
# scheduler, so they are the owner's, in a terminal: the script refuses a coding agent. Status is anyone's.
nightly-on:
	@$(TOOL) tools/health/schedule.py on

nightly-off:
	@$(TOOL) tools/health/schedule.py off

nightly-status:
	@$(TOOL) tools/health/schedule.py status

fix:
	@left=0; \
	$(UV) ruff check --fix backend || left=1; \
	$(UV) ruff format backend || left=1; \
	if [ -f frontend/package.json ]; then \
		pnpm --dir frontend exec prettier --write --list-different . || left=1; \
		pnpm --dir frontend exec eslint --fix . || left=1; \
	fi; \
	exit $$left

lint:
	@$(TOOL) tools/verify.py --only lint

typecheck:
	@$(TOOL) tools/verify.py --only types

# make test ONLY=backend/modules/orders: the tests of what you touch. Files, folders and test ids, with spaces between.
# make e2e ONLY=frontend/e2e/orders.spec.ts: only these browser tests.
# make e2e SCREENS=orders,order: what every screen must hold (links, accessibility, roles), for these screens only.
test:
	@$(TOOL) tools/verify.py $(if $(ONLY),--tests $(ONLY),--only unit)

verify-fast:
	@$(TOOL) tools/verify.py --fast

verify:
	@$(TOOL) tools/verify.py

e2e:
	@$(TOOL) tools/verify.py $(if $(SCREENS),--screens "$(SCREENS)"$(if $(ONLY), --tests $(ONLY)),$(if $(ONLY),--tests $(ONLY),--only e2e))

verify-full:
	@$(TOOL) tools/verify.py --full

api:
	@$(TOOL) tools/api.py

health:
	@$(UV) python -I tools/health/run.py $(if $(ONLY),--only "$(ONLY)") $(if $(MIN_LEVEL),--min-level "$(MIN_LEVEL)") $(if $(SEEN),--seen)

cleanup:
	@$(UV) python -I tools/health/cleanup.py

screens:
	$(call need,NAME,make screens NAME=order)
	@$(TOOL) tools/screens.py "$(NAME)"

decision:
	$(call need,NAME,make decision NAME=short-name-of-the-decision MODULES=orders)
	@$(TOOL) tools/decision.py new "$(NAME)" $(if $(TITLE),--title "$(TITLE)") $(if $(MODULES),--modules "$(MODULES)") $(if $(FEATURE),--feature "$(FEATURE)") $(if $(RULES),--rules "$(RULES)") $(if $(SUPERSEDES),--supersedes "$(SUPERSEDES)")

new-module:
	$(call need,NAME,make new-module NAME=orders [ABOVE=accounts] [CRITICAL=1])
	@$(TOOL) tools/scaffold/new_module.py "$(NAME)" $(if $(ABOVE),--above "$(ABOVE)") $(if $(CRITICAL),--critical)

new-feature:
	$(call need,MODULE,make new-feature MODULE=orders NAME=place_order [ENDPOINT=no])
	$(call need,NAME,make new-feature MODULE=orders NAME=place_order [ENDPOINT=no])
	@$(TOOL) tools/scaffold/new_feature.py "$(MODULE)" "$(NAME)"$(if $(filter no,$(ENDPOINT)), --no-endpoint)

new-screen:
	$(call need,NAME,make new-screen NAME=orders ROLES=owner$(comma)staff [ENTITY=order] [AT=/orders/new] [UNDER=orders for a page no menu shows])
	$(call need,ROLES,make new-screen NAME=orders ROLES=owner$(comma)staff [ENTITY=order] [AT=/orders/new] [UNDER=orders for a page no menu shows])
	@$(TOOL) tools/scaffold/new_screen.py "$(NAME)" --roles "$(ROLES)" $(if $(ENTITY),--entity "$(ENTITY)") $(if $(UNDER),--under "$(UNDER)") $(if $(AT),--at "$(AT)")

new-adapter:
	$(call need,MODULE,make new-adapter MODULE=orders NAME=payment_provider)
	$(call need,NAME,make new-adapter MODULE=orders NAME=payment_provider)
	@$(TOOL) tools/scaffold/new_adapter.py "$(MODULE)" "$(NAME)"

new-migration:
	$(call need,MODULE,make new-migration MODULE=orders)
	@$(TOOL) tools/scaffold/new_migration.py "$(MODULE)"$(if $(DRY), --dry-run)$(if $(ANSWER), --answer "$(ANSWER)")
new-job:
	$(call need,MODULE,make new-job MODULE=orders NAME=send_reminders [CRON="0 6 * * *"])
	$(call need,NAME,make new-job MODULE=orders NAME=send_reminders [CRON="0 6 * * *"])
	@$(TOOL) tools/scaffold/new_job.py "$(MODULE)" "$(NAME)" $(if $(CRON),--cron "$(CRON)")

new-ai-job:
	$(call need,NAME,make new-ai-job NAME=summarise_order [NEXT=1])
	@$(TOOL) tools/scaffold/new_ai_job.py "$(NAME)"$(if $(NEXT), --next)

# Asks the real provider every eval case at the live settings, and writes the record that lets the version go live.
ai-eval:
	$(call need,NAME,make ai-eval NAME=summarise_order [BACKUP=1])
	@$(TOOL) tools/setup.py --db-only
	@$(UV) python backend/manage.py ai_eval "$(NAME)"$(if $(BACKUP), --backup)

# Context, feature plans, flows and the rule lifecycle.

context:
	@$(TOOL) tools/context.py $(if $(MODULE),--module "$(MODULE)") $(if $(FEATURE),--feature "$(FEATURE)") $(if $(CHANGED),--changed) $(if $(CHECK),--check) $(if $(ALL),--all) $(if $(TODAY),--today "$(TODAY)")

plan:
	$(call need,NAME,make plan NAME=cancel-order MODULES=orders$(comma)payments [FEATURES=orders/cancel_order] [TASK=212])
	$(call need,MODULES,make plan NAME=cancel-order MODULES=orders$(comma)payments [FEATURES=orders/cancel_order] [TASK=212])
	@$(TOOL) tools/plan.py new "$(NAME)" --modules "$(MODULES)" $(if $(FEATURES),--features "$(FEATURES)") $(if $(TASK),--task "$(TASK)")

plan-clarify:
	$(call need,NAME,make plan-clarify NAME=cancel-order [PR=236])
	@$(TOOL) tools/plan.py clarify "$(NAME)" $(if $(PR),--pr "$(PR)")

plan-resume:
	@$(TOOL) tools/plan.py resume $(if $(NAME),"$(NAME)")

plan-done:
	$(call need,NAME,make plan-done NAME=cancel-order)
	@$(TOOL) tools/plan.py done "$(NAME)"

new-workflow:
	$(call need,MODULE,make new-workflow MODULE=orders NAME=cancel_order KIND=transaction STEPS=payments.refund)
	$(call need,NAME,make new-workflow MODULE=orders NAME=cancel_order KIND=transaction STEPS=payments.refund)
	$(call need,KIND,make new-workflow MODULE=orders NAME=cancel_order KIND=transaction STEPS=payments.refund)
	$(call need,STEPS,make new-workflow MODULE=orders NAME=cancel_order KIND=transaction STEPS=payments.refund)
	@$(TOOL) tools/scaffold/new_workflow.py "$(MODULE)" "$(NAME)" --kind "$(KIND)" --steps "$(STEPS)"

rules:
	@$(TOOL) tools/rules.py sync

rule-activate:
	$(call need,RULE,make rule-activate RULE=R-NEVER-3 TARGET=orders)
	$(call need,TARGET,make rule-activate RULE=R-NEVER-3 TARGET=orders)
	@$(TOOL) tools/rules.py activate --rule "$(RULE)" --target "$(TARGET)"

later:
	@$(TOOL) tools/setup.py --db-only && $(UV) python backend/manage.py later_actions $(if $(RETRY),--retry "$(RETRY)") $(if $(DONE),--done "$(DONE)") $(if $(CHECKED),--checked)

seen:
	@$(TOOL) tools/setup.py --db-only && $(UV) python backend/manage.py seen $(if $(RECORD),--record "$(RECORD)") $(if $(USER_ID),--user "$(USER_ID)") $(if $(DAYS),--days "$(DAYS)")
