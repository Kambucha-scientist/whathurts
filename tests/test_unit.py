import unittest
from datetime import date

from flask import Flask
from werkzeug.datastructures import MultiDict

from what_hurts.forms import PatientForm
from what_hurts.models import User
from what_hurts.routes.reports import _normalize_disease


class UnitTests(unittest.TestCase):
    def test_password_hash_and_verification(self):
        first, second = User(), User()
        for user in (first, second):
            user.set_password("test-password")
            self.assertNotEqual(user.password_hash, "test-password")
            self.assertTrue(user.check_password("test-password"))
            self.assertFalse(user.check_password("wrong-password"))
        self.assertNotEqual(first.password_hash, second.password_hash)

    def test_patient_form_parses_date(self):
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
            self.assertTrue(form.validate(), form.errors)
            self.assertEqual(form.birth_date.data, date(1990, 2, 28))

    def test_patient_form_rejects_missing_name_and_invalid_date(self):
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
            self.assertFalse(form.validate())
            self.assertEqual(set(form.errors), {"full_name", "birth_date"})

    def test_normalize_disease(self):
        for value, expected in (
            ("  Diagnosis A  ", "Diagnosis A"),
            (" ", "Не указан"),
            (None, "Не указан"),
        ):
            with self.subTest(value=value):
                self.assertEqual(_normalize_disease(value), expected)
