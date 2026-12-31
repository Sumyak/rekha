import { Link } from "@tanstack/react-router";

import type { Role } from "../../shared/roles";
import { above, homeScreenFor, type Place, type RoutePath } from "../nav";

type Crumb = { label: string; to?: RoutePath };

/**
 * Home > screen > tab, from the screen map, and for the page of one thing Home > the screen it is
 * reached from > page. Nothing on a home screen: it is the top.
 */
export function crumbsFor(role: Role, found: Place | undefined): Crumb[] {
  const home = homeScreenFor(role);
  if (!found || !home || found.screen.id === home.id) return [];
  const trail: Crumb[] = [{ label: home.label, to: home.to }];
  for (const screen of above(found.screen)) {
    if (screen.id !== home.id && screen.roles.includes(role)) {
      trail.push({ label: screen.label, to: screen.to });
    }
  }
  if (found.tab) {
    trail.push({ label: found.screen.label, to: found.screen.to }, { label: found.tab.label });
  } else {
    trail.push({ label: found.screen.label });
  }
  return trail;
}

export function Breadcrumbs({ crumbs }: { crumbs: Crumb[] }) {
  if (crumbs.length === 0) return null;
  return (
    <nav aria-label="Breadcrumb" className="mb-2 text-sm text-ink-muted">
      <ol className="flex flex-wrap items-center gap-x-2">
        {crumbs.map((crumb, index) => (
          <li key={crumb.to ?? "here"} className="flex items-center gap-x-2">
            {index > 0 ? <span aria-hidden="true">/</span> : null}
            {crumb.to ? (
              <Link
                to={crumb.to}
                params={(here) => here} // the order's page, from a page under it: the same order
                className="inline-flex min-h-11 min-w-11 items-center justify-center underline underline-offset-2"
              >
                {crumb.label}
              </Link>
            ) : (
              <span aria-current="page" className="font-medium text-ink">
                {crumb.label}
              </span>
            )}
          </li>
        ))}
      </ol>
    </nav>
  );
}
