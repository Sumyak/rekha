/** ai's one job: the old answers go each night, also when nobody asks the AI anything. Written by Rekha. */
import { scheduled, unscoped } from "#modules/core/api.ts";

import { emptyOldAnswers } from "./runs.ts";

scheduled("ai.empty_answers", "10 4 * * *", {}, async () => {
  await unscoped("old AI answers go", emptyOldAnswers);
});
