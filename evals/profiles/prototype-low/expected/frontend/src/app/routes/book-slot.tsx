import { createFileRoute } from "@tanstack/react-router";

import { useBookSlot } from "../../features/book_slot/useBookSlot";
import { BookSlotView } from "../../features/book_slot/View";
import { screenById } from "../nav";
import { requireScreen } from "../shell/guard";

const SCREEN_ID = "book-slot";

export const Route = createFileRoute("/book-slot")({
  beforeLoad: ({ context, location }) =>
    requireScreen(context.queryClient, SCREEN_ID, location.href),
  component: BookSlotScreen,
});

function BookSlotScreen() {
  const state = useBookSlot();
  const title = screenById(SCREEN_ID)?.label ?? "";
  return <BookSlotView title={title} {...state} />;
}
