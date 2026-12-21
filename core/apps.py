from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "ส่วนกลาง"

    def ready(self):
        from . import checks, signals  # noqa: F401  (signals registers receivers; checks registers system checks)

        # Modules register themselves with a frontend_path in their own
        # AppConfig.ready() (maintenance, reviews, documents). A module that is
        # planned but not built yet can be registered here without a frontend_path:
        # it shows in the menu as "เร็วๆ นี้" and can already be given permissions.
