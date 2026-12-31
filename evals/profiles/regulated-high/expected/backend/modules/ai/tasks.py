"""ai's one job: the old answers go each night, also when nobody asks the AI anything. Written by Rekha."""

from modules.ai.runs import empty_old_answers
from modules.core.api import job


@job(cron="10 4 * * *")
def empty_answers(timestamp: int) -> None:
    empty_old_answers()
