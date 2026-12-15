// What an endpoint answers when there is nothing to list, for src/app/states.test.tsx. An endpoint that
// isn't listed answers `[]`; one that answers an object says so here, by its path:
//   "/api/orders/orders": { items: [], total: 0 },
export const emptyAnswers: Record<string, unknown> = {};
