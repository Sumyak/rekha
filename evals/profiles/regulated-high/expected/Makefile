# Rendered by Rekha: the one list of commands for people, agents and CI. Run these, never the
# bare tools. Nothing is read from environment files: the database name and ports come from
# tools/worktree_env.py (from this folder's name) and are passed on as plain variables.

# -P: a file beside a tool never stands in for a part of Python the tool imports (tools/argparse.py).
TOOL := uv run --no-project --python 3.13 python -P
UV := uv run
WT_ENV := $(shell $(TOOL) tools/worktree_env.py)
$(foreach line,$(WT_ENV),$(eval export $(line)))
# The pnpm package.json pins, once `make setup` has installed it (tools/worktree_env.py names its folder).
ifneq ($(REKHA_TOOLS_PATH),)
export PATH := $(REKHA_TOOLS_PATH):$(PATH)
endif
FRONTEND_PORT = $(shell echo $$(( $(APP_WEB_PORT) + 1000 )))

# `make` with no goal runs the quick check.
.DEFAULT_GOAL := verify-fast

# A command a later version of Rekha adds. Until its script is there the target says so in plain words and
# exits 2. $(1) = the script, $(2) = the command.
define built
@if [ -f $(1) ]; then $(2); else echo "\`make $@\` isn't available in this version of Rekha yet." >&2; exit 2; fi
endef
comma := ,
need = $(if $($(1)),,$(error $(1) is missing. Fix: $(2)))
# For a target whose script isn't built yet: ask for the argument only once it is, so `built` says so first.
need_built = $(if $(wildcard $(1)),$(call need,$(2),$(3)))

.PHONY: setup dev worker agent fix lint typecheck test verify-fast verify e2e verify-full api health screens db-reset decision decision-ask add-dep new-module new-feature new-screen new-adapter new-migration new-job new-ai-job context plan plan-clarify plan-resume plan-done new-workflow rules rule-activate later merge nightly-on nightly-off nightly-status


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

agent:
	@$(TOOL) tools/guard/wrappers/agent_session.py

# R086: for a repository where GitHub's checks don't run (docs/facts.md, Merge): this computer runs them on the pull
# request and merges it: after the owner's typed yes, or, where the owner chose that agents merge, with no question
# when nothing in it waits for the owner. DECISIONS and COMMIT count only when the command itself names them.
merge:
	$(call need,PR,make merge PR=12)
	@$(TOOL) -I tools/guard/wrappers/owner_merge.py "$(PR)"$(if $(filter command,$(origin DECISIONS)), --decisions "$(DECISIONS)")$(if $(filter command,$(origin COMMIT)), --commit "$(COMMIT)")

# R099: the night run on this computer, where GitHub doesn't run it (docs/deploy.md). On and off change this computer's
# scheduler, so they are the owner's, in a terminal: the script refuses a coding agent. Status is anyone's.
nightly-on:
	@$(TOOL) tools/health/schedule.py on

nightly-off:
	@$(TOOL) tools/health/schedule.py off

nightly-status:
	@$(TOOL) tools/health/schedule.py status

fix:
	$(UV) ruff format backend tools
	$(UV) ruff check --fix backend tools
	@if [ -f frontend/package.json ]; then pnpm --dir frontend exec prettier --write . && pnpm --dir frontend exec eslint --fix .; fi

lint:
	@$(TOOL) tools/verify.py --only lint

typecheck:
	@$(TOOL) tools/verify.py --only types

test:
	@$(TOOL) tools/verify.py --only unit

verify-fast:
	@$(TOOL) tools/verify.py --fast

verify:
	@$(TOOL) tools/verify.py

e2e:
	@$(TOOL) tools/verify.py --only e2e

verify-full:
	@$(TOOL) tools/verify.py --full

api:
	@$(TOOL) tools/api.py

health:
	$(call built,tools/health/run.py,$(UV) python -I tools/health/run.py $(if $(ONLY),--only "$(ONLY)") $(if $(MIN_LEVEL),--min-level "$(MIN_LEVEL)") $(if $(SEEN),--seen))

screens:
	$(call need,NAME,make screens NAME=order)
	@$(TOOL) tools/screens.py "$(NAME)"

decision:
	$(call need,NAME,make decision NAME=short-name-of-the-decision MODULES=orders)
	@$(TOOL) tools/decision.py new "$(NAME)" $(if $(TITLE),--title "$(TITLE)") $(if $(MODULES),--modules "$(MODULES)") $(if $(FEATURE),--feature "$(FEATURE)") $(if $(RULES),--rules "$(RULES)") $(if $(SUPERSEDES),--supersedes "$(SUPERSEDES)")

# The lines a question to the owner needs, from a drafted decision. It only reads: it grants nothing.
decision-ask:
	$(call need,ID,make decision-ask ID=0007)
	@$(TOOL) -I tools/guard/approvals.py --ask "$(ID)"

add-dep:
	$(call need,ECO,make add-dep ECO=pypi NAME=package)
	$(call need,NAME,make add-dep ECO=pypi NAME=package)
	@$(TOOL) tools/guard/wrappers/add_dep.py "$(ECO)" "$(NAME)" $(if $(DECISION),--decision "$(DECISION)")

new-module:
	$(call need,NAME,make new-module NAME=orders [ABOVE=accounts] [CRITICAL=1 DECISION=0012])
	@$(TOOL) tools/scaffold/new_module.py "$(NAME)" $(if $(ABOVE),--above "$(ABOVE)") $(if $(CRITICAL),--critical) $(if $(DECISION),--decision "$(DECISION)")

new-feature:
	$(call need,MODULE,make new-feature MODULE=orders NAME=place_order [ENDPOINT=no])
	$(call need,NAME,make new-feature MODULE=orders NAME=place_order [ENDPOINT=no])
	@$(TOOL) tools/scaffold/new_feature.py "$(MODULE)" "$(NAME)"$(if $(filter no,$(ENDPOINT)), --no-endpoint)

new-screen:
	$(call need,NAME,make new-screen NAME=orders ROLES=owner$(comma)staff [ENTITY=order])
	$(call need,ROLES,make new-screen NAME=orders ROLES=owner$(comma)staff [ENTITY=order])
	@$(TOOL) tools/scaffold/new_screen.py "$(NAME)" --roles "$(ROLES)" $(if $(ENTITY),--entity "$(ENTITY)")

new-adapter:
	$(call need,MODULE,make new-adapter MODULE=orders NAME=payment_provider)
	$(call need,NAME,make new-adapter MODULE=orders NAME=payment_provider)
	@$(TOOL) tools/scaffold/new_adapter.py "$(MODULE)" "$(NAME)"

new-migration:
	$(call need,MODULE,make new-migration MODULE=orders)
	@$(TOOL) tools/scaffold/new_migration.py "$(MODULE)"$(if $(DRY), --dry-run)

new-job:
	$(call need,MODULE,make new-job MODULE=orders NAME=send_reminders)
	$(call need,NAME,make new-job MODULE=orders NAME=send_reminders)
	@$(TOOL) tools/scaffold/new_job.py "$(MODULE)" "$(NAME)"

new-ai-job:
	$(call need,NAME,make new-ai-job NAME=summarise_order)
	@$(TOOL) tools/scaffold/new_ai_job.py "$(NAME)"

# Context, feature plans, flows and the rule lifecycle.

context:
	$(call built,tools/context.py,$(TOOL) tools/context.py $(if $(MODULE),--module "$(MODULE)") $(if $(FEATURE),--feature "$(FEATURE)") $(if $(CHANGED),--changed) $(if $(CHECK),--check) $(if $(ALL),--all) $(if $(TODAY),--today "$(TODAY)"))

plan:
	$(call need_built,tools/plan.py,NAME,make plan NAME=cancel-order MODULES=orders$(comma)payments [FEATURES=orders/cancel_order] [TASK=212])
	$(call need_built,tools/plan.py,MODULES,make plan NAME=cancel-order MODULES=orders$(comma)payments [FEATURES=orders/cancel_order] [TASK=212])
	$(call built,tools/plan.py,$(TOOL) tools/plan.py new "$(NAME)" --modules "$(MODULES)" $(if $(FEATURES),--features "$(FEATURES)") $(if $(TASK),--task "$(TASK)"))

plan-clarify:
	$(call need_built,tools/plan.py,NAME,make plan-clarify NAME=cancel-order [PR=236])
	$(call built,tools/plan.py,$(TOOL) tools/plan.py clarify "$(NAME)" $(if $(PR),--pr "$(PR)"))

plan-resume:
	$(call built,tools/plan.py,$(TOOL) tools/plan.py resume $(if $(NAME),"$(NAME)"))

plan-done:
	$(call need_built,tools/plan.py,NAME,make plan-done NAME=cancel-order)
	$(call built,tools/plan.py,$(TOOL) tools/plan.py done "$(NAME)")

new-workflow:
	$(call need,MODULE,make new-workflow MODULE=orders NAME=cancel_order KIND=transaction STEPS=payments.refund)
	$(call need,NAME,make new-workflow MODULE=orders NAME=cancel_order KIND=transaction STEPS=payments.refund)
	$(call need,KIND,make new-workflow MODULE=orders NAME=cancel_order KIND=transaction STEPS=payments.refund)
	$(call need,STEPS,make new-workflow MODULE=orders NAME=cancel_order KIND=transaction STEPS=payments.refund)
	$(call built,tools/scaffold/new_workflow.py,$(TOOL) tools/scaffold/new_workflow.py "$(MODULE)" "$(NAME)" --kind "$(KIND)" --steps "$(STEPS)")

rules:
	@$(TOOL) tools/rules.py sync

rule-activate:
	$(call need,RULE,make rule-activate RULE=R-NEVER-3 TARGET=orders [DECISION=0163])
	$(call need,TARGET,make rule-activate RULE=R-NEVER-3 TARGET=orders [DECISION=0163])
	@$(TOOL) tools/rules.py activate --rule "$(RULE)" --target "$(TARGET)"$(if $(DECISION), --decision "$(DECISION)")

later:
	$(call built,backend/modules/core/management/commands/later_actions.py,$(TOOL) tools/setup.py --db-only && $(UV) python backend/manage.py later_actions $(if $(RETRY),--retry "$(RETRY)") $(if $(DONE),--done "$(DONE)") $(if $(CHECKED),--checked))
