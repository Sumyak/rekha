-- The role the app is while it works for one organisation (modules/core/db.ts). It owns no table, so row level security
-- holds it to that organisation's rows.
do $$ begin
  create role app_scoped nologin;
exception when duplicate_object or unique_violation then null; -- another database of this server made it
end $$;
do $$ begin execute format('grant app_scoped to %I', current_user); end $$;
grant usage on schema public to app_scoped;
alter default privileges in schema public grant select, insert, update, delete on tables to app_scoped;

-- The organisation in scope. With none it stops, so a forgotten scope never looks like an empty list.
create function app_organisation() returns bigint language plpgsql stable as $$
begin
  if coalesce(current_setting('app.organisation', true), '') = '' then
    raise exception 'No organisation is in scope. Fix: work inside scoped(...), or write organisationId out inside unscoped(...).';
  end if;
  return current_setting('app.organisation')::bigint;
end $$;

-- Records that are never changed or deleted: `select app_append_only('receipts');` in the migration that makes the
-- table. Postgres then refuses it whatever the code does; a correction is a new row that points to the one it corrects.
create function app_refuse_change() returns trigger language plpgsql as $$
begin
  raise exception 'R-APPEND broken in table %: % refused; its rows are never changed or deleted. Fix: record the change as a new row that points to this one.', tg_table_name, tg_op;
end $$;
create function app_append_only(target regclass) returns void language plpgsql as $$
begin
  execute format('create trigger app_append_only_row before update or delete on %s for each row execute function app_refuse_change()', target);
  execute format('create trigger app_append_only_truncate before truncate on %s for each statement execute function app_refuse_change()', target);
  execute format('alter table %s enable always trigger app_append_only_row', target);
  execute format('alter table %s enable always trigger app_append_only_truncate', target);
end $$;

CREATE TABLE "sessions" (
	"token_hash" text PRIMARY KEY NOT NULL,
	"user_id" bigint NOT NULL,
	"expires_at" timestamp with time zone NOT NULL
);

CREATE TABLE "sign_in_failures" (
	"id" bigint PRIMARY KEY GENERATED ALWAYS AS IDENTITY (sequence name "sign_in_failures_id_seq" INCREMENT BY 1 MINVALUE 1 MAXVALUE 9223372036854775807 START WITH 1 CACHE 1),
	"who" text NOT NULL,
	"at" timestamp with time zone NOT NULL
);

CREATE TABLE "users" (
	"id" bigint PRIMARY KEY GENERATED ALWAYS AS IDENTITY (sequence name "users_id_seq" INCREMENT BY 1 MINVALUE 1 MAXVALUE 9223372036854775807 START WITH 1 CACHE 1),
	"organisation_id" bigint,
	"email" text NOT NULL,
	"role" text NOT NULL,
	"password_hash" text NOT NULL,
	"is_active" boolean DEFAULT true NOT NULL,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL,
	CONSTRAINT "users_email_unique" UNIQUE("email"),
	CONSTRAINT "users_organisationId_id_unique" UNIQUE("organisation_id","id")
);

ALTER TABLE "users" ENABLE ROW LEVEL SECURITY;
CREATE TABLE "ai_runs" (
	"id" bigint PRIMARY KEY GENERATED ALWAYS AS IDENTITY (sequence name "ai_runs_id_seq" INCREMENT BY 1 MINVALUE 1 MAXVALUE 9223372036854775807 START WITH 1 CACHE 1),
	"organisation_id" bigint DEFAULT app_organisation() NOT NULL,
	"job" text NOT NULL,
	"version" integer NOT NULL,
	"fingerprint" text NOT NULL,
	"about" text DEFAULT '' NOT NULL,
	"status" text DEFAULT 'asking' NOT NULL,
	"reason" text DEFAULT '' NOT NULL,
	"model" text DEFAULT '' NOT NULL,
	"asked" integer DEFAULT 0 NOT NULL,
	"tokens_in" bigint DEFAULT 0 NOT NULL,
	"tokens_out" bigint DEFAULT 0 NOT NULL,
	"usd" double precision DEFAULT 0 NOT NULL,
	"answer" jsonb,
	"started_at" timestamp with time zone DEFAULT now() NOT NULL,
	"finished_at" timestamp with time zone,
	CONSTRAINT "ai_runs_organisationId_id_unique" UNIQUE("organisation_id","id")
);

ALTER TABLE "ai_runs" ENABLE ROW LEVEL SECURITY;
CREATE TABLE "ai_spend" (
	"day" date PRIMARY KEY NOT NULL,
	"usd" double precision DEFAULT 0 NOT NULL,
	"requests" integer DEFAULT 0 NOT NULL
);

CREATE TABLE "later_actions" (
	"id" bigint PRIMARY KEY GENERATED ALWAYS AS IDENTITY (sequence name "later_actions_id_seq" INCREMENT BY 1 MINVALUE 1 MAXVALUE 9223372036854775807 START WITH 1 CACHE 1),
	"organisation_id" bigint,
	"name" text NOT NULL,
	"key" text NOT NULL,
	"payload" jsonb NOT NULL,
	"status" text DEFAULT 'waiting' NOT NULL,
	"tries" integer DEFAULT 0 NOT NULL,
	"next_try_at" timestamp with time zone NOT NULL,
	"claim" text DEFAULT '' NOT NULL,
	"claimed_until" timestamp with time zone,
	"last_error" text DEFAULT '' NOT NULL,
	"created_at" timestamp with time zone NOT NULL,
	"updated_at" timestamp with time zone NOT NULL,
	"done_at" timestamp with time zone,
	CONSTRAINT "later_actions_organisationId_name_key_unique" UNIQUE NULLS NOT DISTINCT("organisation_id","name","key")
);

ALTER TABLE "later_actions" ENABLE ROW LEVEL SECURITY;
CREATE TABLE "organisations" (
	"id" bigint PRIMARY KEY GENERATED ALWAYS AS IDENTITY (sequence name "organisations_id_seq" INCREMENT BY 1 MINVALUE 1 MAXVALUE 9223372036854775807 START WITH 1 CACHE 1),
	"name" text NOT NULL,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE "organisations" ENABLE ROW LEVEL SECURITY;
CREATE TABLE "stored_files" (
	"id" bigint PRIMARY KEY GENERATED ALWAYS AS IDENTITY (sequence name "stored_files_id_seq" INCREMENT BY 1 MINVALUE 1 MAXVALUE 9223372036854775807 START WITH 1 CACHE 1),
	"organisation_id" bigint DEFAULT app_organisation() NOT NULL,
	"data" "bytea" NOT NULL,
	"size" integer NOT NULL,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL,
	CONSTRAINT "stored_files_organisationId_id_unique" UNIQUE("organisation_id","id")
);

ALTER TABLE "stored_files" ENABLE ROW LEVEL SECURITY;
CREATE INDEX "sessions_user_id_index" ON "sessions" USING btree ("user_id");
CREATE INDEX "sessions_expires_at_index" ON "sessions" USING btree ("expires_at");
CREATE INDEX "sign_in_failures_who_at_index" ON "sign_in_failures" USING btree ("who","at");
CREATE UNIQUE INDEX "ai_runs_one_at_a_time" ON "ai_runs" USING btree ("organisation_id","fingerprint") WHERE status = 'asking';
CREATE INDEX "ai_runs_fingerprint_started_at_index" ON "ai_runs" USING btree ("fingerprint","started_at");
CREATE INDEX "later_actions_status_updated_at_index" ON "later_actions" USING btree ("status","updated_at");
CREATE INDEX "stored_files_created_at_index" ON "stored_files" USING btree ("created_at");
CREATE POLICY "in_organisation" ON "users" AS PERMISSIVE FOR ALL TO public USING ("users"."organisation_id" = (select app_organisation()));
CREATE POLICY "in_organisation" ON "ai_runs" AS PERMISSIVE FOR ALL TO public USING ("ai_runs"."organisation_id" = (select app_organisation()));
CREATE POLICY "in_organisation" ON "later_actions" AS PERMISSIVE FOR ALL TO public USING ("later_actions"."organisation_id" = (select app_organisation()));
CREATE POLICY "in_organisation" ON "organisations" AS PERMISSIVE FOR ALL TO public USING ("organisations"."id" = (select app_organisation()));
CREATE POLICY "in_organisation" ON "stored_files" AS PERMISSIVE FOR ALL TO public USING ("stored_files"."organisation_id" = (select app_organisation()));
ALTER TABLE "sessions" ADD CONSTRAINT "sessions_user_id_users_id_fk" FOREIGN KEY ("user_id") REFERENCES "public"."users"("id") ON DELETE cascade ON UPDATE no action;
ALTER TABLE "users" ADD CONSTRAINT "users_organisation_id_organisations_id_fk" FOREIGN KEY ("organisation_id") REFERENCES "public"."organisations"("id") ON DELETE no action ON UPDATE no action;
ALTER TABLE "ai_runs" ADD CONSTRAINT "ai_runs_organisation_id_organisations_id_fk" FOREIGN KEY ("organisation_id") REFERENCES "public"."organisations"("id") ON DELETE no action ON UPDATE no action;
ALTER TABLE "later_actions" ADD CONSTRAINT "later_actions_organisation_id_organisations_id_fk" FOREIGN KEY ("organisation_id") REFERENCES "public"."organisations"("id") ON DELETE no action ON UPDATE no action;
ALTER TABLE "stored_files" ADD CONSTRAINT "stored_files_organisation_id_organisations_id_fk" FOREIGN KEY ("organisation_id") REFERENCES "public"."organisations"("id") ON DELETE no action ON UPDATE no action;

-- Who is signed in is nobody's organisation's business.
revoke all on sessions, sign_in_failures from app_scoped;
