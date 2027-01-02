from typing import Any, ClassVar

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models

from modules.accounts.roles import Role
from modules.core.api import now, only_theirs


class OrganisationManager(models.Manager["Organisation"]):
    def get_queryset(self) -> Any:
        return only_theirs(super().get_queryset(), "pk")


class Organisation(models.Model):
    """One customer organisation. Its people see only its own data."""

    name = models.CharField(max_length=200)
    created_at = models.DateTimeField(default=now)

    objects: ClassVar[OrganisationManager] = OrganisationManager()  # pyright: ignore[reportIncompatibleVariableOverride]

    def __str__(self) -> str:
        return self.name


class UserManager(BaseUserManager["User"]):
    use_in_migrations = True

    def get_queryset(self) -> Any:
        return only_theirs(super().get_queryset(), "organisation")

    def create_user(self, email: str, role: str, password: str | None = None, **fields: Any) -> "User":
        if not email:
            raise ValueError("A user needs an email address. Fix: pass one.")
        if role not in {r.value for r in Role}:
            raise ValueError(
                f"{role!r} isn't one of the roles ({', '.join(r.value for r in Role)}). Fix: use one of them."
            )
        user = self.model(email=self.normalize_email(email).lower(), role=role, **fields)
        user.set_password(password)
        user.save(using=self._db)
        return user


class User(AbstractBaseUser):
    """Signs in with email and password. The role decides which screens and which API routes are theirs."""

    email = models.EmailField(unique=True)
    role = models.CharField(max_length=40)
    is_active = models.BooleanField(default=True)
    date_joined = models.DateTimeField(default=now)
    organisation = models.ForeignKey(
        Organisation, null=True, blank=True, on_delete=models.PROTECT, related_name="users"
    )

    USERNAME_FIELD = "email"
    # Annotated so type checkers see create_user. django-stubs types Model.objects as Manager[Self],
    # which a concrete manager can't match exactly (a known stubs limit), hence the one ignore.
    objects: ClassVar[UserManager] = UserManager()  # pyright: ignore[reportIncompatibleVariableOverride]

    def __str__(self) -> str:
        return f"user {self.pk}"  # never the email: this text ends up in logs and errors
