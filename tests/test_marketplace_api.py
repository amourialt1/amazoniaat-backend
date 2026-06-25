"""
Backend API tests for C2C Marketplace.
Covers: auth (signup/login/me), products (CRUD/filter/search), orders (instant buy),
messages and conversations. Verifies ObjectId is not leaked in responses.
"""
import os
import uuid
import base64
import pytest
import requests

BASE_URL = os.environ.get("EXPO_PUBLIC_BACKEND_URL", "https://sellbuy-pro.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

SELLER_EMAIL = "seller@test.com"
SELLER_PASSWORD = "seller123"
SELLER_NAME = "John Seller"
SELLER_PHONE = "+1-555-0101"

BUYER_EMAIL = "buyer@test.com"
BUYER_PASSWORD = "buyer123"
BUYER_NAME = "Jane Buyer"
BUYER_PHONE = "+1-555-0102"

SAMPLE_PHOTO = "data:image/png;base64," + base64.b64encode(b"fake-png-bytes").decode()


# -------- shared state across tests --------
state = {}


def _signup_or_login(email, password, name, phone):
    r = requests.post(f"{API}/auth/signup", json={
        "email": email, "password": password, "name": name, "phone": phone
    })
    if r.status_code == 200:
        return r.json()
    # already exists -> login
    r2 = requests.post(f"{API}/auth/login", json={"email": email, "password": password})
    assert r2.status_code == 200, f"login failed: {r2.status_code} {r2.text}"
    return r2.json()


# ============ AUTH ============

class TestAuth:
    def test_01_signup_or_login_seller(self):
        data = _signup_or_login(SELLER_EMAIL, SELLER_PASSWORD, SELLER_NAME, SELLER_PHONE)
        assert "token" in data and isinstance(data["token"], str) and len(data["token"]) > 20
        assert "user" in data
        u = data["user"]
        assert u["email"] == SELLER_EMAIL
        assert u["name"]  # not empty
        assert "_id" not in u, "ObjectId _id leaked in user response"
        assert "id" in u
        state["seller_token"] = data["token"]
        state["seller_id"] = u["id"]

    def test_02_signup_or_login_buyer(self):
        data = _signup_or_login(BUYER_EMAIL, BUYER_PASSWORD, BUYER_NAME, BUYER_PHONE)
        assert "token" in data
        assert data["user"]["email"] == BUYER_EMAIL
        state["buyer_token"] = data["token"]
        state["buyer_id"] = data["user"]["id"]

    def test_03_signup_duplicate_email_returns_400(self):
        r = requests.post(f"{API}/auth/signup", json={
            "email": SELLER_EMAIL, "password": "anything123",
            "name": "Dup", "phone": "+1-000"
        })
        assert r.status_code == 400, f"expected 400, got {r.status_code} {r.text}"

    def test_04_login_wrong_password_returns_401(self):
        r = requests.post(f"{API}/auth/login", json={"email": SELLER_EMAIL, "password": "wrong"})
        assert r.status_code == 401

    def test_05_login_unknown_email_returns_401(self):
        r = requests.post(f"{API}/auth/login", json={"email": f"nouser_{uuid.uuid4().hex}@x.com", "password": "x"})
        assert r.status_code == 401

    def test_06_me_with_valid_token(self):
        r = requests.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {state['seller_token']}"})
        assert r.status_code == 200
        body = r.json()
        assert body["email"] == SELLER_EMAIL
        assert body["id"] == state["seller_id"]
        assert "_id" not in body

    def test_07_me_without_token_returns_401_or_403(self):
        r = requests.get(f"{API}/auth/me")
        assert r.status_code in (401, 403)

    def test_08_me_with_invalid_token(self):
        r = requests.get(f"{API}/auth/me", headers={"Authorization": "Bearer not.a.real.token"})
        assert r.status_code == 401


# ============ PRODUCTS ============

class TestProducts:
    def test_10_create_product_requires_auth(self):
        r = requests.post(f"{API}/products", json={
            "title": "x", "description": "x", "price": 1,
            "condition": "new", "category": "electronics", "photos": []
        })
        assert r.status_code in (401, 403)

    def test_11_create_electronics_product_as_seller(self):
        payload = {
            "title": f"TEST_iPhone_{uuid.uuid4().hex[:6]}",
            "description": "Used iPhone in good condition",
            "price": 499.99,
            "condition": "used",
            "category": "electronics",
            "subcategory": "phones",
            "photos": [SAMPLE_PHOTO, SAMPLE_PHOTO],
        }
        r = requests.post(f"{API}/products", json=payload,
                          headers={"Authorization": f"Bearer {state['seller_token']}"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert "_id" not in body
        assert body["title"] == payload["title"]
        assert body["price"] == payload["price"]
        assert body["status"] == "active"
        assert body["seller_id"] == state["seller_id"]
        assert body["seller_name"] == SELLER_NAME
        assert body["seller_phone"] == SELLER_PHONE
        assert len(body["photos"]) == 2
        state["product_id"] = body["id"]
        state["product_title"] = body["title"]

    def test_12_create_kitchen_product(self):
        r = requests.post(f"{API}/products", json={
            "title": "TEST_Blender_New",
            "description": "Amazon return blender",
            "price": 49.5,
            "condition": "amazon_return",
            "category": "kitchen_home",
            "photos": [SAMPLE_PHOTO],
        }, headers={"Authorization": f"Bearer {state['seller_token']}"})
        assert r.status_code == 200, r.text
        state["product_id_2"] = r.json()["id"]

    def test_13_get_products_returns_active_list(self):
        r = requests.get(f"{API}/products")
        assert r.status_code == 200
        items = r.json()
        assert isinstance(items, list) and len(items) > 0
        ids = [p["id"] for p in items]
        assert state["product_id"] in ids
        for p in items:
            assert "_id" not in p
            assert p["status"] == "active"

    def test_14_get_products_by_category(self):
        r = requests.get(f"{API}/products", params={"category": "electronics"})
        assert r.status_code == 200
        items = r.json()
        assert all(p["category"] == "electronics" for p in items)
        assert any(p["id"] == state["product_id"] for p in items)

    def test_15_get_products_by_condition(self):
        r = requests.get(f"{API}/products", params={"condition": "used"})
        assert r.status_code == 200
        items = r.json()
        assert all(p["condition"] == "used" for p in items)

    def test_16_search_products_by_title(self):
        # search using a fragment of the created product title
        token = state["product_title"].split("_")[1]  # e.g., 'iPhone'
        r = requests.get(f"{API}/products", params={"search": token.lower()})
        assert r.status_code == 200
        items = r.json()
        assert any(p["id"] == state["product_id"] for p in items), \
            f"search did not return created product. Got: {[p['title'] for p in items]}"

    def test_17_get_product_by_id(self):
        pid = state["product_id"]
        r = requests.get(f"{API}/products/{pid}")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["id"] == pid
        assert "_id" not in body

    def test_18_get_my_listings_as_seller(self):
        r = requests.get(f"{API}/products/seller/my-listings",
                         headers={"Authorization": f"Bearer {state['seller_token']}"})
        assert r.status_code == 200, r.text
        items = r.json()
        ids = [p["id"] for p in items]
        assert state["product_id"] in ids
        assert state["product_id_2"] in ids


# ============ ORDERS (Instant Buy) ============

class TestOrders:
    def test_20_instant_buy_marks_product_sold(self):
        pid = state["product_id"]
        r = requests.post(f"{API}/orders", json={"product_id": pid},
                          headers={"Authorization": f"Bearer {state['buyer_token']}"})
        assert r.status_code == 200, r.text
        order = r.json()
        assert "_id" not in order
        assert order["product_id"] == pid
        assert order["buyer_id"] == state["buyer_id"]
        assert order["seller_id"] == state["seller_id"]
        assert order["status"] == "completed"
        assert order["buyer_email"] == BUYER_EMAIL
        assert order["seller_phone"] == SELLER_PHONE
        state["order_id"] = order["id"]

        # Verify product is now sold (GET)
        r2 = requests.get(f"{API}/products/{pid}")
        assert r2.status_code == 200
        assert r2.json()["status"] == "sold"

    def test_21_buy_sold_product_returns_400(self):
        r = requests.post(f"{API}/orders", json={"product_id": state["product_id"]},
                          headers={"Authorization": f"Bearer {state['buyer_token']}"})
        assert r.status_code == 400

    def test_22_buyer_orders_history(self):
        r = requests.get(f"{API}/orders/buyer",
                         headers={"Authorization": f"Bearer {state['buyer_token']}"})
        assert r.status_code == 200
        orders = r.json()
        assert any(o["id"] == state["order_id"] for o in orders)
        for o in orders:
            assert "_id" not in o

    def test_23_seller_orders_with_buyer_details(self):
        r = requests.get(f"{API}/orders/seller",
                         headers={"Authorization": f"Bearer {state['seller_token']}"})
        assert r.status_code == 200
        orders = r.json()
        match = [o for o in orders if o["id"] == state["order_id"]]
        assert match, "seller order not found"
        o = match[0]
        assert o["buyer_email"] == BUYER_EMAIL
        assert o["buyer_phone"] == BUYER_PHONE


# ============ MESSAGES ============

class TestMessages:
    def test_30_send_message_buyer_to_seller(self):
        conv_id = f"conv_{state['buyer_id']}_{state['seller_id']}_{state['product_id_2']}"
        r = requests.post(f"{API}/messages", json={
            "conversation_id": conv_id,
            "receiver_id": state["seller_id"],
            "product_id": state["product_id_2"],
            "message_text": "Hi, is this still available?"
        }, headers={"Authorization": f"Bearer {state['buyer_token']}"})
        assert r.status_code == 200, r.text
        m = r.json()
        assert "_id" not in m
        assert m["sender_id"] == state["buyer_id"]
        assert m["sender_name"] == BUYER_NAME
        assert m["receiver_id"] == state["seller_id"]
        assert m["read_status"] is False
        state["conv_id"] = conv_id

    def test_31_send_reply_seller_to_buyer(self):
        r = requests.post(f"{API}/messages", json={
            "conversation_id": state["conv_id"],
            "receiver_id": state["buyer_id"],
            "product_id": state["product_id_2"],
            "message_text": "Yes it is available."
        }, headers={"Authorization": f"Bearer {state['seller_token']}"})
        assert r.status_code == 200

    def test_32_get_conversation_messages(self):
        r = requests.get(f"{API}/messages/{state['conv_id']}",
                         headers={"Authorization": f"Bearer {state['buyer_token']}"})
        assert r.status_code == 200
        msgs = r.json()
        assert len(msgs) >= 2
        # sorted by timestamp ascending
        assert msgs[0]["message_text"] == "Hi, is this still available?"
        assert msgs[1]["message_text"] == "Yes it is available."
        for m in msgs:
            assert "_id" not in m

    def test_33_get_conversations_for_buyer(self):
        r = requests.get(f"{API}/conversations",
                         headers={"Authorization": f"Bearer {state['buyer_token']}"})
        assert r.status_code == 200
        convs = r.json()
        assert isinstance(convs, list)
        match = [c for c in convs if c["conversation_id"] == state["conv_id"]]
        assert match, "conversation not present for buyer"
        c = match[0]
        assert c["product_id"] == state["product_id_2"]
        assert c["other_user_id"] == state["seller_id"]
        assert c["other_user_name"] == SELLER_NAME
        assert "last_message" in c

    def test_34_get_conversations_for_seller(self):
        r = requests.get(f"{API}/conversations",
                         headers={"Authorization": f"Bearer {state['seller_token']}"})
        assert r.status_code == 200
        convs = r.json()
        match = [c for c in convs if c["conversation_id"] == state["conv_id"]]
        assert match
        assert match[0]["other_user_id"] == state["buyer_id"]


# ============ CLEANUP ============

class TestCleanup:
    def test_90_delete_unsold_test_product(self):
        # delete product_id_2 (the kitchen test product, still active)
        pid = state.get("product_id_2")
        if not pid:
            pytest.skip("no product_id_2 to clean")
        r = requests.delete(f"{API}/products/{pid}",
                            headers={"Authorization": f"Bearer {state['seller_token']}"})
        assert r.status_code == 200
        # Verify deleted
        r2 = requests.get(f"{API}/products/{pid}")
        assert r2.status_code == 404

    def test_91_delete_other_user_product_forbidden(self):
        # create a quick product as seller, attempt delete as buyer
        cr = requests.post(f"{API}/products", json={
            "title": "TEST_DelAuth", "description": "x", "price": 1,
            "condition": "new", "category": "electronics", "photos": [SAMPLE_PHOTO]
        }, headers={"Authorization": f"Bearer {state['seller_token']}"})
        assert cr.status_code == 200
        pid = cr.json()["id"]
        r = requests.delete(f"{API}/products/{pid}",
                            headers={"Authorization": f"Bearer {state['buyer_token']}"})
        assert r.status_code == 403
        # cleanup as seller
        requests.delete(f"{API}/products/{pid}",
                        headers={"Authorization": f"Bearer {state['seller_token']}"})
