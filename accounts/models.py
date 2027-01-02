"""The account behind every authenticated action.

A buyer verifying a product is not a User: verification is anonymous by design.
"""

# ---- External imports ----
from datetime import timedelta

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import IntegrityError, models, transaction
from django.db.models import Value
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

# ---- Types ----


class Role(models.TextChoices):
    ADMIN = "ADMIN", _("Administrator")
    COMPANY = "COMPANY", _("Company")
    HOLDER = "HOLDER", _("Holder")


# ---- Public API ----
#
# UserManager is declared before User because User's class body instantiates it.


class LoginAttempt(models.Model):
    """One row per (IP, email) failure streak.

    FR57 caps at five failures in fifteen minutes and answers every further
    attempt with the same message a wrong password returns (FR04), so the lock
    never announces itself. The same message keeps it impossible to tell a
    blocked address from an unknown one.
    """

    MAX_FAILURES = 5
    WINDOW_MINUTES = 15
    LOCK_MINUTES = 15

    email = models.EmailField()
    ip_address = models.GenericIPAddressField()
    failed_count = models.PositiveIntegerField(default=0)
    first_failed_at = models.DateTimeField(default=timezone.now)
    locked_until = models.DateTimeField(null=True, blank=True)
    last_attempt = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("email", "ip_address")]
        indexes = [
            models.Index(fields=["email", "-last_attempt"], name="login_attempt_email_time"),
        ]

    def __str__(self):
        return f"{self.email} from {self.ip_address}: {self.failed_count} failures"

    @classmethod
    def clear(cls, email, ip):
        """A successful login wipes the streak of that pair, if it has one."""
        cls.objects.filter(email=email, ip_address=ip).update(
            failed_count=0, first_failed_at=timezone.now(), locked_until=None
        )

    def is_locked(self):
        """The streak is in its cool-off period."""
        return self.locked_until is not None and self.locked_until > timezone.now()

    @classmethod
    def is_locked_out(cls, email, ip):
        return cls.objects.filter(
            email=email, ip_address=ip, locked_until__gt=timezone.now()
        ).exists()

    @classmethod
    def record_failure(cls, email, ip):
        """Count one failure for the pair.

        Read and written under a row lock, because a count read without one lets
        a burst of parallel guesses all read four and all write five, which is
        how a cap of five becomes a cap of fifty.
        """
        with transaction.atomic():
            try:
                with transaction.atomic():
                    attempt, _created = cls.objects.select_for_update().get_or_create(
                        email=email, ip_address=ip
                    )
            except IntegrityError:
                # Another request created the row between our read and our insert.
                attempt = cls.objects.select_for_update().get(email=email, ip_address=ip)
            attempt.register_failure()

    def register_failure(self):
        """A failed attempt increments the streak and locks after the cap."""
        now = timezone.now()
        if self.first_failed_at < now - timedelta(minutes=self.WINDOW_MINUTES):
            # Streak expired; start over.
            self.failed_count = 1
            self.first_failed_at = now
        else:
            self.failed_count += 1
        if self.failed_count >= self.MAX_FAILURES:
            self.locked_until = now + timedelta(minutes=self.LOCK_MINUTES)
        self.save(update_fields=["failed_count", "first_failed_at", "locked_until", "last_attempt"])


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields["role"] = Role.ADMIN

        if extra_fields.get("is_staff") is not True:
            raise ValueError("A superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("A superuser must have is_superuser=True.")

        return self.create_user(email, password, **extra_fields)

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("An email address is required.")
        extra_fields.setdefault("role", Role.HOLDER)
        user = self.model(email=self.normalize_email(email), **extra_fields)
        # set_password hashes with PBKDF2 and a salt unique to this record
        # (DBR11). The plain text is never assigned to a field.
        user.set_password(password)
        user.save(using=self._db)
        return user

    def get_by_natural_key(self, email):
        """How Django finds the account at login: the case typed does not matter.

        PostgreSQL lowers both sides, as the unique constraint on User does, so
        at most one account can match.
        """
        return self.alias(lowered=Lower("email")).get(lowered=Lower(Value(email)))


class User(AbstractBaseUser, PermissionsMixin):
    email = models.EmailField(unique=True)
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.HOLDER)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    class Meta:
        ordering = ["email"]
        constraints = [
            models.UniqueConstraint(
                Lower("email"),
                name="user_email_unique_ignoring_case",
                violation_error_message=_("This email address is already in use."),
            ),
        ]

    def __str__(self):
        return self.email

    @property
    def is_platform_admin(self):
        """Mirrors the soloAdministrador modifier of the prototype contracts."""
        return self.role == Role.ADMIN or self.is_superuser
