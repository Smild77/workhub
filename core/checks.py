"""System checks."""

from django.core.checks import Tags, Warning, register
from django.db.utils import DatabaseError


@register(Tags.database)
def doc_year_mode_matches_env(app_configs, databases=None, **kwargs):
    """Warn when WORKHUB_DOC_YEAR (.env) differs from the year mode locked in the database."""
    from .models import SystemSetting
    from .services import DOC_YEAR_KEY, configured_year_mode

    try:
        stored = SystemSetting.objects.filter(key=DOC_YEAR_KEY).values_list("value", flat=True).first()
    except DatabaseError:  # not migrated yet
        return []
    if stored and stored != configured_year_mode():
        return [
            Warning(
                f"WORKHUB_DOC_YEAR asks for '{configured_year_mode()}' but document numbers are locked to "
                f"'{stored}' (saved when the first number was issued). The .env value is ignored.",
                hint=f"Set WORKHUB_DOC_YEAR={stored} in .env to match, or leave it as is.",
                id="core.W001",
            )
        ]
    return []
