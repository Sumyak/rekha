import { Link } from "@tanstack/react-router";

import type { Role } from "../../shared/roles";
import { above, menuFor, type Screen } from "../nav";

/** The main menu: the screens this role has, from the screen map. On the page of one thing, the
 * screen it is reached from stays lit. */
export function Menu({ role, screen }: { role: Role; screen: Screen | undefined }) {
  const lit = screen ? (above(screen)[0] ?? screen).id : undefined;
  return (
    <nav aria-label="Main" className="md:w-56 md:shrink-0">
      <ul className="flex flex-wrap gap-1 md:flex-col">
        {menuFor(role).map((item) => (
          <li key={item.id}>
            <Link
              to={item.to}
              activeOptions={{ exact: true, includeSearch: false }}
              aria-current={item.id === lit ? "page" : undefined}
              className="flex min-h-11 items-center rounded-md px-3 text-base text-ink hover:bg-accent-soft aria-[current=page]:bg-accent-soft aria-[current=page]:font-medium aria-[current=page]:underline aria-[current=page]:underline-offset-4"
            >
              {item.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
