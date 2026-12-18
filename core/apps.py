from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "ส่วนกลาง"

    def ready(self):
        from . import registry, signals  # noqa: F401  (signals registers receivers)

        # Planned modules. They show in the menu as "เร็วๆ นี้" and can already be
        # given permissions, so admins can set groups up before the module ships.
        # When a module is built, its own app re-registers it with a frontend_path.
        registry.register(
            registry.ModuleSpec(
                key="review",
                name="รีวิวเอกสาร",
                description="ส่งเอกสารให้หลายคนรีวิวต่อกันเป็นขั้น รู้ว่าค้างที่ใคร",
                icon="review",
                order=20,
            )
        )
        registry.register(
            registry.ModuleSpec(
                key="documents",
                name="ฟอร์มเอกสาร",
                description="กรอกฟอร์มในเว็บ ปริ้นออกมาเหมือนฟอร์มกระดาษ เก็บตามวัน",
                icon="forms",
                order=30,
            )
        )
