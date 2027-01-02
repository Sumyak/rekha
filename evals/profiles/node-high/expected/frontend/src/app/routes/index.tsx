import { createFileRoute, redirect } from "@tanstack/react-router";

import { homeLink, signInLink } from "../../shared/links";
import { currentRole } from "../shell/guard";

// "/" has no page of its own: it sends each person where they belong.
export const Route = createFileRoute("/")({
  beforeLoad: async ({ context }) => {
    const role = await currentRole(context.queryClient);
    throw redirect(role === null ? signInLink() : homeLink(role));
  },
});
