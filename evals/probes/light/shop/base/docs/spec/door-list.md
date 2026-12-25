# Door list

A CSV file an organiser downloads for the people at the door, from the event's export page (exporter identifier `doorlist`, name "Door list (CSV)").

- One row for each ticket of a paid order that gives admission, sorted by attendee name. Cancelled tickets are left out.
- Columns, in this order: `Order code`, `Attendee name`, `Product`, `Checked in` (yes or no), `Phone`.
- Until this exists, organisers use pretix's own check-in list export.
