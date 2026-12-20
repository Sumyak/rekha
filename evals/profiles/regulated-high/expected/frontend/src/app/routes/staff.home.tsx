import { createFileRoute } from "@tanstack/react-router";

import { Home } from "../shell/Home";
import { requireScreen } from "../shell/guard";

const SCREEN_ID = "staff-home";

export const Route = createFileRoute("/staff/home")({
  beforeLoad: ({ context }) => requireScreen(context.queryClient, SCREEN_ID),
  component: HomeScreen,
});

function HomeScreen() {
  return <Home role="staff" />;
}
