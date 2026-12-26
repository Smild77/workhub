"""
python manage.py demo_login     # which log-in works on this database

local.cmd creates admin with demo1234, pilot.cmd with admin1234, and both open the same
database afterwards. The launchers print this, so the password on screen is one that works.
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from pilot.pilot_runner import ADMIN_PASSWORD

from .seed_demo import PASSWORD, USERS


class Command(BaseCommand):
    help = "Print the demo log-ins that work on this database. Only ever shows the two known demo passwords."

    def handle(self, *args, **options):
        admin = get_user_model().objects.filter(username="admin").first()
        if admin:
            known = next((p for p in (PASSWORD, ADMIN_PASSWORD) if admin.check_password(p)), "(รหัสที่เปลี่ยนไว้)")
            self.stdout.write(f"  - บัญชีผู้ดูแล       : admin / {known}")
        names = ", ".join(username for username, *_ in USERS)
        self.stdout.write(f"  - บัญชีทดลองอื่นๆ     : {names} / {PASSWORD} (ถ้ายังไม่ได้เปลี่ยน)")
