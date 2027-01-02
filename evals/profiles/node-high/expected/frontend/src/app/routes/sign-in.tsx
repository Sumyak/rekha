import { useQueryClient } from "@tanstack/react-query";
import { createFileRoute, redirect, useNavigate, useRouter } from "@tanstack/react-router";
import { useState, type SubmitEvent } from "react";

import { AuthError, signIn } from "../../shared/auth";
import { homeLink } from "../../shared/links";
import { Button } from "../../shared/ui/Button";
import { Field } from "../../shared/ui/Field";
import { Input } from "../../shared/ui/Input";
import { currentRole } from "../shell/guard";

export const Route = createFileRoute("/sign-in")({
  // Already signed in: go to your own home.
  beforeLoad: async ({ context }) => {
    const role = await currentRole(context.queryClient);
    if (role !== null) throw redirect(homeLink(role));
  },
  component: SignInPage,
});

function text(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === "string" ? value : "";
}

function SignInPage() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const router = useRouter();
  const [error, setError] = useState<string>();
  const [pending, setPending] = useState(false);

  async function onSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setPending(true);
    setError(undefined);
    try {
      await signIn(text(form, "email"), text(form, "password"));
      queryClient.clear(); // whoever was here before, the answers are no longer theirs
      const role = await currentRole(queryClient);
      if (role === null) {
        setError(
          "You're signed in, but your account has no role yet. Ask the person who runs the app.",
        );
      } else {
        const { next } = router.state.location.state;
        // The screen they asked for; its own guard sends them home if it isn't one of theirs.
        if (next === undefined) await navigate(homeLink(role));
        else router.history.replace(next);
      }
    } catch (caught) {
      setError(caught instanceof AuthError ? caught.message : "Something went wrong. Try again.");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="mx-auto w-full max-w-sm py-8">
      <h1 className="text-2xl font-medium">Sign in</h1>
      <form onSubmit={(event) => void onSubmit(event)} className="mt-6 flex flex-col gap-4">
        <Field label="Email">
          {(control) => (
            <Input {...control} name="email" type="email" autoComplete="username" required />
          )}
        </Field>
        <Field label="Password">
          {(control) => (
            <Input
              {...control}
              name="password"
              type="password"
              autoComplete="current-password"
              required
            />
          )}
        </Field>
        {error ? (
          <p
            role="alert"
            className="rounded-md border-2 border-danger bg-danger-soft p-3 text-sm text-ink"
          >
            <span className="font-medium text-danger">Couldn't sign in. </span>
            {error}
          </p>
        ) : null}
        <Button type="submit" disabled={pending}>
          {pending ? "Signing in…" : "Sign in"}
        </Button>
      </form>
    </div>
  );
}
