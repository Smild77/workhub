from django.apps import AppConfig


class MaintenanceConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "maintenance"
    verbose_name = "แจ้งซ่อม"

    def ready(self):
        from core import registry

        from .work import my_work, work_item

        registry.register(
            registry.ModuleSpec(
                key="maintenance",
                name="แจ้งซ่อม",
                description="แจ้งซ่อม ติดตามงานช่าง ตรวจรับ และดูว่าอะไรค้างอยู่กี่วัน",
                icon="wrench",
                url_name="maintenance:dashboard",
                order=10,
                my_work=my_work,
                work_item=work_item,
            )
        )
