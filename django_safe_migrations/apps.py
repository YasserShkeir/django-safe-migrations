"""Django app configuration for django-safe-migrations."""

from django.apps import AppConfig


class DjangoSafeMigrationsConfig(AppConfig):
    """App configuration for Django Safe Migrations."""

    name = "django_safe_migrations"
    verbose_name = "Django Safe Migrations"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        """Register the (opt-in) migration-safety system check.

        It is tagged ``database``: Django runs such checks only for commands
        that name the databases to check (``migrate``, ``check --database``).
        """
        from django.core.checks import Tags, register

        from django_safe_migrations.checks import check_migration_safety

        register(check_migration_safety, Tags.database, "migrations")
