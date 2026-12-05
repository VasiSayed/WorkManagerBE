from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

User = get_user_model()
URL = "/api/auth/users/"


class AdminCreateUserTests(APITestCase):
    def setUp(self):
        self.superadmin = User.objects.create_user(email="boss@example.com", password="pass-12345", is_staff=True, is_superuser=True)
        self.staff = User.objects.create_user(email="staff@example.com", password="pass-12345", is_staff=True)
        self.normal = User.objects.create_user(email="user@example.com", password="pass-12345")

    def body(self, **extra):
        return {"email": "New.Person@Example.com", "full_name": "New Person", "password": "Strong-pass-981", "modules": ["findit", "expense"], **extra}

    def test_admin_creates_person_with_modules_who_can_log_in(self):
        self.client.force_authenticate(self.superadmin)
        res = self.client.post(URL, self.body(), format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["email"], "new.person@example.com")
        self.assertEqual(sorted(res.data["modules"]), ["expense", "findit"])
        self.assertFalse(res.data["is_admin"])
        self.client.force_authenticate(None)
        login = self.client.post("/api/auth/login/", {"email": "new.person@example.com", "password": "Strong-pass-981"}, format="json")
        self.assertEqual(login.status_code, 200)

    def test_existing_email_is_rejected(self):
        self.client.force_authenticate(self.superadmin)
        res = self.client.post(URL, self.body(email="USER@example.com"), format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("email", res.data)

    def test_non_admin_cannot_create(self):
        self.client.force_authenticate(self.normal)
        self.assertEqual(self.client.post(URL, self.body(), format="json").status_code, 403)

    def test_weak_password_and_unknown_module_rejected(self):
        self.client.force_authenticate(self.superadmin)
        self.assertEqual(self.client.post(URL, self.body(password="12345678"), format="json").status_code, 400)
        self.assertEqual(self.client.post(URL, self.body(modules=["nope"]), format="json").status_code, 400)

    def test_only_superadmin_can_make_admin(self):
        self.client.force_authenticate(self.staff)
        self.assertEqual(self.client.post(URL, self.body(is_admin=True), format="json").status_code, 400)
        self.client.force_authenticate(self.superadmin)
        res = self.client.post(URL, self.body(is_admin=True), format="json")
        self.assertEqual(res.status_code, 201)
        self.assertTrue(res.data["is_admin"])
