import { createFileRoute } from "@tanstack/react-router";

import { Home } from "../shell/Home";
import { requireScreen } from "../shell/guard";

const SCREEN_ID = "owner-home";

export const Route = createFileRoute("/owner/home")({
  beforeLoad: ({ context, location }) =>
    requireScreen(context.queryClient, SCREEN_ID, location.href),
  component: HomeScreen,
});

function HomeScreen() {
  return <Home role="owner" />;
}
