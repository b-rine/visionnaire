import io
from unittest.mock import AsyncMock, patch

from PIL import Image


def _jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), color=(0, 128, 255)).save(buf, format="JPEG")
    return buf.getvalue()


def test_upload_without_api_key_is_rejected(client):
    response = client.post(
        "/api/photos/upload",
        files={"file": ("beach.jpg", _jpeg_bytes(), "image/jpeg")},
        headers={"X-API-Key": ""},
    )
    assert response.status_code == 401


def test_upload_with_wrong_api_key_is_rejected(client):
    response = client.post(
        "/api/photos/upload",
        files={"file": ("beach.jpg", _jpeg_bytes(), "image/jpeg")},
        headers={"X-API-Key": "wrong-key"},
    )
    assert response.status_code == 401


def test_upload_with_correct_api_key_succeeds(client):
    response = client.post(
        "/api/photos/upload",
        files={"file": ("beach.jpg", _jpeg_bytes(), "image/jpeg")},
    )
    assert response.status_code == 200


def test_delete_without_api_key_is_rejected(client):
    with patch(
        "app.routers.photos.photo_exists",
        new_callable=AsyncMock,
        return_value=True,
    ):
        response = client.delete(
            "/api/photos/00000000-0000-4000-8000-000000000001",
            headers={"X-API-Key": ""},
        )
    assert response.status_code == 401


def test_edit_caption_without_api_key_is_rejected(client):
    response = client.patch(
        "/api/photos/00000000-0000-4000-8000-000000000001",
        json={"caption": "new caption"},
        headers={"X-API-Key": ""},
    )
    assert response.status_code == 401


def test_read_endpoints_work_without_api_key(client):
    assert client.get("/api/photos", headers={"X-API-Key": ""}).status_code == 200
    assert client.get("/api/storage", headers={"X-API-Key": ""}).status_code == 200
    assert (
        client.post(
            "/api/photos/search",
            json={"query": "anything"},
            headers={"X-API-Key": ""},
        ).status_code
        == 200
    )


def test_upload_rate_limit_returns_429_after_threshold(client, monkeypatch):
    monkeypatch.setattr("app.auth.CLIENT_IP_HEADER", "cf-connecting-ip")
    for _ in range(10):
        response = client.post(
            "/api/photos/upload",
            files={"file": ("beach.jpg", _jpeg_bytes(), "image/jpeg")},
        )
        assert response.status_code == 200

    client.headers["CF-Connecting-IP"] = "192.0.2.2"
    response = client.post(
        "/api/photos/upload",
        files={"file": ("beach.jpg", _jpeg_bytes(), "image/jpeg")},
    )
    assert response.status_code == 429

    # A different, undecorated endpoint's counter is unaffected.
    assert client.get("/api/storage").status_code == 200


def test_search_rate_limit_returns_429_after_threshold(client):
    for _ in range(20):
        response = client.post(
            "/api/photos/search",
            json={"query": "anything"},
            headers={"X-API-Key": ""},
        )
        assert response.status_code == 200

    response = client.post(
        "/api/photos/search",
        json={"query": "anything"},
        headers={"X-API-Key": ""},
    )
    assert response.status_code == 429


def test_search_requires_no_api_key_even_after_other_endpoints_401(client):
    client.get("/api/photos", headers={"X-API-Key": "wrong"})
    response = client.post(
        "/api/photos/search",
        json={"query": "anything"},
        headers={"X-API-Key": "wrong"},
    )
    assert response.status_code == 200


def test_search_always_uses_client_ip(client, monkeypatch):
    monkeypatch.setattr("app.auth.CLIENT_IP_HEADER", "cf-connecting-ip")
    client.headers["CF-Connecting-IP"] = "2001:db8::1"
    for i in range(20):
        response = client.post(
            "/api/photos/search",
            json={"query": "cat"},
            headers={"X-API-Key": f"guess-{i}"},
        )
        assert response.status_code == 200

    client.headers["CF-Connecting-IP"] = "2001:db8::ffff:1"
    assert client.post("/api/photos/search", json={"query": "cat"}).status_code == 429
    for other in ("192.0.2.1", "2001:db8:0:1::1"):
        client.headers["CF-Connecting-IP"] = other
        response = client.post("/api/photos/search", json={"query": "cat"})
        assert response.status_code == 200


def test_failed_auth_shared_across_writes_only(client, monkeypatch):
    monkeypatch.setattr("app.auth.CLIENT_IP_HEADER", "cf-connecting-ip")
    for i in range(9):
        headers = {"X-API-Key": f"wrong-{i}", "CF-Connecting-IP": f"invalid-{i}"}
        assert (
            client.delete(
                "/api/photos/00000000-0000-4000-8000-000000000001", headers=headers
            ).status_code
            == 401
        )
    client.headers["X-API-Key"] = ""
    assert (
        client.patch(
            "/api/photos/00000000-0000-4000-8000-000000000001", json={"caption": "cat"}
        ).status_code
        == 401
    )
    files = {"file": ("cat.jpg", _jpeg_bytes(), "image/jpeg")}
    assert client.post("/api/photos/upload", files=files).status_code == 429
    assert client.post("/api/photos/search", json={"query": "cat"}).status_code == 200
    client.headers["X-API-Key"] = "test-api-key"
    assert client.post("/api/photos/upload", files=files).status_code == 429
    client.headers["CF-Connecting-IP"] = "192.0.2.2"
    assert client.post("/api/photos/upload", files=files).status_code == 200
    headers = {"X-API-Key": "", "CF-Connecting-IP": "192.0.2.1"}
    assert (
        client.delete(
            "/api/photos/00000000-0000-4000-8000-000000000001", headers=headers
        ).status_code
        == 401
    )


def test_unconfigured_proxy_header_cannot_bypass_limit(client, monkeypatch):
    monkeypatch.setattr("app.auth.CLIENT_IP_HEADER", "")
    for i in range(11):
        headers = {"X-API-Key": "", "CF-Connecting-IP": f"192.0.2.{i}"}
        response = client.delete(
            "/api/photos/00000000-0000-4000-8000-000000000001", headers=headers
        )
        assert response.status_code == (401 if i < 10 else 429)


def test_edit_and_delete_have_independent_limits_across_photos(client):
    with patch("app.routers.photos.get_photo_record", return_value={"caption": "cat"}):
        for i in range(31):
            url = f"/api/photos/00000000-0000-4000-8000-{i:012d}"
            expected = 200 if i < 30 else 429
            assert client.patch(url, json={"caption": "dog"}).status_code == expected
            assert client.delete(url).status_code == expected
