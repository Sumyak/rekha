/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Where the API lives. Leave empty to use the page's own origin (the dev proxy, or production). */
  readonly VITE_API_BASE?: string;
}
