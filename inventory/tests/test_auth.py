"""Tokens are signed with a throwaway key; only Google's public-certificate download is replaced."""
import datetime
import time
from unittest import mock

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from google.auth import crypt, jwt


def make_keys():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now).not_valid_after(now + datetime.timedelta(days=1))
            .sign(key, hashes.SHA256()))
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
    return crypt.RSASigner.from_string(private, key_id="k1"), cert.public_bytes(serialization.Encoding.PEM).decode()


SIGNER, CERT = make_keys()


def token(signer=SIGNER, provider="google.com", **overrides):
    now = int(time.time())
    claims = {"iss": "https://securetoken.google.com/demo", "aud": "demo", "sub": "uid123", "iat": now,
              "exp": now + 3600, "auth_time": now, "email": "Dara@gmail.com", "email_verified": True,
              "firebase": {"sign_in_provider": provider}}
    claims.update(overrides)
    return jwt.encode(signer, claims).decode()


@override_settings(FIREBASE_API_KEY="k", FIREBASE_PROJECT_ID="demo", FIREBASE_AUTH_DOMAIN="demo.firebaseapp.com",
                   STAFF_EMAILS=set(), ALLOWED_EMAILS=set())
@mock.patch("google.oauth2.id_token._fetch_certs", return_value={"k1": CERT})
class FirebaseLoginTests(TestCase):
    def post(self, value):
        return self.client.post("/auth/firebase/", {"id_token": value})

    def assert_rejected(self, value):
        self.assertEqual(self.post(value).status_code, 403)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(User.objects.count(), 0)

    def test_verified_gmail_signs_in_read_only(self, _):
        self.assertEqual(self.post(token()).status_code, 200)
        user = User.objects.get()
        self.assertEqual((user.email, user.is_staff, user.has_usable_password()), ("dara@gmail.com", False, False))
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_staff_email_gets_full_access(self, _):
        with self.settings(STAFF_EMAILS={"dara@gmail.com"}):
            self.post(token())
        self.assertTrue(User.objects.get().is_superuser)

    def test_removing_staff_allowlist_revokes_role_on_next_sign_in(self, _):
        with self.settings(STAFF_EMAILS={"dara@gmail.com"}):
            self.assertEqual(self.post(token()).status_code, 200)
        self.assertTrue(User.objects.get().is_staff)

        with self.settings(STAFF_EMAILS=set()):
            self.assertEqual(self.post(token()).status_code, 200)
        user = User.objects.get()
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_oversized_firebase_token_is_rejected(self, _):
        response = self.post("x" * 8193)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(User.objects.count(), 0)

    def test_unverified_email_is_rejected(self, _):
        self.assert_rejected(token(email_verified=False))

    def test_non_gmail_is_rejected(self, _):
        self.assert_rejected(token(email="someone@example.com"))
        self.assert_rejected(token(email="someone@gmail.com.example.com"))

    def test_other_providers_are_rejected(self, _):
        self.assert_rejected(token(provider="password"))
        self.assert_rejected(token(provider="anonymous"))

    def test_forged_or_wrong_tokens_are_rejected(self, _):
        other_signer, _cert = make_keys()
        self.assertEqual(self.post("").status_code, 400)
        for bad in ("not-a-token", token(signer=other_signer), token(aud="other"),
                    token(iss="https://securetoken.google.com/other"), token(exp=int(time.time()) - 100),
                    token(auth_time=int(time.time()) - 3600)):
            with self.subTest(bad=bad[-20:]):
                self.assert_rejected(bad)

    def test_access_list(self, _):
        with self.settings(ALLOWED_EMAILS={"other@gmail.com"}):
            self.assert_rejected(token())

    def test_disabled_account_cannot_sign_in(self, _):
        User.objects.create(username="uid123", is_active=False)
        self.assertEqual(self.post(token()).status_code, 403)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_password_logins_are_gone(self, _):
        self.assertRedirects(self.client.get("/admin/login/"), "/login/")
        self.assertContains(self.client.get("/login/"), "Continue with Google")
        self.assertNotContains(self.client.get("/login/"), 'type="password"')
