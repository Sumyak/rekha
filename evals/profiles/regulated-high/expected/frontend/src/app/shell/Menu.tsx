import { Link } from "@tanstack/react-router";

import type { Role } from "../../shared/roles";
import { screensFor } from "../nav";

/** The main menu: the screens this role has, from the screen map. */
export function Menu({ role }: { role: Role }) {
  return (
    <nav aria-label="Main" className="md:w-56 md:shrink-0">
      <ul className="flex flex-wrap gap-1 md:flex-col">
        {screensFor(role).map((screen) => (
          <li key={screen.id}>
            <Link
              to={screen.to}
              className="flex min-h-11 items-center rounded-md px-3 text-base text-ink hover:bg-accent-soft aria-[current=page]:bg-accent-soft aria-[current=page]:font-medium aria-[current=page]:underline aria-[current=page]:underline-offset-4"
            >
              {screen.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
