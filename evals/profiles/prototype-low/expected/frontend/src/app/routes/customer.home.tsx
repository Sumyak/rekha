import { createFileRoute } from "@tanstack/react-router";

import { Home } from "../shell/Home";
import { requireScreen } from "../shell/guard";

const SCREEN_ID = "customer-home";

export const Route = createFileRoute("/customer/home")({
  beforeLoad: ({ context }) => requireScreen(context.queryClient, SCREEN_ID),
  component: HomeScreen,
});

function HomeScreen() {
  return <Home role="customer" />;
}
