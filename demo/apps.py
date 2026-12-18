from django.apps import AppConfig


class DemoConfig(AppConfig):
    """Demo data only (manage.py seed_demo). No models."""

    name = "demo"
    verbose_name = "ข้อมูลตัวอย่าง"
