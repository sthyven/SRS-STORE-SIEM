import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

os.environ["JWT_SECRET"] = "store-test-signing-secret-that-is-long-enough-123456"
os.environ["INITIAL_ADMIN_USERNAME"] = "store_admin_test"
os.environ["INITIAL_ADMIN_PASSWORD"] = "StoreAdminPass123!"
os.environ["INITIAL_ADMIN_EMAIL"] = "store-admin@example.test"
_TEST_DATA = tempfile.TemporaryDirectory(prefix="srs-store-tests-")
os.environ["STORE_DATA_DIR"] = _TEST_DATA.name

from fastapi.testclient import TestClient

from store import main as shop


class StoreApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="srs-store-test-")
        root = Path(self.temp.name)
        shop.STORE_DATA_DIR = root
        shop.STORE_DB_PATH = root / "store.db"
        shop.PRODUCT_MEDIA_DIR = root / "media" / "products"
        shop.PROOF_MEDIA_DIR = root / "private" / "payment-proofs"
        shop.PRODUCT_MEDIA_DIR.mkdir(parents=True)
        shop.PROOF_MEDIA_DIR.mkdir(parents=True)
        self.client = TestClient(shop.app)
        self.client.__enter__()
        response = self.client.post(
            "/api/auth/login",
            json={"username": "store_admin_test", "password": "StoreAdminPass123!"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.admin_headers = {"Authorization": f"Bearer {response.json()['access_token']}"}

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp.cleanup()

    def create_customer(self, suffix="1"):
        username = f"customer{suffix}"
        response = self.client.post(
            "/api/auth/register",
            json={
                "full_name": f"Customer Test {suffix}",
                "username": username,
                "email": f"{username}@example.test",
                "password": "CustomerPass123!",
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        login = self.client.post(
            "/api/auth/login",
            json={"username": username, "password": "CustomerPass123!"},
        )
        self.assertEqual(login.status_code, 200, login.text)
        return login.json(), username

    def test_registration_login_logout_and_role_guard(self):
        session, username = self.create_customer()
        headers = {"Authorization": f"Bearer {session['access_token']}"}
        self.assertEqual(session["user"]["role"], "customer")
        denied = self.client.get("/api/admin/users", headers=headers)
        self.assertEqual(denied.status_code, 403)

        failed_login = self.client.post(
            "/api/auth/login",
            json={"username": username, "password": "incorrect-password"},
        )
        self.assertEqual(failed_login.status_code, 401)

        logout = self.client.post("/api/auth/logout", headers=headers)
        self.assertEqual(logout.status_code, 200)
        revoked = self.client.get("/api/auth/me", headers=headers)
        self.assertEqual(revoked.status_code, 401)

    def test_checkout_private_proof_approval_review_and_exports(self):
        customer, _ = self.create_customer()
        customer_headers = {"Authorization": f"Bearer {customer['access_token']}"}

        products = self.client.get("/api/products").json()["items"]
        product = products[0]
        self.assertGreater(product["stock"], 0)
        added = self.client.put(
            f"/api/cart/items/{product['id']}",
            headers=customer_headers,
            json={"quantity": 2},
        )
        self.assertEqual(added.status_code, 200, added.text)
        order_response = self.client.post(
            "/api/checkout",
            headers=customer_headers,
            json={
                "recipient_name": "Customer Test",
                "phone": "081234567890",
                "address": "Jalan Contoh Nomor 12, Kota Bandung",
                "notes": "",
            },
        )
        self.assertEqual(order_response.status_code, 201, order_response.text)
        order = order_response.json()
        self.assertEqual(order["status"], "awaiting_proof")
        self.assertEqual(order["items"][0]["quantity"], 2)

        before_approval = self.client.post(
            f"/api/products/{product['id']}/reviews",
            headers=customer_headers,
            json={"rating": 5, "comment": "Produk bagus dan sesuai."},
        )
        self.assertEqual(before_approval.status_code, 403)

        proof = self.client.post(
            f"/api/orders/{order['id']}/proof",
            headers=customer_headers,
            files={"file": ("transfer.pdf", b"%PDF-1.4\nSRS test receipt\n", "application/pdf")},
        )
        self.assertEqual(proof.status_code, 201, proof.text)
        current_order = self.client.get(
            f"/api/orders/{order['id']}", headers=customer_headers
        ).json()
        self.assertEqual(current_order["status"], "under_review")
        private_proof = self.client.get(
            f"/api/orders/{order['id']}/proof", headers=customer_headers
        )
        self.assertEqual(private_proof.status_code, 200)
        self.assertTrue(private_proof.content.startswith(b"%PDF-"))

        other_customer, _ = self.create_customer("2")
        other_proof = self.client.get(
            f"/api/orders/{order['id']}/proof",
            headers={"Authorization": f"Bearer {other_customer['access_token']}"},
        )
        self.assertEqual(other_proof.status_code, 404)

        admin_orders = self.client.get("/api/admin/orders", headers=self.admin_headers)
        self.assertEqual(admin_orders.status_code, 200, admin_orders.text)
        self.assertTrue(admin_orders.json()["items"][0]["has_proof"])
        approval = self.client.post(
            f"/api/admin/orders/{order['id']}/review",
            headers=self.admin_headers,
            json={"decision": "approve", "note": ""},
        )
        self.assertEqual(approval.status_code, 200, approval.text)

        reviewed = self.client.post(
            f"/api/products/{product['id']}/reviews",
            headers=customer_headers,
            json={"rating": 5, "comment": "Produk bagus dan sesuai."},
        )
        self.assertEqual(reviewed.status_code, 201, reviewed.text)
        details = self.client.get(f"/api/products/{product['id']}")
        self.assertEqual(details.json()["review_count"], 1)

        today = datetime.now(timezone.utc).date().isoformat()
        workbook = self.client.get(
            f"/api/admin/reports?from={today}&to={today}&format=xlsx",
            headers=self.admin_headers,
        )
        self.assertEqual(workbook.status_code, 200, workbook.text)
        self.assertTrue(workbook.content.startswith(b"PK"))
        pdf = self.client.get(
            f"/api/admin/reports?from={today}&to={today}&format=pdf",
            headers=self.admin_headers,
        )
        self.assertEqual(pdf.status_code, 200, pdf.text)
        self.assertTrue(pdf.content.startswith(b"%PDF-"))

    def test_admin_product_upload_and_customer_account_deactivation(self):
        customer, username = self.create_customer("3")
        png = (
            b"\x89PNG\r\n\x1a\n"
            b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde"
        )
        created = self.client.post(
            "/api/admin/products",
            headers=self.admin_headers,
            data={
                "name": "Lampu Meja Uji",
                "description": "Lampu kecil untuk pengujian katalog.",
                "price": "259000",
                "stock": "4",
                "category": "Lighting",
            },
            files={"image": ("lamp.png", png, "image/png")},
        )
        self.assertEqual(created.status_code, 201, created.text)
        product_id = created.json()["id"]
        product = self.client.get(f"/api/products/{product_id}").json()
        self.assertTrue(product["image_url"].startswith("/media/products/"))

        archived = self.client.delete(
            f"/api/admin/products/{product_id}", headers=self.admin_headers
        )
        self.assertEqual(archived.status_code, 200, archived.text)
        self.assertEqual(self.client.get(f"/api/products/{product_id}").status_code, 404)

        customer_id = customer["user"]["id"]
        deactivated = self.client.patch(
            f"/api/admin/users/{customer_id}",
            headers=self.admin_headers,
            json={"active": False},
        )
        self.assertEqual(deactivated.status_code, 200, deactivated.text)
        login = self.client.post(
            "/api/auth/login",
            json={"username": username, "password": "CustomerPass123!"},
        )
        self.assertEqual(login.status_code, 401)


if __name__ == "__main__":
    unittest.main()
