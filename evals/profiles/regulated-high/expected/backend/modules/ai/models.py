"""The AI module's two tables: a row for each time a job was asked, and what each day cost.

A row never holds what was sent: only a keyed fingerprint of it (so the same question isn't paid for
twice) and the checked answer, which is emptied after live.toml's `keep_answers_days`. Written by Rekha.
"""

from django.db import models

from modules.core.api import ScopedModel, now


class AiRun(ScopedModel):
    class Status(models.TextChoices):
        ASKING = "asking"
        ANSWERED = "answered"
        FAILED = "failed"

    job = models.CharField(max_length=64)
    version = models.PositiveIntegerField()
    fingerprint = models.CharField(max_length=64)
    about = models.CharField(max_length=200, blank=True, default="")  # the record it was for, like orders.Order:12
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ASKING)
    reason = models.CharField(max_length=40, blank=True, default="")  # why it failed: a short code
    model = models.CharField(max_length=100, blank=True, default="")  # the model that answered, or was asked last
    asked = models.PositiveIntegerField(default=0)  # how many requests it took, tools included
    tokens_in = models.PositiveBigIntegerField(default=0)
    tokens_out = models.PositiveBigIntegerField(default=0)
    usd = models.DecimalField(max_digits=12, decimal_places=6, default=0)
    answer = models.JSONField(null=True, blank=True)
    started_at = models.DateTimeField(default=now)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta(ScopedModel.Meta):
        db_table = "ai_run"
        constraints = [
            # The same question is asked by one worker at a time.
            models.UniqueConstraint(
                fields=["organisation", "fingerprint"],
                condition=models.Q(status="asking"),
                name="ai_run_one_at_a_time",
            )
        ]
        indexes = [models.Index(fields=["fingerprint", "-started_at"], name="ai_run_fingerprint")]

    def __str__(self) -> str:
        return f"AI run {self.pk} ({self.job} v{self.version}, {self.status})"


class AiSpend(models.Model):
    """What AI cost on one day, over the whole product: a total with nobody's data in it, so every
    organisation shares it (tools/checks/scoped_data.toml lists it)."""

    day = models.DateField(unique=True)
    usd = models.DecimalField(max_digits=12, decimal_places=6, default=0)
    requests = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "ai_spend"

    def __str__(self) -> str:
        return f"AI spend on {self.day}"
