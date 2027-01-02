/** Core's own jobs. Written by Rekha. */
import { deleteUnusedFiles } from "#modules/core/files.ts";
import { unscoped } from "#modules/core/db.ts";
import { scheduled } from "#modules/core/jobs.ts";
import { sweep } from "#modules/core/later.ts";

scheduled("core.sweep_later_actions", "*/10 * * * *", {}, async () => void (await sweep()));
scheduled("core.delete_unused_files", "40 3 * * *", {}, async () => {
  await unscoped("files no row holds", deleteUnusedFiles);
});
