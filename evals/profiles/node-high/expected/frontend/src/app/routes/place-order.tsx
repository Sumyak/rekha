import { createFileRoute } from "@tanstack/react-router";

import { usePlaceOrder } from "../../features/place_order/usePlaceOrder";
import { PlaceOrderView } from "../../features/place_order/View";
import { screenById } from "../nav";
import { requireScreen } from "../shell/guard";

const SCREEN_ID = "place-order";

export const Route = createFileRoute("/place-order")({
  beforeLoad: ({ context, location }) =>
    requireScreen(context.queryClient, SCREEN_ID, location.href),
  component: PlaceOrderScreen,
});

function PlaceOrderScreen() {
  const state = usePlaceOrder();
  const title = screenById(SCREEN_ID)?.label ?? "";
  return <PlaceOrderView title={title} {...state} />;
}
