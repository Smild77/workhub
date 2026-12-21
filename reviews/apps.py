from django.apps import AppConfig


class ReviewsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "reviews"
    verbose_name = "รีวิวเอกสาร"

    def ready(self):
        from core import registry

        from . import services
        from .work import my_work, work_item

        registry.register(
            registry.ModuleSpec(
                key="review",
                name="รีวิวเอกสาร",
                description="ส่งเอกสารให้หลายคนรีวิวต่อกันเป็นขั้น รู้ว่าค้างที่ใคร",
                icon="review",
                order=20,
                frontend_path="/reviews/",
                my_work=my_work,
                work_item=work_item,
                can_view_object=services.can_view,
            )
        )
