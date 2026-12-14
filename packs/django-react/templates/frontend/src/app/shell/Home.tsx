import { Link } from "@tanstack/react-router";

import type { Role } from "../../shared/roles";
import { EmptyState } from "../../shared/ui/EmptyState";
import { homeScreenFor, screensFor } from "../nav";

/** A role's landing page: where to go next, from the screen map. Make it the team's own. */
export function Home({ role }: { role: Role }) {
  const home = homeScreenFor(role);
  const others = screensFor(role).filter((screen) => screen.id !== home?.id);
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-medium">{home?.label ?? ""}</h1>
      {others.length === 0 ? (
        <EmptyState title="Nothing here yet">
          There are no other screens for this role yet.
        </EmptyState>
      ) : (
        <section aria-labelledby="start-here">
          <h2 id="start-here" className="mb-2 text-lg font-medium">
            Start here
          </h2>
          <ul className="flex flex-col gap-2">
            {others.map((screen) => (
              <li key={screen.id}>
                <Link
                  to={screen.to}
                  className="flex min-h-11 items-center rounded-md border border-line bg-surface px-4 text-base text-ink underline underline-offset-4 hover:bg-accent-soft"
                >
                  {screen.label}
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
