from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .models import Appointment, Client, Collection, Lead, Note, Package, User


class WorkflowTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("boss", password="x-pass-12345", role=User.ROLE_ADMIN, is_staff=True)
        self.fu = User.objects.create_user("fu", password="x-pass-12345", role=User.ROLE_FOLLOWUP)
        self.cons = User.objects.create_user("cons", password="x-pass-12345", role=User.ROLE_CONSULTANT)

    def login(self, user):
        self.client.force_login(user)

    def test_full_pipeline(self):
        # 1. Follow-up uploads a list
        self.login(self.fu)
        csv = b"Name,Phone Number,Email,Source\nJane Doe,555-123-4567,jane@x.com,Webinar\nBob Smith,(555) 222-3333,bad-email,Ad\n,,,\n"
        r = self.client.post(reverse("leads_upload"), {"name": "Dec list", "skip_duplicates": "on",
                                                       "file": SimpleUploadedFile("list.csv", csv)})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Lead.objects.count(), 2)
        jane = Lead.objects.get(first_name="Jane")
        self.assertEqual(jane.phone, "(555) 123-4567")
        self.assertEqual(jane.extra, {"Source": "Webinar"})
        bob = Lead.objects.get(first_name="Bob")
        self.assertEqual(bob.email, "")

        # duplicate upload is skipped
        self.client.post(reverse("leads_upload"), {"skip_duplicates": "on", "file": SimpleUploadedFile("again.csv", csv)})
        self.assertEqual(Lead.objects.count(), 2)

        # 2. Outcomes
        self.client.post(reverse("lead_outcome", args=[bob.pk]), {"outcome": "disconnected"})
        bob.refresh_from_db()
        self.assertEqual(bob.stage, Lead.STAGE_DISCONNECTED)

        r = self.client.post(reverse("lead_outcome", args=[jane.pk]), {
            "outcome": "appointment", "date": "2026-12-10", "time": "14:30",
            "consultant": str(self.cons.pk), "notes": "Wants the pro course",
        })
        jane.refresh_from_db()
        self.assertEqual(jane.stage, Lead.STAGE_APPOINTMENT)
        appt = Appointment.objects.get(lead=jane)
        self.assertEqual(appt.consultant, self.cons)

        # 3. Everyone sees it on the calendar
        r = self.client.get(reverse("calendar") + "?y=2026&m=12")
        self.assertContains(r, "Jane Doe")
        # follow-up can't see Working
        self.assertEqual(self.client.get(reverse("working")).status_code, 403)

        # 4. Consultant leaves notes -> Working
        self.login(self.cons)
        self.client.post(reverse("appointment_detail", args=[appt.pk]), {"action": "note", "body": "Great call"})
        jane.refresh_from_db()
        self.assertEqual(jane.stage, Lead.STAGE_WORKING)
        self.assertContains(self.client.get(reverse("working")), "Jane Doe")

        # 5. Mark sale
        pkg = Package.objects.first()
        r = self.client.post(reverse("mark_sale", args=[jane.pk]), {"package": pkg.pk, "amount": "$2,500.00", "notes": "2 payments"})
        client = Client.objects.get(lead=jane)
        self.assertRedirects(r, client.get_absolute_url())
        jane.refresh_from_db()
        self.assertEqual(jane.stage, Lead.STAGE_SOLD)
        col = Collection.objects.get(client=client)
        self.assertEqual(col.amount, Decimal("2500.00"))

        # 6. Searchable clients
        self.assertContains(self.client.get(reverse("clients") + "?q=jane"), "Jane Doe")
        self.assertContains(self.client.get(reverse("clients") + "?q=4567"), "Jane Doe")
        self.assertNotContains(self.client.get(reverse("clients") + "?q=zzz"), "Jane Doe")

        # 7. Collecting
        self.assertContains(self.client.get(reverse("collections")), "2,500.00")
        self.client.post(reverse("collection_update", args=[col.pk]), {"action": "notes", "notes": "Paying Friday"})
        self.client.post(reverse("collection_update", args=[col.pk]), {"action": "collect", "notes": "Paid by card"})
        col.refresh_from_db()
        self.assertEqual(col.status, Collection.STATUS_COLLECTED)
        self.assertEqual(col.collected_by, self.cons)

        # 8. History stays in client file
        r = self.client.get(client.get_absolute_url())
        for text in ["Appointment set", "Great call", "Sale: $2,500.00", "Collected $2,500.00", "Paying Friday"]:
            self.assertContains(r, text)

        # every page renders for every role
        for user in (self.admin, self.fu, self.cons):
            self.login(user)
            for name in ("dashboard", "leads", "calendar", "working", "clients", "collections"):
                code = self.client.get(reverse(name)).status_code
                self.assertIn(code, (200, 403), (user.username, name))
            self.assertEqual(self.client.get(reverse("pulse")).status_code, 200)
        self.login(self.admin)
        for url in (jane.get_absolute_url(), appt.get_absolute_url(), client.get_absolute_url()):
            self.assertEqual(self.client.get(url).status_code, 200)
        self.assertTrue(Note.objects.filter(client=client, kind=Note.KIND_OUTCOME).count() == 0)

    def test_login_required(self):
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 302)
        self.assertEqual(self.client.get(reverse("pulse")).status_code, 302)

    def test_xlsx_upload(self):
        from io import BytesIO
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.append(["First Name", "Last Name", "Cell", "Company"])
        ws.append(["Ann", "Lee", 15551234567, "Acme"])
        buf = BytesIO()
        wb.save(buf)
        self.login(self.admin)
        self.client.post(reverse("leads_upload"), {"file": SimpleUploadedFile("l.xlsx", buf.getvalue())})
        lead = Lead.objects.get()
        self.assertEqual((lead.full_name, lead.phone, lead.company), ("Ann Lee", "(555) 123-4567", "Acme"))
