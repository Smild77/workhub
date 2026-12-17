from django import forms
from django.conf import settings

from core.services import validate_upload
from core.templatetags.workhub import display_name

from .models import Machine, Ticket


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    """Several files in one input (Django docs recipe) + our size/type check."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput(attrs={"accept": "image/*,.pdf,.doc,.docx,.xls,.xlsx"}))
        kwargs.setdefault("required", False)
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single = super().clean
        if isinstance(data, (list, tuple)):
            files = [single(d, initial) for d in data if d]
        else:
            files = [single(data, initial)] if data else []
        for f in files:
            validate_upload(f)
        return files


def files_help():
    return f"เลือกได้หลายไฟล์ ไฟล์ละไม่เกิน {settings.WORKHUB_MAX_UPLOAD_MB} MB · ถ่ายจากกล้องมือถือได้เลย"


class MachineChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.code} · {obj.name}" + (f" ({obj.location})" if obj.location else "")


class TicketForm(forms.ModelForm):
    machine = MachineChoiceField(
        queryset=Machine.objects.filter(is_active=True),
        required=False,
        label="เครื่อง",
        empty_label="— ไม่ใช่เครื่องจักร / ไม่มีในรายการ —",
    )
    files = MultipleFileField(label="รูป / ไฟล์ประกอบ")

    class Meta:
        model = Ticket
        fields = ["machine", "location", "title", "description", "priority", "due_date"]
        widgets = {
            "title": forms.TextInput(attrs={"placeholder": "เช่น สายพานไม่หมุน, ไฟห้องเก็บของดับ"}),
            "description": forms.Textarea(
                attrs={"rows": 4, "placeholder": "เกิดตอนไหน เป็นบ่อยไหม มีเสียง/กลิ่น/ไฟเตือนอะไร"}
            ),
            "location": forms.TextInput(attrs={"placeholder": "เช่น ห้องน้ำชั้น 2, หน้าคลังสินค้า"}),
            "due_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }
        help_texts = {
            "location": "ใส่เมื่อไม่ได้เลือกเครื่อง",
            "due_date": "ไม่ใส่ก็ได้",
        }

    def __init__(self, *args, **kwargs):
        include_files = kwargs.pop("include_files", True)
        super().__init__(*args, **kwargs)
        if include_files:
            self.fields["files"].help_text = files_help()
        else:
            del self.fields["files"]

    def clean(self):
        data = super().clean()
        if not data.get("machine") and not (data.get("location") or "").strip():
            self.add_error("location", "เลือกเครื่อง หรือบอกพื้นที่ อย่างใดอย่างหนึ่ง")
        return data


class CompleteForm(forms.Form):
    cause = forms.CharField(
        label="สาเหตุ", required=False, widget=forms.Textarea(attrs={"rows": 3, "placeholder": "ถ้ารู้"})
    )
    action_taken = forms.CharField(label="สิ่งที่แก้ไข", widget=forms.Textarea(attrs={"rows": 3}))
    parts_used = forms.CharField(
        label="อะไหล่ที่ใช้",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "ชื่อ / จำนวน (ถ้ามี)"}),
    )
    work_minutes = forms.IntegerField(label="เวลาที่ใช้ซ่อม (นาที)", required=False, min_value=0, max_value=100000)
    note = forms.CharField(label="ฝากถึงผู้แจ้ง", required=False, widget=forms.TextInput())
    files = MultipleFileField(label="รูปหลังซ่อม / เอกสาร")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["files"].help_text = files_help()


class NoteForm(forms.Form):
    note = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}))


class AssignForm(forms.Form):
    assignee = forms.ModelChoiceField(queryset=None, required=False, label="มอบหมายให้", empty_label="— ยังไม่มอบหมาย —")

    def __init__(self, *args, users=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assignee"].queryset = users
        self.fields["assignee"].label_from_instance = display_name


class CommentForm(forms.Form):
    text = forms.CharField(
        label="ความคิดเห็น",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "พิมพ์ข้อความถึงผู้แจ้ง / ช่าง"}),
    )
    files = MultipleFileField(label="แนบไฟล์")


class MachineForm(forms.ModelForm):
    class Meta:
        model = Machine
        fields = ["code", "name", "location", "note", "is_active"]
        widgets = {"note": forms.Textarea(attrs={"rows": 3})}
        help_texts = {"code": "ใช้ในลิงก์และ QR — ใช้ตัวอังกฤษ ตัวเลข และขีดกลาง เช่น CNC-01"}

    def clean_code(self):
        import re

        code = self.cleaned_data["code"].strip().upper()
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]*", code):
            raise forms.ValidationError("ใช้ได้เฉพาะ A-Z, 0-9, ขีดกลาง และขีดล่าง")
        return code


class TicketFilterForm(forms.Form):
    q = forms.CharField(required=False, label="ค้นหา")
    machine = MachineChoiceField(queryset=Machine.objects.all(), required=False, label="เครื่อง", empty_label="ทุกเครื่อง")
    assignee = forms.ModelChoiceField(queryset=None, required=False, label="ช่าง", empty_label="ทุกคน")
    priority = forms.TypedChoiceField(
        choices=[("", "ทุกระดับ")] + list(Ticket.Priority.choices),
        required=False,
        coerce=int,
        empty_value=None,
        label="ความเร่งด่วน",
    )

    def __init__(self, *args, users=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assignee"].queryset = users
        self.fields["assignee"].label_from_instance = display_name
