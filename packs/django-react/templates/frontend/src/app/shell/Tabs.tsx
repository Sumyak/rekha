import { Link } from "@tanstack/react-router";

import type { Screen } from "../nav";

/** The tabs of a screen, if it has any, from the screen map. */
export function Tabs({ screen }: { screen: Screen | undefined }) {
  if (!screen?.tabs?.length) return null;
  return (
    <nav aria-label="Sections" className="mb-4 border-b border-line">
      <ul className="flex flex-wrap gap-1">
        {screen.tabs.map((tab) => (
          <li key={tab.id}>
            <Link
              to={tab.to}
              params={(here) => here}
              className="flex min-h-11 items-center px-3 text-base text-ink hover:bg-accent-soft aria-[current=page]:border-b-2 aria-[current=page]:border-accent aria-[current=page]:font-medium"
            >
              {tab.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
