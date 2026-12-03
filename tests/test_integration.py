import csv
import unittest
from datetime import UTC, date, datetime
from io import StringIO
from unittest.mock import patch
from urllib.parse import urlsplit

from what_hurts import create_app
from what_hurts.config import Config
from what_hurts.extensions import db
from what_hurts.models import Call, EventLog, Medicine, Patient, User

PASSWORD = "fixture-password"
PATIENT = {
    "full_name": "Patient A",
    "birth_date": "1990-02-28",
    "phone": "123",
    "address": "Test address",
}


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        with patch.multiple(
            Config,
            create=True,
            TESTING=True,
            SECRET_KEY="test-only",
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            WTF_CSRF_ENABLED=False,
        ):
            self.app = create_app()
        self.addCleanup(self.dispose_database)
        self.client = self.app.test_client()
        self.ids = {}
        with self.app.app_context():
            db.create_all()
            for name, role in (
                ("doctor", "doctor"),
                ("other", "doctor"),
                ("analyst", "analyst"),
                ("admin", "admin"),
                ("inactive", "doctor"),
            ):
                user = User(
                    username=name,
                    full_name=name.title(),
                    role=role,
                    is_active=name != "inactive",
                )
                user.set_password(PASSWORD)
                db.session.add(user)
                db.session.flush()
                self.ids[name] = user.id

            patient = Patient(**{**PATIENT, "birth_date": date(1990, 2, 28)})
            medicine = Medicine(name="Medicine A")
            db.session.add_all([patient, medicine])
            db.session.commit()
            self.patient_id = patient.id
            self.medicine_id = medicine.id

    def dispose_database(self):
        with self.app.app_context():
            db.engine.dispose()

    def assert_redirect(self, response, path):
        self.assertEqual(response.status_code, 302)
        self.assertEqual(urlsplit(response.location).path, path)

    def login(self, username):
        response = self.client.post(
            "/login", data={"username": username, "password": PASSWORD}
        )
        self.assert_redirect(response, "/")

    def add_call(self, doctor="doctor", day=10, diagnosis="Diagnosis A"):
        with self.app.app_context():
            call = Call(
                patient_id=self.patient_id,
                doctor_id=self.ids[doctor],
                datetime=datetime(2026, 11, day, 9),
                complaints="Fixture complaint",
                diagnosis=diagnosis,
            )
            db.session.add(call)
            db.session.commit()
            return call.id

    def call_data(self):
        return {
            "patient_id": str(self.patient_id),
            "datetime": "2026-11-10T09:00",
            "complaints": "Fixture complaint",
            "examination_results": "Fixture exam",
            "diagnosis": "Diagnosis A",
            "recommendations": "Fixture recommendation",
            "medicine_ids": [str(self.medicine_id)],
        }

    def csv_rows(self, path, filename):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "text/csv")
        self.assertEqual(
            response.headers["Content-Disposition"],
            f"attachment; filename={filename}",
        )
        return list(
            csv.reader(
                StringIO(response.data.decode("utf-8-sig")), delimiter=";"
            )
        )

    def test_guest_requires_login(self):
        for path in ("/", "/patients/", "/calls/", "/reports/export.csv"):
            with self.subTest(path=path):
                self.assert_redirect(self.client.get(path), "/login")

    def test_login_logout_and_audit(self):
        self.login("doctor")
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assert_redirect(self.client.get("/logout"), "/login")
        self.assert_redirect(self.client.get("/calls/my"), "/login")
        with self.app.app_context():
            events = db.session.execute(
                db.select(EventLog).order_by(EventLog.id)
            ).scalars()
            self.assertEqual(
                [(e.action, e.user_id) for e in events],
                [
                    ("login", self.ids["doctor"]),
                    ("logout", self.ids["doctor"]),
                ],
            )

    def test_inactive_account_cannot_log_in(self):
        response = self.client.post(
            "/login", data={"username": "inactive", "password": PASSWORD}
        )
        self.assertEqual(response.status_code, 200)
        self.assert_redirect(self.client.get("/patients/"), "/login")

    def test_five_failures_temporarily_lock_account(self):
        for _ in range(5):
            response = self.client.post(
                "/login", data={"username": "doctor", "password": "wrong"}
            )
            self.assertEqual(response.status_code, 200)
        with self.app.app_context():
            user = db.session.get(User, self.ids["doctor"])
            now = datetime.now(UTC).replace(tzinfo=None)
            self.assertGreater(user.locked_until, now)
            self.assertEqual(
                EventLog.query.filter_by(action="login_failed").count(), 5
            )
        response = self.client.post(
            "/login", data={"username": "doctor", "password": PASSWORD}
        )
        self.assertEqual(response.status_code, 200)
        self.assert_redirect(self.client.get("/calls/my"), "/login")

    def test_doctor_cannot_open_global_calls_reports_or_admin(self):
        self.login("doctor")
        for path in ("/calls/", "/reports/", "/admin/users"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 403)

    def test_analyst_can_read_but_cannot_write(self):
        self.login("analyst")
        for path in ("/calls/", "/reports/"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        for path in (
            "/patients/create",
            "/calls/create",
            "/medicines/create",
            "/admin/users/create",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.post(path).status_code, 403)

    def test_create_and_update_patient(self):
        self.login("doctor")
        data = {**PATIENT, "full_name": "Patient B"}
        self.assert_redirect(
            self.client.post("/patients/create", data=data), "/patients/"
        )
        self.assertIn(b"Patient B", self.client.get("/patients/").data)
        with self.app.app_context():
            patient_id = (
                Patient.query.filter_by(full_name="Patient B").one().id
            )
        path = f"/patients/{patient_id}"
        data["address"] = "Updated address"
        self.assert_redirect(self.client.post(f"{path}/edit", data=data), path)
        detail = self.client.get(path)
        self.assertEqual(detail.status_code, 200)
        self.assertIn(b"Updated address", detail.data)
        with self.app.app_context():
            self.assertEqual(
                db.session.get(Patient, patient_id).address, "Updated address"
            )

    def test_create_and_edit_call_with_relationships(self):
        self.login("doctor")
        data = self.call_data()
        response = self.client.post("/calls/create", data=data)
        with self.app.app_context():
            call = Call.query.one()
            path = f"/calls/{call.id}"
            self.assertEqual(call.patient.id, self.patient_id)
            self.assertEqual(call.doctor.id, self.ids["doctor"])
            self.assertEqual(
                [m.id for m in call.medicines], [self.medicine_id]
            )
            self.assertEqual(call.datetime, datetime(2026, 11, 10, 9))
            for field in (
                "complaints",
                "examination_results",
                "diagnosis",
                "recommendations",
            ):
                self.assertEqual(getattr(call, field), data[field])
        self.assert_redirect(response, path)
        self.assertIn(
            b"Diagnosis A",
            self.client.get(f"/patients/{self.patient_id}").data,
        )
        data.update(diagnosis="Updated diagnosis", medicine_ids=[])
        self.assert_redirect(self.client.post(f"{path}/edit", data=data), path)
        self.assertIn(b"Updated diagnosis", self.client.get(path).data)
        with self.app.app_context():
            call = Call.query.one()
            self.assertEqual(call.diagnosis, "Updated diagnosis")
            self.assertEqual(call.medicines, [])
            actions = {event.action for event in EventLog.query.all()}
            self.assertTrue({"call_create", "call_edit"} <= actions)

    def test_call_requires_existing_patient(self):
        self.login("doctor")
        data = {**self.call_data(), "patient_id": "9999"}
        self.assertEqual(
            self.client.post("/calls/create", data=data).status_code, 200
        )
        with self.app.app_context():
            self.assertEqual(Call.query.count(), 0)

    def test_doctor_sees_only_own_calls_in_personal_list(self):
        own = self.add_call(diagnosis="Own diagnosis")
        foreign = self.add_call(doctor="other", diagnosis="Foreign diagnosis")
        self.login("doctor")
        response = self.client.get("/calls/my")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Own diagnosis", response.data)
        self.assertNotIn(b"Foreign diagnosis", response.data)
        self.assertEqual(self.client.get(f"/calls/{own}").status_code, 200)
        self.assertEqual(self.client.get(f"/calls/{foreign}").status_code, 403)
        self.assertEqual(
            self.client.post(f"/calls/{foreign}/edit").status_code, 403
        )

    def test_doctor_adds_medicine_to_catalog(self):
        self.login("doctor")
        data = {
            "name": "Medicine B",
            "description": "Fixture description",
            "characteristics": "Fixture characteristics",
        }
        self.assert_redirect(
            self.client.post("/medicines/create", data=data), "/medicines/"
        )
        self.assertIn(b"Medicine B", self.client.get("/medicines/").data)
        with self.app.app_context():
            medicine = Medicine.query.filter_by(name="Medicine B").one()
            self.assertEqual(medicine.description, data["description"])
            self.assertEqual(medicine.characteristics, data["characteristics"])
            event = EventLog.query.filter_by(action="medicine_add").one()
            self.assertEqual(event.user_id, self.ids["doctor"])

    def test_analyst_filters_global_calls_by_date_and_doctor(self):
        self.add_call(diagnosis="Included diagnosis")
        self.add_call(doctor="other", diagnosis="Different doctor")
        self.add_call(day=11, diagnosis="Different day")
        self.login("analyst")
        response = self.client.get(
            "/calls/",
            query_string={
                "start_date": "2026-11-10",
                "end_date": "2026-11-10",
                "doctor_id": self.ids["doctor"],
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Included diagnosis", response.data)
        self.assertNotIn(b"Different doctor", response.data)
        self.assertNotIn(b"Different day", response.data)

    def test_reports_aggregate_and_export_filtered_calls(self):
        self.add_call()
        self.add_call()
        self.add_call(doctor="other", day=11, diagnosis="Outside period")
        self.login("analyst")
        date_filter = "?start_date=2026-11-10&end_date=2026-11-10"
        summary = self.client.get("/reports/summary" + date_filter)
        self.assertEqual(summary.status_code, 200)
        self.assertIn(b"<td>Doctor</td><td>2</td>", summary.data)
        self.assertNotIn(b"<td>Other</td>", summary.data)
        diseases = self.csv_rows(
            "/reports/by-disease.csv" + date_filter, "diseases.csv"
        )
        self.assertEqual(diseases[1:], [["Diagnosis A", "1", "2"]])
        calls = self.csv_rows(
            "/reports/export.csv" + date_filter, "report.csv"
        )
        self.assertEqual(
            calls[1:],
            [["10.11.2026 09:00", "Doctor", "Patient A", "Diagnosis A"]] * 2,
        )

    def test_admin_creates_and_changes_user(self):
        self.login("admin")
        self.assertEqual(self.client.get("/calls/").status_code, 200)
        self.assertEqual(self.client.get("/reports/").status_code, 200)
        data = {
            "full_name": "New User",
            "username": "new-user",
            "role": "doctor",
            "is_active": "y",
            "password": PASSWORD,
        }
        self.assert_redirect(
            self.client.post("/admin/users/create", data=data), "/admin/users"
        )
        with self.app.app_context():
            user = User.query.filter_by(username="new-user").one()
            self.assertEqual(user.role, "doctor")
            self.assertTrue(user.is_active)
            user_id = user.id
        data.update(role="analyst", password="")
        del data["is_active"]
        path = f"/admin/users/{user_id}/edit"
        self.assert_redirect(self.client.post(path, data=data), "/admin/users")
        with self.app.app_context():
            user = db.session.get(User, user_id)
            self.assertEqual(user.role, "analyst")
            self.assertFalse(user.is_active)
            self.assertTrue(user.check_password(PASSWORD))
            actions = {event.action for event in EventLog.query.all()}
            self.assertTrue({"user_create", "user_edit"} <= actions)
        self.assertEqual(self.client.get("/admin/events").status_code, 200)
