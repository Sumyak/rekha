/** Place order: the HTTP side. Check the request, call the service, give its answer. No logic here.
 *
 * Every route here needs a signed-in user. Let in only the roles whose screens use it: `config: requireScreen("<id>")`
 * on the route, or `requireRole("<role>")`, both from `#modules/accounts/api.ts`.
 */
import type { Routes } from "#modules/core/api.ts";

export const routes: Routes = async () => {};
