"""core's jobs: the later-action runner, two periodic tasks that recover from a killed worker, and two at
night that delete what is no longer needed.

Written against Procrastinate 3.12.0 (the pinned version). `retry_stalled_jobs` is its own recipe,
https://procrastinate.readthedocs.io/en/stable/howto/production/retry_stalled_jobs.html : a periodic task
with the queueing lock `retry_stalled_jobs` that asks the job manager for stalled jobs (a `doing` job whose
worker stopped sending its heartbeat; never the deprecated `nb_seconds`) and retries each. A later action's
job isn't retried by Procrastinate itself: the action's row counts its tries (later.py).
Written by Rekha.
"""

from django.core.management import call_command

from modules.core import later
from modules.core.files.storage import delete_unused
from modules.core.jobs import delete_finished, job, periodic, retry, stalled_jobs


@job()
def run_later_action(action_id: int) -> None:
    """Run one later action, if it is waiting and due. Queued by `later.py` with the lock `later:<id>`."""
    later.run(action_id)


@periodic("*/10 * * * *", lock="retry_stalled_jobs")
async def retry_stalled_jobs(timestamp: int) -> None:
    for stalled in await stalled_jobs():
        await retry(stalled)


@periodic("*/10 * * * *", lock="sweep_later_actions")
def sweep_later_actions(timestamp: int) -> None:
    """A waiting action whose job was lost (a killed worker, a claim that ran out) gets a job again."""
    later.sweep()


@periodic("40 3 * * *", lock="delete_old_jobs")
async def delete_old_jobs(timestamp: int) -> None:
    await delete_finished()


@periodic("50 3 * * *", lock="delete_leftovers")
def delete_leftovers(timestamp: int) -> None:
    """Files no record holds any more, and the sessions of people who signed in long ago."""
    delete_unused()
    call_command("clearsessions")
