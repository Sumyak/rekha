import { EmptyState } from "../../shared/ui/EmptyState";
import { ErrorState } from "../../shared/ui/ErrorState";
import { LoadingState } from "../../shared/ui/Skeleton";
import { Table, Td, Th } from "../../shared/ui/Table";
import { countLabel, type Entry, type Status } from "./logic";

type Props = {
  title: string;
  status: Status;
  entries: Entry[];
  onRetry: () => void;
};

/** The screen's picture of its state: props in, events out. No fetching here. */
export function PlaceOrderView(props: Props) {
  const { title, status, entries, onRetry } = props;
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-2xl font-medium">{title}</h1>
      {status === "loading" ? <LoadingState /> : null}
      {status === "error" ? <ErrorState onRetry={onRetry} /> : null}
      {status === "empty" ? (
        <EmptyState title="Nothing here yet">Add the first one to see it in this list.</EmptyState>
      ) : null}
      {status === "ready" ? (
        <>
          <p className="text-ink-muted">{countLabel(entries.length)}</p>
          <Table caption={title}>
            <thead>
              <tr>
                <Th>Name</Th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <tr key={entry.id}>
                  <Td>{entry.name}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </>
      ) : null}
    </div>
  );
}
