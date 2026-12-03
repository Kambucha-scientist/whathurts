from datetime import date

import pytest
from flask import Flask
from werkzeug.datastructures import MultiDict

from what_hurts.forms import PatientForm
from what_hurts.models import User
from what_hurts.routes.reports import _normalize_disease


def test_password_hash_and_verification():
    first, second = User(), User()
    for user in (first, second):
        user.set_password("test-password")
        assert user.password_hash != "test-password"
        assert user.check_password("test-password")
        assert not user.check_password("wrong-password")
    assert first.password_hash != second.password_hash


def test_patient_form_parses_date():
    with Flask(__name__).test_request_context():
        form = PatientForm(
            MultiDict(
                {
                    "full_name": "Patient A",
                    "birth_date": "1990-02-28",
                    "phone": "123",
                    "address": "Test address",
                }
            ),
            meta={"csrf": False},
        )
        assert form.validate(), form.errors
        assert form.birth_date.data == date(1990, 2, 28)


def test_patient_form_rejects_missing_name_and_invalid_date():
    with Flask(__name__).test_request_context():
        form = PatientForm(
            MultiDict(
                {
                    "full_name": "",
                    "birth_date": "1990-02-30",
                    "phone": "123",
                    "address": "Test address",
                }
            ),
            meta={"csrf": False},
        )
        assert not form.validate()
        assert set(form.errors) == {"full_name", "birth_date"}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("  Diagnosis A  ", "Diagnosis A"),
        (" ", "Не указан"),
        (None, "Не указан"),
    ],
)
def test_normalize_disease(value, expected):
    assert _normalize_disease(value) == expected
