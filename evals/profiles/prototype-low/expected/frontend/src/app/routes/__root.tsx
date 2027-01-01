import { createRootRouteWithContext, Link, redirect } from "@tanstack/react-router";

import { startLink } from "../../shared/links";
import { EmptyState } from "../../shared/ui/EmptyState";
import type { RouterContext } from "../context";
import { movedTo } from "../nav";
import { Shell } from "../shell/Shell";

export const Route = createRootRouteWithContext<RouterContext>()({
  // Before any guard, so somebody who has to sign in first lands on the new address too.
  beforeLoad: ({ location }) => {
    const now = movedTo(location.href);
    if (now !== undefined) throw redirect({ href: now, replace: true });
  },
  component: Shell,
  notFoundComponent: () => (
    <EmptyState
      title="That page doesn't exist"
      action={
        <Link
          {...startLink()}
          className="inline-flex min-h-11 min-w-11 items-center text-base underline underline-offset-4"
        >
          Go to the start
        </Link>
      }
    >
      The link may be old. Start again from the menu.
    </EmptyState>
  ),
});
