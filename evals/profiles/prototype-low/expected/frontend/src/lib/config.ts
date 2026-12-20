// The one file that reads the environment (R-ENV). Add a field here, never `import.meta.env`
// anywhere else.
export const config = {
  /** Where the API lives. Empty means the page's own origin. */
  apiBase: import.meta.env.VITE_API_BASE ?? "",
} as const;
