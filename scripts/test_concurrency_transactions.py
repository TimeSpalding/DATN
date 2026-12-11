import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import threading
import time
import urllib.error
import urllib.request
import uuid


def http_json(method: str, url: str, payload=None, token: str | None = None, timeout: int = 20):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            return resp.status, body
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="ignore")
        try:
            body = json.loads(raw)
        except Exception:
            body = {"raw": raw}
        return e.code, body


def create_temp_product(base_url: str, admin_token: str, base_price: int, stock: int):
    suffix = uuid.uuid4().hex[:8].upper()
    payload = {
        "name": f"Concurrency Test Garment {suffix}",
        "categoryCode": "upper",
        "subCategory": "test-suite",
        "gender": "unisex",
        "basePrice": base_price,
        "originalPrice": base_price + 100000,
        "material": "Cotton",
        "origin": "Vietnam",
        "description": "Temporary automated concurrency test product",
        "image": "/samples/cloth-1.jpg",
        "variants": [
            {
                "size": "M",
                "color": "Black",
                "colorHex": "#161514",
                "stockQuantity": stock,
            }
        ],
    }
    status, body = http_json("POST", f"{base_url}/admin/products", payload, token=admin_token)
    assert status in (200, 201) and body.get("success"), f"Failed creating test product: {status} {body}"
    product = body["data"]
    return product["id"], product["variants"][0]["id"]


def deactivate_product(base_url: str, admin_token: str, product_id: int):
    http_json("DELETE", f"{base_url}/admin/products/{product_id}", token=admin_token)


def get_variant_stock(base_url: str, admin_token: str, product_id: int, variant_id: int) -> int:
    status, body = http_json("GET", f"{base_url}/admin/products/{product_id}", token=admin_token)
    assert status == 200, f"Failed fetching admin product {product_id}: {status} {body}"
    for v in body["data"]["variants"]:
        if v["id"] == variant_id:
            return v["stockQuantity"]
    raise AssertionError(f"Variant {variant_id} not found on product {product_id}")


def register_and_login_user(base_url: str):
    uid = uuid.uuid4().hex[:8]
    username = f"conc_user_{uid}"
    email = f"{username}@example.com"
    password = f"TestPass#{uid}1"
    status, body = http_json(
        "POST",
        f"{base_url}/auth/register",
        {"username": username, "email": email, "password": password},
    )
    assert status in (200, 201), f"Register failed: {status} {body}"
    status, login_body = http_json(
        "POST",
        f"{base_url}/auth/login",
        {"usernameOrEmail": username, "password": password},
    )
    assert status == 200, f"Login failed: {status} {login_body}"
    return username, login_body["data"]["accessToken"]


def run_parallel(fn, count: int):
    barrier = threading.Barrier(count)

    def wrapped(idx: int):
        barrier.wait()
        return fn(idx)

    with ThreadPoolExecutor(max_workers=count) as pool:
        futures = [pool.submit(wrapped, i) for i in range(count)]
        return [f.result() for f in futures]


def test_concurrent_checkouts_prevent_oversell(base_url: str, admin_token: str, user_token: str):
    print("\n[Test 1] 10 concurrent checkouts racing on stock=3...")
    product_id, variant_id = create_temp_product(base_url, admin_token, base_price=250000, stock=3)
    try:
        def do_checkout(idx: int):
            payload = {
                "recipientName": f"Race Buyer {idx}",
                "phoneNumber": "0901234567",
                "shippingAddress": "123 Concurrency Street, HCMC",
                "shippingMethod": "standard",
                "paymentMethod": "COD",
                "items": [{"variantId": variant_id, "quantity": 1}],
            }
            return http_json("POST", f"{base_url}/orders/checkout", payload, token=user_token)

        results = run_parallel(do_checkout, 10)
        succeeded = [r for r in results if r[0] == 201]
        failed = [r for r in results if r[0] != 201]
        print(f"  Succeeded: {len(succeeded)}, Failed: {len(failed)}, Codes: {[r[0] for r in results]}")
        assert len(succeeded) == 3, f"Expected 3 succeeded checkouts, got {len(succeeded)}: {results}"
        for code, body in failed:
            assert code in (400, 409), f"Unexpected failure code {code}: {body}"

        final_stock = get_variant_stock(base_url, admin_token, product_id, variant_id)
        print(f"  Final variant stock: {final_stock}")
        assert final_stock == 0, f"Expected final stock 0, got {final_stock}"
    finally:
        deactivate_product(base_url, admin_token, product_id)


def test_concurrent_cancellations_restore_stock_once(base_url: str, admin_token: str, user_token: str):
    print("\n[Test 2] 6 concurrent order cancellations on the same PENDING order...")
    product_id, variant_id = create_temp_product(base_url, admin_token, base_price=250000, stock=5)
    try:
        status, body = http_json(
            "POST",
            f"{base_url}/orders/checkout",
            {
                "recipientName": "Cancel Race User",
                "phoneNumber": "0901234568",
                "shippingAddress": "456 Cancel Ave, Hanoi",
                "shippingMethod": "standard",
                "paymentMethod": "COD",
                "items": [{"variantId": variant_id, "quantity": 2}],
            },
            token=user_token,
        )
        assert status == 201, f"Checkout failed: {status} {body}"
        order_number = body["data"]["orderNumber"]
        stock_after_order = get_variant_stock(base_url, admin_token, product_id, variant_id)
        assert stock_after_order == 3, f"Expected stock 3 after order, got {stock_after_order}"

        def do_cancel(_idx: int):
            return http_json("POST", f"{base_url}/orders/{order_number}/cancel", token=user_token)

        results = run_parallel(do_cancel, 6)
        succeeded = [r for r in results if r[0] == 200]
        conflicts = [r for r in results if r[0] == 409]
        print(f"  Cancel results: 200={len(succeeded)}, 409={len(conflicts)}, codes={[r[0] for r in results]}")
        assert len(succeeded) == 1, f"Expected exactly 1 cancel to succeed, got {results}"
        assert len(conflicts) == 5, f"Expected 5 cancel conflicts, got {results}"

        stock_after_cancel = get_variant_stock(base_url, admin_token, product_id, variant_id)
        print(f"  Stock after concurrent cancel: {stock_after_cancel} (expected 5)")
        assert stock_after_cancel == 5, f"Stock restored wrong count: {stock_after_cancel}"
    finally:
        deactivate_product(base_url, admin_token, product_id)


def test_concurrent_cart_additions_no_500(base_url: str, admin_token: str):
    print("\n[Test 3] 8 concurrent cart additions on a brand-new user...")
    _username, fresh_token = register_and_login_user(base_url)
    product_id, variant_id = create_temp_product(base_url, admin_token, base_price=200000, stock=20)
    try:
        def do_add(_idx: int):
            return http_json(
                "POST",
                f"{base_url}/cart/items",
                {"variantId": variant_id, "quantity": 1},
                token=fresh_token,
            )

        results = run_parallel(do_add, 8)
        codes = [r[0] for r in results]
        print(f"  Cart add status codes: {codes}")
        assert all(c == 200 for c in codes), f"Expected all 200 OK (no 500s), got: {results}"

        status, cart_body = http_json("GET", f"{base_url}/cart", token=fresh_token)
        assert status == 200, f"GET /cart failed: {status} {cart_body}"
        items = cart_body["data"]["items"]
        total_qty = sum(i["quantity"] for i in items if i["variantId"] == variant_id)
        print(f"  Final cart quantity for variant {variant_id}: {total_qty}")
        assert total_qty == 8, f"Expected accumulated cart quantity 8, got {total_qty}"
    finally:
        deactivate_product(base_url, admin_token, product_id)


def test_concurrent_inventory_updates_and_checkouts(base_url: str, admin_token: str, user_token: str):
    print("\n[Test 4] Concurrent admin delta restocks (+2 x 4) and checkouts (-1 x 4)...")
    product_id, variant_id = create_temp_product(base_url, admin_token, base_price=300000, stock=10)
    try:
        def task(idx: int):
            if idx % 2 == 0:
                return (
                    "restock",
                    http_json(
                        "PUT",
                        f"{base_url}/admin/inventory/{variant_id}",
                        {"deltaQuantity": 2},
                        token=admin_token,
                    ),
                )
            return (
                "checkout",
                http_json(
                    "POST",
                    f"{base_url}/orders/checkout",
                    {
                        "recipientName": f"Mixed Buyer {idx}",
                        "phoneNumber": "0909876543",
                        "shippingAddress": "789 Mixed Lock Rd",
                        "shippingMethod": "standard",
                        "paymentMethod": "COD",
                        "items": [{"variantId": variant_id, "quantity": 1}],
                    },
                    token=user_token,
                ),
            )

        results = run_parallel(task, 8)
        restocks_ok = sum(1 for kind, (code, _) in results if kind == "restock" and code == 200)
        checkouts_ok = sum(1 for kind, (code, _) in results if kind == "checkout" and code == 201)
        assert restocks_ok == 4, f"Expected 4 restocks to succeed: {results}"
        assert checkouts_ok == 4, f"Expected 4 checkouts to succeed: {results}"

        expected_stock = 10 + (4 * 2) - 4
        final_stock = get_variant_stock(base_url, admin_token, product_id, variant_id)
        print(f"  Restocks={restocks_ok}, Checkouts={checkouts_ok}, Final stock={final_stock} (expected {expected_stock})")
        assert final_stock == expected_stock, f"Lost update detected! Expected {expected_stock}, got {final_stock}"
    finally:
        deactivate_product(base_url, admin_token, product_id)


def test_pricing_coupons_and_shipping(base_url: str, admin_token: str, user_token: str):
    print("\n[Test 5] Server-side pricing, coupons, shipping thresholds, and invalid coupon 400...")
    product_id, variant_id = create_temp_product(base_url, admin_token, base_price=200000, stock=50)
    try:
        cases = [
            # (qty, shippingMethod, couponCode, expected_sub, expected_disc, expected_ship, expected_total)
            (1, "standard", None, 200000, 0, 30000, 230000),
            (1, "express", None, 200000, 0, 50000, 250000),
            (1, "standard", "FREESHIP", 200000, 0, 0, 200000),
            (1, "express", "FREESHIP", 200000, 0, 20000, 220000),
            (1, "standard", "ATELIER10", 200000, 20000, 30000, 210000),
            (2, "standard", "DISCOUNT10", 400000, 40000, 30000, 390000),
            (3, "standard", None, 600000, 0, 0, 600000),
            (3, "express", "ATELIER10", 600000, 60000, 20000, 560000),
        ]
        for qty, ship, coupon, exp_sub, exp_disc, exp_ship, exp_total in cases:
            payload = {
                "recipientName": "Pricing Check",
                "phoneNumber": "0911223344",
                "shippingAddress": "101 Pricing Blvd",
                "shippingMethod": ship,
                "paymentMethod": "COD",
                "couponCode": coupon,
                "items": [{"variantId": variant_id, "quantity": qty}],
            }
            status, body = http_json("POST", f"{base_url}/orders/checkout", payload, token=user_token)
            assert status == 201, f"Checkout failed for {coupon}/{ship}: {status} {body}"
            d = body["data"]
            assert float(d["subtotal"]) == exp_sub, f"Subtotal mismatch for {coupon}/{ship}: {d}"
            assert float(d["discountAmount"]) == exp_disc, f"Discount mismatch for {coupon}/{ship}: {d}"
            assert float(d["shippingFee"]) == exp_ship, f"Shipping mismatch for {coupon}/{ship}: {d}"
            assert float(d["totalAmount"]) == exp_total, f"Total mismatch for {coupon}/{ship}: {d}"
            print(f"  OK qty={qty} ship={ship} coupon={coupon}: sub={exp_sub} disc={exp_disc} ship={exp_ship} total={exp_total}")

        # Invalid coupon -> 400
        status, body = http_json(
            "POST",
            f"{base_url}/orders/checkout",
            {
                "recipientName": "Invalid Coupon",
                "phoneNumber": "0911223344",
                "shippingAddress": "101 Pricing Blvd",
                "shippingMethod": "standard",
                "paymentMethod": "COD",
                "couponCode": "FAKE999",
                "items": [{"variantId": variant_id, "quantity": 1}],
            },
            token=user_token,
        )
        assert status == 400, f"Expected 400 for invalid coupon, got {status}: {body}"
        print(f"  OK invalid coupon rejected with HTTP {status}")
    finally:
        deactivate_product(base_url, admin_token, product_id)


def test_duplicate_variant_integer_overflow_rejected(base_url: str, admin_token: str, user_token: str):
    print("\n[Test 6] Duplicate-variant integer overflow rejected with HTTP 400...")
    product_id, variant_id = create_temp_product(base_url, admin_token, base_price=200000, stock=5)
    try:
        status, body = http_json(
            "POST",
            f"{base_url}/orders/checkout",
            {
                "recipientName": "Overflow Check",
                "phoneNumber": "0911223344",
                "shippingAddress": "101 Overflow Ave",
                "shippingMethod": "standard",
                "paymentMethod": "COD",
                "items": [
                    {"variantId": variant_id, "quantity": 2147483647},
                    {"variantId": variant_id, "quantity": 1},
                ],
            },
            token=user_token,
        )
        assert status == 400, f"Expected HTTP 400 for duplicate-variant integer overflow, got {status}: {body}"
        final_stock = get_variant_stock(base_url, admin_token, product_id, variant_id)
        assert final_stock == 5, f"Stock changed unexpectedly after rejected overflow: {final_stock}"
        print(f"  OK duplicate-variant integer overflow rejected with HTTP {status}, stock unchanged ({final_stock})")
    finally:
        deactivate_product(base_url, admin_token, product_id)


def test_concurrent_empty_items_cart_checkouts(base_url: str, admin_token: str):
    print("\n[Test 7] 6 concurrent empty-items cart checkouts produce at most 1 order...")
    _username, fresh_token = register_and_login_user(base_url)
    product_id, variant_id = create_temp_product(base_url, admin_token, base_price=220000, stock=5)
    try:
        status, add_body = http_json(
            "POST",
            f"{base_url}/cart/items",
            {"variantId": variant_id, "quantity": 1},
            token=fresh_token,
        )
        assert status == 200, f"Add to cart failed: {status} {add_body}"

        def do_cart_checkout(idx: int):
            return http_json(
                "POST",
                f"{base_url}/orders/checkout",
                {
                    "recipientName": f"Cart Racer {idx}",
                    "phoneNumber": "0911223355",
                    "shippingAddress": "202 Cart Race St",
                    "shippingMethod": "standard",
                    "paymentMethod": "COD",
                    "items": [],
                },
                token=fresh_token,
            )

        results = run_parallel(do_cart_checkout, 6)
        succeeded = [r for r in results if r[0] == 201]
        failed = [r for r in results if r[0] != 201]
        codes = [r[0] for r in results]
        print(f"  Concurrent empty-items cart checkout codes: {codes}")
        assert len(succeeded) == 1, f"Expected exactly 1 order from concurrent empty-items cart checkouts, got {results}"
        for code, body in failed:
            assert code in (400, 409), f"Expected 400/409 for losing cart checkout, got {code}: {body}"

        final_stock = get_variant_stock(base_url, admin_token, product_id, variant_id)
        print(f"  Final stock: {final_stock} (expected 4)")
        assert final_stock == 4, f"Expected stock 4, got {final_stock}"
    finally:
        deactivate_product(base_url, admin_token, product_id)


def main():
    parser = argparse.ArgumentParser(description="Live concurrency & pricing transaction tests")
    parser.add_argument("--base-url", default="http://localhost:3000/api/visual-search/v1")
    parser.add_argument("--username", default=os.environ.get("APP_ADMIN_USERNAME", "admin"))
    parser.add_argument("--password", default=os.environ.get("APP_ADMIN_PASSWORD", ""))
    args = parser.parse_args()
    if not args.password:
        raise SystemExit("Admin password required via --password or APP_ADMIN_PASSWORD")

    base_url = args.base_url.rstrip("/")
    status, login_body = http_json(
        "POST",
        f"{base_url}/auth/login",
        {"usernameOrEmail": args.username, "password": args.password},
    )
    assert status == 200, f"Admin login failed: {status} {login_body}"
    admin_token = login_body["data"]["accessToken"]
    _, user_token = register_and_login_user(base_url)

    test_concurrent_checkouts_prevent_oversell(base_url, admin_token, user_token)
    test_concurrent_cancellations_restore_stock_once(base_url, admin_token, user_token)
    test_concurrent_cart_additions_no_500(base_url, admin_token)
    test_concurrent_inventory_updates_and_checkouts(base_url, admin_token, user_token)
    test_pricing_coupons_and_shipping(base_url, admin_token, user_token)
    test_duplicate_variant_integer_overflow_rejected(base_url, admin_token, user_token)
    test_concurrent_empty_items_cart_checkouts(base_url, admin_token)
    print("\n=== ALL LIVE CONCURRENCY & PRICING TESTS PASSED! ===")


if __name__ == "__main__":
    main()
