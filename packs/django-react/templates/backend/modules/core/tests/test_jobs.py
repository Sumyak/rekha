from modules.core.api import job


def test_job_declares_a_task_on_the_default_queue():
    @job()
    def add(a: int, b: int) -> int:
        return a + b

    assert add.queue == "default"
    assert add.name.endswith("add")
    assert add(2, 3) == 5  # calling it directly just runs it; `.defer` queues it


def test_job_takes_a_queue():
    @job(queue="mail")
    def send() -> None: ...

    assert send.queue == "mail"
