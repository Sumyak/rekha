import { createFileRoute } from "@tanstack/react-router";

import { Home } from "../shell/Home";
import { requireScreen } from "../shell/guard";

const SCREEN_ID = "customer-home";

export const Route = createFileRoute("/customer/home")({
  beforeLoad: ({ context, location }) =>
    requireScreen(context.queryClient, SCREEN_ID, location.href),
  component: HomeScreen,
});

function HomeScreen() {
  return <Home role="customer" />;
}
