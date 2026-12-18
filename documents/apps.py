from django.apps import AppConfig


class DocumentsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "documents"
    verbose_name = "ฟอร์มเอกสาร"

    def ready(self):
        from core import registry

        from . import receivers  # noqa: F401  (connects the review signals)
        from .work import my_work, work_item

        registry.register(
            registry.ModuleSpec(
                key="documents",
                name="ฟอร์มเอกสาร",
                description="กรอกฟอร์มในเว็บ ดาวน์โหลดเป็น Word/Excel เหมือนฟอร์มกระดาษ เก็บตามวัน ส่งรีวิวได้",
                icon="forms",
                order=30,
                frontend_path="/documents/",
                my_work=my_work,
                work_item=work_item,
            )
        )
