"""
SignUpForm asks for a name, an address and the country, not a password: the account is made with a random password
and the owner of the address chooses theirs with the link in the message that is sent (display.views.signup).
"""

from django.test import TestCase

from display.forms import SignUpForm


class TestSignUpForm(TestCase):
    def _form_data(self, **overrides):
        data = {"first_name": "Jane", "last_name": "Doe", "email": "Jane.Doe@example.com", "country": "NO"}
        data.update(overrides)
        return data

    def test_the_form_has_no_password_fields(self):
        self.assertNotIn("password", SignUpForm().fields)
        self.assertNotIn("password_confirm", SignUpForm().fields)

    def test_a_name_and_an_address_are_enough_and_the_address_is_lower_cased(self):
        form = SignUpForm(data=self._form_data())
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["email"], "jane.doe@example.com")

    def test_an_invalid_address_is_rejected(self):
        self.assertFalse(SignUpForm(data=self._form_data(email="not-an-address")).is_valid())
