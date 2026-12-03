import csv
from datetime import UTC, date, datetime
from io import StringIO
from unittest.mock import patch
from urllib.parse import urlsplit

import pytest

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


class Scenario:
    def __init__(self):
        with patch.multiple(
            Config,
            create=True,
            TESTING=True,
            SECRET_KEY="test-only",
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            WTF_CSRF_ENABLED=False,
        ):
            self.app = create_app()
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
        assert response.status_code == 302
        assert urlsplit(response.location).path == path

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
        assert response.status_code == 200
        assert response.mimetype == "text/csv"
        assert (
            response.headers["Content-Disposition"]
            == f"attachment; filename={filename}"
        )
        return list(
            csv.reader(
                StringIO(response.data.decode("utf-8-sig")), delimiter=";"
            )
        )


@pytest.fixture
def scenario():
    case = Scenario()
    try:
        yield case
    finally:
        case.dispose_database()


def test_guest_requires_login(scenario):
    for path in ("/", "/patients/", "/calls/", "/reports/export.csv"):
        scenario.assert_redirect(scenario.client.get(path), "/login")


def test_login_logout_and_audit(scenario):
    scenario.login("doctor")
    assert scenario.client.get("/").status_code == 200
    scenario.assert_redirect(scenario.client.get("/logout"), "/login")
    scenario.assert_redirect(scenario.client.get("/calls/my"), "/login")
    with scenario.app.app_context():
        events = db.session.execute(
            db.select(EventLog).order_by(EventLog.id)
        ).scalars()
        assert [(e.action, e.user_id) for e in events] == [
            ("login", scenario.ids["doctor"]),
            ("logout", scenario.ids["doctor"]),
        ]


def test_inactive_account_cannot_log_in(scenario):
    response = scenario.client.post(
        "/login", data={"username": "inactive", "password": PASSWORD}
    )
    assert response.status_code == 200
    scenario.assert_redirect(scenario.client.get("/patients/"), "/login")


def test_five_failures_temporarily_lock_account(scenario):
    for _ in range(5):
        response = scenario.client.post(
            "/login", data={"username": "doctor", "password": "wrong"}
        )
        assert response.status_code == 200
    with scenario.app.app_context():
        user = db.session.get(User, scenario.ids["doctor"])
        now = datetime.now(UTC).replace(tzinfo=None)
        assert user.locked_until > now
        assert EventLog.query.filter_by(action="login_failed").count() == 5
    response = scenario.client.post(
        "/login", data={"username": "doctor", "password": PASSWORD}
    )
    assert response.status_code == 200
    scenario.assert_redirect(scenario.client.get("/calls/my"), "/login")


def test_doctor_cannot_open_global_calls_reports_or_admin(scenario):
    scenario.login("doctor")
    for path in ("/calls/", "/reports/", "/admin/users"):
        assert scenario.client.get(path).status_code == 403


def test_analyst_can_read_but_cannot_write(scenario):
    scenario.login("analyst")
    for path in ("/calls/", "/reports/"):
        assert scenario.client.get(path).status_code == 200
    for path in (
        "/patients/create",
        "/calls/create",
        "/medicines/create",
        "/admin/users/create",
    ):
        assert scenario.client.post(path).status_code == 403


def test_create_and_update_patient(scenario):
    scenario.login("doctor")
    data = {**PATIENT, "full_name": "Patient B"}
    scenario.assert_redirect(
        scenario.client.post("/patients/create", data=data), "/patients/"
    )
    assert b"Patient B" in scenario.client.get("/patients/").data
    with scenario.app.app_context():
        patient_id = Patient.query.filter_by(full_name="Patient B").one().id
    path = f"/patients/{patient_id}"
    data["address"] = "Updated address"
    scenario.assert_redirect(
        scenario.client.post(f"{path}/edit", data=data), path
    )
    detail = scenario.client.get(path)
    assert detail.status_code == 200
    assert b"Updated address" in detail.data
    with scenario.app.app_context():
        assert db.session.get(Patient, patient_id).address == "Updated address"


def test_create_and_edit_call_with_relationships(scenario):
    scenario.login("doctor")
    data = scenario.call_data()
    response = scenario.client.post("/calls/create", data=data)
    with scenario.app.app_context():
        call = Call.query.one()
        path = f"/calls/{call.id}"
        assert call.patient.id == scenario.patient_id
        assert call.doctor.id == scenario.ids["doctor"]
        assert [m.id for m in call.medicines] == [scenario.medicine_id]
        assert call.datetime == datetime(2026, 11, 10, 9)
        for field in (
            "complaints",
            "examination_results",
            "diagnosis",
            "recommendations",
        ):
            assert getattr(call, field) == data[field]
    scenario.assert_redirect(response, path)
    assert (
        b"Diagnosis A"
        in scenario.client.get(f"/patients/{scenario.patient_id}").data
    )
    data.update(diagnosis="Updated diagnosis", medicine_ids=[])
    scenario.assert_redirect(
        scenario.client.post(f"{path}/edit", data=data), path
    )
    assert b"Updated diagnosis" in scenario.client.get(path).data
    with scenario.app.app_context():
        call = Call.query.one()
        assert call.diagnosis == "Updated diagnosis"
        assert call.medicines == []
        actions = {event.action for event in EventLog.query.all()}
        assert {"call_create", "call_edit"} <= actions


def test_call_requires_existing_patient(scenario):
    scenario.login("doctor")
    data = {**scenario.call_data(), "patient_id": "9999"}
    assert scenario.client.post("/calls/create", data=data).status_code == 200
    with scenario.app.app_context():
        assert Call.query.count() == 0


def test_doctor_sees_only_own_calls_in_personal_list(scenario):
    own = scenario.add_call(diagnosis="Own diagnosis")
    foreign = scenario.add_call(doctor="other", diagnosis="Foreign diagnosis")
    scenario.login("doctor")
    response = scenario.client.get("/calls/my")
    assert response.status_code == 200
    assert b"Own diagnosis" in response.data
    assert b"Foreign diagnosis" not in response.data
    assert scenario.client.get(f"/calls/{own}").status_code == 200
    assert scenario.client.get(f"/calls/{foreign}").status_code == 403
    assert scenario.client.post(f"/calls/{foreign}/edit").status_code == 403


def test_doctor_adds_medicine_to_catalog(scenario):
    scenario.login("doctor")
    data = {
        "name": "Medicine B",
        "description": "Fixture description",
        "characteristics": "Fixture characteristics",
    }
    scenario.assert_redirect(
        scenario.client.post("/medicines/create", data=data), "/medicines/"
    )
    assert b"Medicine B" in scenario.client.get("/medicines/").data
    with scenario.app.app_context():
        medicine = Medicine.query.filter_by(name="Medicine B").one()
        assert medicine.description == data["description"]
        assert medicine.characteristics == data["characteristics"]
        event = EventLog.query.filter_by(action="medicine_add").one()
        assert event.user_id == scenario.ids["doctor"]


def test_analyst_filters_global_calls_by_date_and_doctor(scenario):
    scenario.add_call(diagnosis="Included diagnosis")
    scenario.add_call(doctor="other", diagnosis="Different doctor")
    scenario.add_call(day=11, diagnosis="Different day")
    scenario.login("analyst")
    response = scenario.client.get(
        "/calls/",
        query_string={
            "start_date": "2026-11-10",
            "end_date": "2026-11-10",
            "doctor_id": scenario.ids["doctor"],
        },
    )
    assert response.status_code == 200
    assert b"Included diagnosis" in response.data
    assert b"Different doctor" not in response.data
    assert b"Different day" not in response.data


def test_reports_aggregate_and_export_filtered_calls(scenario):
    scenario.add_call()
    scenario.add_call()
    scenario.add_call(doctor="other", day=11, diagnosis="Outside period")
    scenario.login("analyst")
    date_filter = "?start_date=2026-11-10&end_date=2026-11-10"
    summary = scenario.client.get("/reports/summary" + date_filter)
    assert summary.status_code == 200
    assert b"<td>Doctor</td><td>2</td>" in summary.data
    assert b"<td>Other</td>" not in summary.data
    diseases = scenario.csv_rows(
        "/reports/by-disease.csv" + date_filter, "diseases.csv"
    )
    assert diseases[1:] == [["Diagnosis A", "1", "2"]]
    calls = scenario.csv_rows(
        "/reports/export.csv" + date_filter, "report.csv"
    )
    assert (
        calls[1:]
        == [["10.11.2026 09:00", "Doctor", "Patient A", "Diagnosis A"]] * 2
    )


def test_admin_creates_and_changes_user(scenario):
    scenario.login("admin")
    assert scenario.client.get("/calls/").status_code == 200
    assert scenario.client.get("/reports/").status_code == 200
    data = {
        "full_name": "New User",
        "username": "new-user",
        "role": "doctor",
        "is_active": "y",
        "password": PASSWORD,
    }
    scenario.assert_redirect(
        scenario.client.post("/admin/users/create", data=data), "/admin/users"
    )
    with scenario.app.app_context():
        user = User.query.filter_by(username="new-user").one()
        assert user.role == "doctor"
        assert user.is_active
        user_id = user.id
    data.update(role="analyst", password="")
    del data["is_active"]
    path = f"/admin/users/{user_id}/edit"
    scenario.assert_redirect(
        scenario.client.post(path, data=data), "/admin/users"
    )
    with scenario.app.app_context():
        user = db.session.get(User, user_id)
        assert user.role == "analyst"
        assert not user.is_active
        assert user.check_password(PASSWORD)
        actions = {event.action for event in EventLog.query.all()}
        assert {"user_create", "user_edit"} <= actions
    assert scenario.client.get("/admin/events").status_code == 200
