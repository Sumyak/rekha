/** Print the API's description (OpenAPI, JSON), which `make api` makes the frontend's client from. */
import { buildApp } from "#config/app.ts";
import { closeDatabase } from "#modules/core/db.ts";

const app = await buildApp();
process.stdout.write(`${JSON.stringify(app.swagger(), null, 2)}\n`);
await app.close();
await closeDatabase();
