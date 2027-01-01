// Points the generated API client at the server and gives it the CSRF header. Called once at
// startup (and by the tests). Safe methods don't need the header; the others get the token that
// is in the cookie at that moment.
import { config } from "../lib/config";
import { client } from "./api/client.gen";
import { csrfToken } from "./auth";

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);
let ready = false;

export function configureApiClient(): void {
  if (ready) return;
  ready = true;
  client.setConfig({ baseUrl: config.apiBase, credentials: "include" });
  client.interceptors.request.use((request) => {
    const token = csrfToken();
    if (token !== null && !SAFE_METHODS.has(request.method.toUpperCase())) {
      request.headers.set("X-CSRFToken", token);
    }
    return request;
  });
}
