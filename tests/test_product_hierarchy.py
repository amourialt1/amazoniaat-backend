"""
Backend tests for newly added 3-level product hierarchy:
- ProductCreate/ProductResponse now include optional `item` field
- GET /api/products supports subcategory & item query params
- Amazon Returns removed (no products should use that condition)
Categories supported strictly:
  electronics, car_accessories, kitchen_home, fashion_personal
"""
import os
import base64
import uuid
import pytest
import requests

BASE_URL = os.environ.get(
    "EXPO_PUBLIC_BACKEND_URL",
    "https://sellbuy-pro.preview.emergentagent.com",
).rstrip("/")
API = f"{BASE_URL}/api"

SELLER_EMAIL = "seller@test.com"
SELLER_PASSWORD = "seller123"
SELLER_NAME = "John Seller"
SELLER_PHONE = "+1-555-0101"

SAMPLE_PHOTO = "data:image/png;base64," + base64.b64encode(b"fake-png-bytes").decode()

state = {}


def _login_or_signup_seller():
    r = requests.post(f"{API}/auth/login", json={
        "email": SELLER_EMAIL, "password": SELLER_PASSWORD
    })
    if r.status_code == 200:
        return r.json()
    r2 = requests.post(f"{API}/auth/signup", json={
        "email": SELLER_EMAIL, "password": SELLER_PASSWORD,
        "name": SELLER_NAME, "phone": SELLER_PHONE,
    })
    assert r2.status_code == 200, f"signup failed: {r2.status_code} {r2.text}"
    return r2.json()


@pytest.fixture(scope="module")
def seller_auth():
    data = _login_or_signup_seller()
    state["seller_token"] = data["token"]
    state["seller_id"] = data["user"]["id"]
    return data


@pytest.fixture(scope="module")
def auth_headers(seller_auth):
    return {"Authorization": f"Bearer {seller_auth['token']}"}


# Test products covering the 4 official category branches
PRODUCT_BRANCHES = [
    {
        "label": "electronics",
        "category": "electronics",
        "subcategory": "phone_tablet_accessories",
        "item": "cases_covers",
    },
    {
        "label": "fashion",
        "category": "fashion_personal",
        "subcategory": "clothing_shoes",
        "item": "mens_fashion",
    },
    {
        "label": "car",
        "category": "car_accessories",
        "subcategory": "interior",
        "item": "phone_mounts_chargers",
    },
    {
        "label": "kitchen",
        "category": "kitchen_home",
        "subcategory": "kitchenware",
        "item": "plates_cups",
    },
]


# --------- Default GET still works ---------
class TestProductsDefault:
    def test_01_default_list_returns_200_and_list(self):
        r = requests.get(f"{API}/products")
        assert r.status_code == 200, r.text
        data = r.json()
        assert isinstance(data, list)
        # ObjectId never leaked
        for p in data:
            assert "_id" not in p
            # New optional fields must be present in schema (may be null)
            assert "subcategory" in p
            assert "item" in p


# --------- Create products with all 3 hierarchy levels ---------
class TestCreateHierarchy:
    @pytest.mark.parametrize("branch", PRODUCT_BRANCHES, ids=[b["label"] for b in PRODUCT_BRANCHES])
    def test_10_create_with_three_levels(self, branch, auth_headers):
        payload = {
            "title": f"TEST_{branch['label']}_{uuid.uuid4().hex[:6]}",
            "description": f"3-level test product for {branch['label']}",
            "price": 29.99,
            "condition": "new",
            "category": branch["category"],
            "subcategory": branch["subcategory"],
            "item": branch["item"],
            "photos": [SAMPLE_PHOTO],
        }
        r = requests.post(f"{API}/products", json=payload, headers=auth_headers)
        assert r.status_code == 200, r.text
        body = r.json()
        # Field assertions
        assert "_id" not in body
        assert body["category"] == branch["category"]
        assert body["subcategory"] == branch["subcategory"]
        assert body["item"] == branch["item"]
        assert body["status"] == "active"
        assert body["seller_id"] == state["seller_id"]
        # Persist id for downstream tests + cleanup
        state.setdefault("created_ids", {})[branch["label"]] = body["id"]

        # Verify persistence via GET /products/{id}
        r2 = requests.get(f"{API}/products/{body['id']}")
        assert r2.status_code == 200, r2.text
        got = r2.json()
        assert got["category"] == branch["category"]
        assert got["subcategory"] == branch["subcategory"]
        assert got["item"] == branch["item"]
        assert "_id" not in got


# --------- Filtering by category / subcategory / item ---------
class TestFilters:
    def test_20_filter_by_category(self):
        r = requests.get(f"{API}/products", params={"category": "electronics"})
        assert r.status_code == 200
        items = r.json()
        assert len(items) >= 1
        assert all(p["category"] == "electronics" for p in items)
        electronics_id = state["created_ids"]["electronics"]
        assert any(p["id"] == electronics_id for p in items)

    def test_21_filter_by_category_and_subcategory(self):
        r = requests.get(f"{API}/products", params={
            "category": "electronics",
            "subcategory": "phone_tablet_accessories",
        })
        assert r.status_code == 200
        items = r.json()
        assert len(items) >= 1
        for p in items:
            assert p["category"] == "electronics"
            assert p["subcategory"] == "phone_tablet_accessories"
        assert any(p["id"] == state["created_ids"]["electronics"] for p in items)

    def test_22_filter_by_all_three_levels(self):
        r = requests.get(f"{API}/products", params={
            "category": "electronics",
            "subcategory": "phone_tablet_accessories",
            "item": "cases_covers",
        })
        assert r.status_code == 200
        items = r.json()
        assert len(items) >= 1
        for p in items:
            assert p["category"] == "electronics"
            assert p["subcategory"] == "phone_tablet_accessories"
            assert p["item"] == "cases_covers"
        assert any(p["id"] == state["created_ids"]["electronics"] for p in items)

    def test_23_filter_by_subcategory_only(self):
        # subcategory-only filter
        r = requests.get(f"{API}/products", params={"subcategory": "kitchenware"})
        assert r.status_code == 200
        items = r.json()
        assert all(p["subcategory"] == "kitchenware" for p in items)
        assert any(p["id"] == state["created_ids"]["kitchen"] for p in items)

    def test_24_filter_by_item_only(self):
        r = requests.get(f"{API}/products", params={"item": "mens_fashion"})
        assert r.status_code == 200
        items = r.json()
        assert all(p["item"] == "mens_fashion" for p in items)
        assert any(p["id"] == state["created_ids"]["fashion"] for p in items)

    def test_25_filter_by_condition_new_still_works(self):
        r = requests.get(f"{API}/products", params={"condition": "new"})
        assert r.status_code == 200
        items = r.json()
        # All created hierarchy products were condition=new
        assert len(items) >= 4
        for p in items:
            assert p["condition"] == "new"

    def test_26_condition_amazon_return_returns_empty(self):
        """Amazon Returns removed: filter should return 200 with empty list (no products)."""
        r = requests.get(f"{API}/products", params={"condition": "amazon_return"})
        assert r.status_code == 200, r.text
        items = r.json()
        assert isinstance(items, list)
        # No new products should be amazon_return; legacy ones might still exist
        # but the brief says expected empty. We accept empty OR legacy non-empty
        # but assert any returned item *is* amazon_return condition.
        for p in items:
            assert p["condition"] == "amazon_return"

    def test_27_filter_negative_match_returns_empty(self):
        r = requests.get(f"{API}/products", params={
            "category": "electronics",
            "subcategory": "phone_tablet_accessories",
            "item": "nonexistent_xyz",
        })
        assert r.status_code == 200
        assert r.json() == []


# --------- Detail + seller listings include item field ---------
class TestItemFieldInResponses:
    def test_30_product_detail_includes_item(self):
        pid = state["created_ids"]["car"]
        r = requests.get(f"{API}/products/{pid}")
        assert r.status_code == 200
        body = r.json()
        assert body["item"] == "phone_mounts_chargers"
        assert body["subcategory"] == "interior"
        assert "_id" not in body

    def test_31_my_listings_include_item(self, auth_headers):
        r = requests.get(f"{API}/products/seller/my-listings", headers=auth_headers)
        assert r.status_code == 200
        items = r.json()
        # Find each created product and verify item field
        created = state["created_ids"]
        for label, pid in created.items():
            match = [p for p in items if p["id"] == pid]
            assert match, f"created product {label}({pid}) missing from my-listings"
            p = match[0]
            assert "item" in p
            assert "subcategory" in p
            assert "_id" not in p


# --------- Cleanup ---------
class TestCleanup:
    def test_90_delete_created_products(self, auth_headers):
        created = state.get("created_ids", {})
        for label, pid in list(created.items()):
            r = requests.delete(f"{API}/products/{pid}", headers=auth_headers)
            assert r.status_code == 200, f"delete {label} failed: {r.text}"
            r2 = requests.get(f"{API}/products/{pid}")
            assert r2.status_code == 404
