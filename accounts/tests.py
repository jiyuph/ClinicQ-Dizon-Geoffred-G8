import datetime
import shutil
import tempfile

from django.contrib.auth.hashers import identify_hasher
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from clinic.models import Patient

from .models import User

PASSWORD = "Str0ng-Pass-123"

# Smallest valid GIF, used to test profile photo uploads
TINY_GIF = (
    b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04"
    b"\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
)


def make_user(username, role=User.Role.PATIENT, **extra):
    return User.objects.create_user(
        username=username,
        email=extra.pop("email", f"{username}@example.com"),
        password=PASSWORD,
        role=role,
        **extra,
    )


class RegistrationTests(TestCase):
    url = reverse("accounts:register")

    def valid_data(self, **overrides):
        data = {
            "username": "juan",
            "first_name": "Juan",
            "last_name": "Dela Cruz",
            "email": "juan@example.com",
            "contact_number": "09171234567",
            "birth_date": "2000-01-15",
            "sex": "MALE",
            "password1": PASSWORD,
            "password2": PASSWORD,
        }
        data.update(overrides)
        return data

    def test_register_also_creates_patient_record(self):
        self.client.post(self.url, self.valid_data(address="Cebu City"))
        patient = User.objects.get(username="juan").patient_profile
        self.assertEqual(patient.first_name, "Juan")
        self.assertEqual(str(patient.birth_date), "2000-01-15")
        self.assertEqual(patient.contact_no, "09171234567")
        self.assertEqual(patient.address, "Cebu City")

    def test_birth_date_cannot_be_in_future(self):
        response = self.client.post(self.url, self.valid_data(birth_date="2999-01-01"))
        self.assertIn("birth_date", response.context["form"].errors)

    def test_register_creates_patient_with_hashed_password(self):
        response = self.client.post(self.url, self.valid_data(), follow=True)
        self.assertRedirects(response, reverse("accounts:login"))
        self.assertContains(response, "Your account was created")

        user = User.objects.get(username="juan")
        self.assertEqual(user.role, User.Role.PATIENT)
        self.assertNotEqual(user.password, PASSWORD)
        identify_hasher(user.password)  # raises if the password is not a known hash
        self.assertTrue(user.check_password(PASSWORD))

    def test_required_fields(self):
        response = self.client.post(self.url, {})
        form = response.context["form"]
        for field in (
            "username", "first_name", "last_name", "email", "contact_number",
            "birth_date", "sex", "password1", "password2",
        ):
            self.assertIn(field, form.errors)
        self.assertContains(response, "Please fix the errors below.")
        self.assertEqual(User.objects.count(), 0)

    def test_invalid_email_format(self):
        response = self.client.post(self.url, self.valid_data(email="not-an-email"))
        self.assertIn("email", response.context["form"].errors)

    def test_duplicate_username_rejected(self):
        make_user("juan", email="other@example.com")
        response = self.client.post(self.url, self.valid_data(username="JUAN"))
        self.assertIn("username", response.context["form"].errors)

    def test_duplicate_email_rejected_case_insensitive(self):
        make_user("someone", email="juan@example.com")
        response = self.client.post(self.url, self.valid_data(email="Juan@Example.com"))
        self.assertContains(response, "An account with this email already exists.")

    def test_password_confirmation_must_match(self):
        response = self.client.post(self.url, self.valid_data(password2="Different-Pass-456"))
        self.assertIn("password2", response.context["form"].errors)
        self.assertFalse(User.objects.filter(username="juan").exists())

    def test_invalid_contact_number(self):
        response = self.client.post(self.url, self.valid_data(contact_number="12345"))
        self.assertIn("contact_number", response.context["form"].errors)

    def test_cannot_register_as_another_role(self):
        self.client.post(self.url, self.valid_data(role=User.Role.RECEPTIONIST))
        self.assertEqual(User.objects.get(username="juan").role, User.Role.PATIENT)


class LoginLogoutTests(TestCase):
    def setUp(self):
        self.user = make_user("maria")

    def test_valid_login_redirects_to_role_dashboard(self):
        response = self.client.post(
            reverse("accounts:login"), {"username": "maria", "password": PASSWORD}, follow=True
        )
        self.assertRedirects(response, reverse("accounts:patient_dashboard"))
        self.assertTrue(response.context["user"].is_authenticated)

    def test_invalid_login_shows_error(self):
        response = self.client.post(
            reverse("accounts:login"), {"username": "maria", "password": "wrong"}
        )
        self.assertContains(response, "Invalid username or password.")
        self.assertFalse(response.context["user"].is_authenticated)

    def test_logout_ends_session(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse("accounts:logout"), follow=True)
        self.assertRedirects(response, reverse("accounts:login"))
        self.assertContains(response, "You have been logged out.")
        self.assertNotIn("_auth_user_id", self.client.session)

        response = self.client.get(reverse("accounts:profile"))
        self.assertEqual(response.status_code, 302)

    def test_protected_pages_redirect_to_login(self):
        login_url = reverse("accounts:login")
        for name in (
            "dashboard",
            "patient_dashboard",
            "receptionist_dashboard",
            "doctor_dashboard",
            "profile",
            "profile_edit",
        ):
            url = reverse(f"accounts:{name}")
            response = self.client.get(url)
            self.assertRedirects(response, f"{login_url}?next={url}", msg_prefix=name)


class DashboardAccessTests(TestCase):
    def setUp(self):
        self.users = {
            User.Role.PATIENT: make_user("patient1", User.Role.PATIENT),
            User.Role.RECEPTIONIST: make_user("recep1", User.Role.RECEPTIONIST),
            User.Role.DOCTOR: make_user("doctor1", User.Role.DOCTOR),
        }
        self.dashboards = {
            User.Role.PATIENT: reverse("accounts:patient_dashboard"),
            User.Role.RECEPTIONIST: reverse("accounts:receptionist_dashboard"),
            User.Role.DOCTOR: reverse("accounts:doctor_dashboard"),
        }

    def test_each_role_goes_to_own_dashboard(self):
        for role, user in self.users.items():
            self.client.force_login(user)
            response = self.client.get(reverse("accounts:dashboard"))
            self.assertRedirects(response, self.dashboards[role])

    def test_each_role_can_open_own_dashboard(self):
        titles = {
            User.Role.PATIENT: "Patient Dashboard",
            User.Role.RECEPTIONIST: "Receptionist Dashboard",
            User.Role.DOCTOR: "Doctor Dashboard",
        }
        for role, user in self.users.items():
            self.client.force_login(user)
            response = self.client.get(self.dashboards[role])
            self.assertContains(response, titles[role])

    def test_cannot_open_other_roles_dashboards_by_url(self):
        for role, user in self.users.items():
            self.client.force_login(user)
            for other_role, url in self.dashboards.items():
                if other_role != role:
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 403, f"{role} opened {url}")

    def test_receptionist_dashboard_shows_counts(self):
        self.client.force_login(self.users[User.Role.RECEPTIONIST])
        response = self.client.get(self.dashboards[User.Role.RECEPTIONIST])
        self.assertEqual(response.context["counts"]["patients"], 1)
        self.assertEqual(response.context["counts"]["doctors"], 1)


MEDIA_ROOT = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA_ROOT)
class ProfileTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.user = make_user("ana", first_name="Ana", last_name="Reyes")
        self.other = make_user("ben", first_name="Ben", last_name="Santos")
        self.client.force_login(self.user)

    def test_view_own_profile(self):
        response = self.client.get(reverse("accounts:profile"))
        self.assertContains(response, "Ana Reyes")
        self.assertContains(response, "ana@example.com")
        self.assertNotContains(response, "ben@example.com")

    def test_update_profile(self):
        response = self.client.post(
            reverse("accounts:profile_edit"),
            {
                "first_name": "Ana Marie",
                "last_name": "Reyes",
                "email": "ana.new@example.com",
                "contact_number": "09981234567",
            },
            follow=True,
        )
        self.assertRedirects(response, reverse("accounts:profile"))
        self.assertContains(response, "Your profile was updated.")
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "Ana Marie")
        self.assertEqual(self.user.email, "ana.new@example.com")
        self.assertEqual(self.user.contact_number, "09981234567")

    def test_upload_profile_photo(self):
        photo = SimpleUploadedFile("me.gif", TINY_GIF, content_type="image/gif")
        self.client.post(
            reverse("accounts:profile_edit"),
            {
                "first_name": "Ana", "last_name": "Reyes", "email": "ana@example.com",
                "contact_number": "09171234567", "profile_photo": photo,
            },
        )
        self.user.refresh_from_db()
        self.assertTrue(self.user.profile_photo.name.startswith("profile_photos/"))

    def test_profile_photo_over_2_mb_rejected(self):
        big = SimpleUploadedFile("big.gif", TINY_GIF + b"\0" * (2 * 1024 * 1024), content_type="image/gif")
        response = self.client.post(
            reverse("accounts:profile_edit"),
            {
                "first_name": "Ana", "last_name": "Reyes", "email": "ana@example.com",
                "contact_number": "09171234567", "profile_photo": big,
            },
        )
        self.assertContains(response, "2 MB or smaller")
        self.user.refresh_from_db()
        self.assertFalse(self.user.profile_photo)

    def test_non_image_upload_rejected(self):
        fake = SimpleUploadedFile("notes.gif", b"this is not an image", content_type="image/gif")
        response = self.client.post(
            reverse("accounts:profile_edit"),
            {
                "first_name": "Ana", "last_name": "Reyes", "email": "ana@example.com",
                "contact_number": "09171234567", "profile_photo": fake,
            },
        )
        self.assertIn("profile_photo", response.context["form"].errors)
        self.user.refresh_from_db()
        self.assertFalse(self.user.profile_photo)

    def test_patient_must_keep_contact_number(self):
        response = self.client.post(
            reverse("accounts:profile_edit"),
            {"first_name": "Ana", "last_name": "Reyes", "email": "ana@example.com", "contact_number": ""},
        )
        self.assertIn("contact_number", response.context["form"].errors)

    def test_profile_edit_updates_patient_record(self):
        patient = Patient.objects.create(
            user=self.user, first_name="Ana", last_name="Reyes",
            birth_date=datetime.date(2001, 5, 5), sex="FEMALE", contact_no="09171234567",
        )
        self.client.post(
            reverse("accounts:profile_edit"),
            {"first_name": "Anna", "last_name": "Reyes", "email": "ana@example.com", "contact_number": "09998887777"},
        )
        patient.refresh_from_db()
        self.assertEqual(patient.first_name, "Anna")
        self.assertEqual(patient.contact_no, "09998887777")

    def test_cannot_take_another_users_email(self):
        response = self.client.post(
            reverse("accounts:profile_edit"),
            {"first_name": "Ana", "last_name": "Reyes", "email": "ben@example.com"},
        )
        self.assertContains(response, "An account with this email already exists.")

    def test_cannot_change_role_through_profile(self):
        self.client.post(
            reverse("accounts:profile_edit"),
            {"first_name": "Ana", "last_name": "Reyes", "email": "ana@example.com", "role": "RECEPTIONIST"},
        )
        self.user.refresh_from_db()
        self.assertEqual(self.user.role, User.Role.PATIENT)

    def test_edit_only_changes_own_account(self):
        self.client.post(
            reverse("accounts:profile_edit"),
            {"first_name": "Hacked", "last_name": "Name", "email": "ana@example.com", "id": self.other.pk},
        )
        self.other.refresh_from_db()
        self.assertEqual(self.other.first_name, "Ben")


class SuperuserTests(TestCase):
    def test_createsuperuser_is_receptionist(self):
        admin = User.objects.create_superuser("admin", "admin@example.com", PASSWORD)
        self.assertEqual(admin.role, User.Role.RECEPTIONIST)
