import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Outlet, useNavigate, useRouterState } from "@tanstack/react-router";
import { useState } from "react";

import { getMeOptions } from "../../shared/api/@tanstack/react-query.gen";
import { AuthError, signOut } from "../../shared/auth";
import { signInLink } from "../../shared/links";
import { roleName } from "../../shared/roles";
import { Button } from "../../shared/ui/Button";
import { screenAt } from "../nav";
import { Breadcrumbs, crumbsFor } from "./Breadcrumbs";
import { Menu } from "./Menu";
import { StaleNote } from "./StaleNote";
import { Tabs } from "./Tabs";

/** The frame around every screen: skip link, header, menu, breadcrumbs, tabs and the page itself. */
export function Shell() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const me = useQuery({ ...getMeOptions(), staleTime: 30_000, retry: false }).data;
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const found = screenAt(pathname);

  const [signOutError, setSignOutError] = useState<string>();

  async function onSignOut() {
    setSignOutError(undefined);
    try {
      await signOut();
    } catch (caught) {
      setSignOutError(
        caught instanceof AuthError ? caught.message : "Couldn't sign out. Try again.",
      );
      return;
    }
    queryClient.clear();
    await navigate(signInLink());
  }

  return (
    <>
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-10 focus:rounded-md focus:bg-surface focus:px-4 focus:py-3"
      >
        Skip to the page
      </a>
      <header className="border-b border-line bg-surface">
        {/* On a narrow screen the name takes the first row and "Signed in as" with the button the second. */}
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 py-2 md:px-6">
          {/* prettier-ignore */}
          <p className="max-w-full min-w-0 text-base font-medium break-words">{"Corner Shop Orders"}</p>
          {me ? (
            <div className="ml-auto flex max-w-full min-w-0 items-center gap-3">
              <p className="min-w-0 text-sm break-words text-ink-muted">
                Signed in as <span className="font-medium text-ink">{roleName(me.role)}</span>
              </p>
              <Button
                variant="secondary"
                className="shrink-0 whitespace-nowrap"
                onClick={() => void onSignOut()}
              >
                Sign out
              </Button>
            </div>
          ) : null}
        </div>
      </header>
      {signOutError ? (
        <p
          role="alert"
          className="mx-auto mt-4 max-w-5xl rounded-md border-2 border-danger bg-danger-soft p-3 text-sm text-ink"
        >
          {signOutError}
        </p>
      ) : null}
      <div className="mx-auto flex max-w-5xl flex-col gap-4 p-4 md:flex-row md:gap-8 md:p-6">
        {me ? <Menu role={me.role} screen={found?.screen} /> : null}
        <main id="main" tabIndex={-1} className="min-w-0 flex-1">
          {me ? <Breadcrumbs crumbs={crumbsFor(me.role, found)} /> : null}
          <Tabs screen={found?.screen} />
          <StaleNote />
          <Outlet />
        </main>
      </div>
    </>
  );
}
