/** Uploaded files live in the database: a new release wipes a server's own disk, and another server (a worker, say)
 * couldn't read it. They are in the database's backups too.
 *
 *     photoId: bigint({ mode: "number" }), ... (t) => [..., sameOrganisation(t, t.photoId, storedFiles)]   // a module's table
 *     const photoId = await storeFile(db, await (await request.file())!.toBuffer());
 *     return sendFile(reply, await readFile(db, receipt.photoId), "receipt.png");   // in an endpoint
 *
 * - No file has a public address: an endpoint finds the record as this user may, and sends its file.
 * - A file that no row links to any more is deleted within two days.
 * - A file over `settings.fileMaxBytes` is refused (413).
 */
import { extname } from "node:path";

import { eq, sql } from "drizzle-orm";
import type { FastifyReply } from "fastify";

import { settings } from "#config/env.ts";
import { now } from "#modules/core/clock.ts";
import type { Db } from "#modules/core/db.ts";
import { Refused } from "#modules/core/errors.ts";
import { storedFiles } from "#modules/core/tables.ts";

// What a browser may show in the page. Anything else is downloaded: an uploaded web page or drawing (SVG) could run
// its own scripts as the signed-in user.
const SHOWN: Record<string, string> = {
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".gif": "image/gif",
  ".webp": "image/webp",
  ".pdf": "application/pdf",
};

/** Keep a file, and give its id, which a row links to. */
export async function storeFile(db: Db, data: Buffer): Promise<number> {
  if (data.length > settings.fileMaxBytes) {
    throw new Refused(413, `The file is larger than ${settings.fileMaxBytes / 1024 ** 2} MB.`);
  }
  const [file] = await db
    .insert(storedFiles)
    .values({ data, size: data.length, createdAt: now() })
    .returning({ id: storedFiles.id });
  return file!.id;
}

export async function readFile(db: Db, id: number): Promise<Buffer> {
  const [file] = await db.select({ data: storedFiles.data }).from(storedFiles).where(eq(storedFiles.id, id));
  if (!file) throw new Refused(404, "There is no such file.");
  return file.data;
}

/** The file as an endpoint's answer, called `name` for the person who gets it. */
export function sendFile(reply: FastifyReply, data: Buffer, name: string): FastifyReply {
  const kind = SHOWN[extname(name).toLowerCase()];
  return reply
    .header("content-disposition", `${kind ? "inline" : "attachment"}; filename*=UTF-8''${encodeURIComponent(name)}`)
    .header("x-content-type-options", "nosniff")
    .header("cache-control", "private, no-store")
    .type(kind ?? "application/octet-stream")
    .send(data);
}

/** Delete the files no row links to, and say how many. Those of the last day stay: a row may still be on its way. */
export async function deleteUnusedFiles(db: Db): Promise<number> {
  const { rows } = await db.execute<{ table: string; column: string }>(sql`
    select r.relname as "table", a.attname as "column"
    from pg_constraint c join pg_class r on r.oid = c.conrelid join pg_attribute a on a.attrelid = c.conrelid and a.attnum = c.conkey[array_length(c.conkey, 1)]
    where c.contype = 'f' and c.confrelid = 'stored_files'::regclass`);
  const unheld = rows.map(
    (link) => sql`and not exists (select from ${sql.identifier(link.table)} h where h.${sql.identifier(link.column)} = f.id)`,
  );
  const before = new Date(now().getTime() - 24 * 60 * 60 * 1000);
  const gone = await db.execute(
    sql`delete from stored_files f where f.created_at < ${before.toISOString()}::timestamptz ${sql.join(unheld, sql` `)}`,
  );
  return gone.rowCount ?? 0;
}
