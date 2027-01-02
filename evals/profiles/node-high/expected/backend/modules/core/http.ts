/** A feature's routes: `export const routes: Routes = async (app) => { app.get(...) }` in its endpoint.ts. What a route
 * takes and gives are Zod schemas (schemas.ts): they check the request, type it, and describe the API. */
import type { FastifyPluginAsync, FastifyPluginOptions, RawServerDefault } from "fastify";
import type { ZodTypeProvider } from "fastify-type-provider-zod";

export type Routes = FastifyPluginAsync<FastifyPluginOptions, RawServerDefault, ZodTypeProvider>;
