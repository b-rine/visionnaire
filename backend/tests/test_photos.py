import asyncio
import io
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from app.routers.photos import _display_score
from PIL import Image


def _jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), color=(0, 128, 255)).save(buf, format="JPEG")
    return buf.getvalue()


@pytest.mark.parametrize(
    "raw_score,expected",
    [
        (0.20, 0.0),  # floor (MIN_SCORE)
        (0.35, 1.0),  # ceiling (SCORE_CEILING)
        (0.50, 1.0),  # above ceiling, clamped
        (0.275, 0.5),  # midpoint
    ],
)
def test_display_score(raw_score, expected):
    assert _display_score(raw_score) == pytest.approx(expected)


def test_upload_returns_id_and_filename(client):
    response = client.post(
        "/api/photos/upload",
        files={"file": ("beach.jpg", _jpeg_bytes(), "image/jpeg")},
    )
    assert response.status_code == 200
    body = response.json()
    assert "id" in body
    assert body["filename"] == "beach.jpg"
    assert body["caption"] == "a cat on a mat"


def test_upload_rejects_non_image(client):
    response = client.post(
        "/api/photos/upload",
        files={"file": ("note.txt", b"text content", "text/plain")},
    )
    assert response.status_code == 400


def test_upload_calls_storage(client):
    with patch(
        "app.routers.photos.upload_photo", new_callable=AsyncMock
    ) as mock_storage:
        client.post(
            "/api/photos/upload",
            files={"file": ("photo.jpg", _jpeg_bytes(), "image/jpeg")},
        )
    mock_storage.assert_called_once()
    assert mock_storage.call_args[0][0]  # photo_id was passed


def test_upload_deduplicates(client):
    jpeg = _jpeg_bytes()
    with (
        patch(
            "app.routers.photos.photo_exists",
            new_callable=AsyncMock,
            return_value=True,
        ),
        patch(
            "app.routers.photos.upload_photo", new_callable=AsyncMock
        ) as mock_storage,
    ):
        r1 = client.post(
            "/api/photos/upload", files={"file": ("img.jpg", jpeg, "image/jpeg")}
        )
        r2 = client.post(
            "/api/photos/upload", files={"file": ("img.jpg", jpeg, "image/jpeg")}
        )
    assert r1.json()["id"] == r2.json()["id"]
    mock_storage.assert_not_called()


def test_upload_dedup_returns_stored_caption(client):
    jpeg = _jpeg_bytes()
    with (
        patch(
            "app.routers.photos.photo_exists",
            new_callable=AsyncMock,
            return_value=True,
        ),
        patch(
            "app.routers.photos.get_photo_record",
            new_callable=AsyncMock,
            return_value={
                "id": "x",
                "filename": "img.jpg",
                "uploaded_at": "",
                "file_size": 1,
                "caption": "a dog on a beach",
            },
        ),
    ):
        response = client.post(
            "/api/photos/upload", files={"file": ("img.jpg", jpeg, "image/jpeg")}
        )
    assert response.json()["caption"] == "a dog on a beach"


def test_upload_reindexes_when_storage_exists_but_qdrant_point_missing(client):
    """Covers storage/vector-store drift: e.g. a shared storage backend
    (same R2 bucket) reused across environments with separate, independent
    Qdrant collections. photo_exists() can be True while get_photo_record()
    is None for the same photo_id — the upload must self-heal by indexing
    into Qdrant instead of silently returning a blank caption."""
    jpeg = _jpeg_bytes()
    with (
        patch(
            "app.routers.photos.photo_exists",
            new_callable=AsyncMock,
            return_value=True,
        ),
        patch(
            "app.routers.photos.get_photo_record",
            new_callable=AsyncMock,
            return_value=None,
        ),
        patch(
            "app.routers.photos.upload_photo", new_callable=AsyncMock
        ) as mock_storage,
        patch("app.routers.photos.upsert_photo", new_callable=AsyncMock) as mock_upsert,
    ):
        response = client.post(
            "/api/photos/upload", files={"file": ("img.jpg", jpeg, "image/jpeg")}
        )
    assert response.status_code == 200
    assert response.json()["caption"] == "a cat on a mat"
    mock_storage.assert_not_called()
    mock_upsert.assert_called_once()


def test_upload_rejects_over_storage_limit(client):
    one_gib = 1 * 1024**3
    with patch(
        "app.routers.photos.get_total_storage_bytes",
        new_callable=AsyncMock,
        return_value=one_gib,
    ):
        response = client.post(
            "/api/photos/upload",
            files={"file": ("big.jpg", _jpeg_bytes(), "image/jpeg")},
        )
    assert response.status_code == 400
    assert "Storage limit" in response.json()["detail"]


def test_search_returns_results(client):
    hit = MagicMock()
    hit.id = "photo-abc"
    hit.payload = {"filename": "mountain.jpg", "caption": "a mountain over a lake"}
    hit.score = 0.275  # midpoint of MIN_SCORE..SCORE_CEILING -> 0.5 display score

    with patch(
        "app.routers.photos.search_photos", new_callable=AsyncMock, return_value=[hit]
    ):
        response = client.post("/api/photos/search", json={"query": "a mountain lake"})

    assert response.status_code == 200
    results = response.json()
    assert len(results) == 1
    assert results[0]["id"] == "photo-abc"
    assert results[0]["filename"] == "mountain.jpg"
    assert results[0]["caption"] == "a mountain over a lake"
    assert results[0]["score"] == pytest.approx(0.5)


def test_search_filters_low_score_results(client):
    def make_hit(id, score):
        h = MagicMock()
        h.id = id
        h.payload = {"filename": f"{id}.jpg"}
        h.score = score
        return h

    hits = [make_hit("a", 0.25), make_hit("b", 0.19)]
    with patch(
        "app.routers.photos.search_photos", new_callable=AsyncMock, return_value=hits
    ):
        response = client.post("/api/photos/search", json={"query": "something"})

    results = response.json()
    assert len(results) == 1
    assert results[0]["id"] == "a"
    assert results[0]["score"] == pytest.approx(1 / 3)


def test_search_returns_empty_list(client):
    response = client.post("/api/photos/search", json={"query": "nothing here"})
    assert response.status_code == 200
    assert response.json() == []


def test_search_uses_caption_override_when_present(client):
    hit = MagicMock()
    hit.id = "photo-abc"
    hit.payload = {
        "filename": "mountain.jpg",
        "caption": "a mountain over a lake",
        "caption_override": "Lake Tahoe trip",
    }
    hit.score = 0.275

    with patch(
        "app.routers.photos.search_photos", new_callable=AsyncMock, return_value=[hit]
    ):
        response = client.post("/api/photos/search", json={"query": "a mountain lake"})

    assert response.json()[0]["caption"] == "Lake Tahoe trip"


def test_keyword_search_returns_results_without_score(client):
    record = MagicMock()
    record.id = "photo-xyz"
    record.payload = {
        "filename": "party.jpg",
        "caption": "a group of people at a table",
    }

    with patch(
        "app.routers.photos.search_photos_keyword",
        new_callable=AsyncMock,
        return_value=[record],
    ) as mock_kw:
        response = client.post(
            "/api/photos/search", json={"query": "Alex", "mode": "keyword"}
        )

    mock_kw.assert_called_once_with("Alex", top_k=10)
    results = response.json()
    assert len(results) == 1
    assert results[0]["id"] == "photo-xyz"
    assert results[0]["caption"] == "a group of people at a table"
    assert "score" not in results[0]


def test_keyword_search_uses_caption_override(client):
    record = MagicMock()
    record.id = "photo-xyz"
    record.payload = {
        "filename": "party.jpg",
        "caption": "a group of people at a table",
        "caption_override": "Alex's birthday",
    }

    with patch(
        "app.routers.photos.search_photos_keyword",
        new_callable=AsyncMock,
        return_value=[record],
    ):
        response = client.post(
            "/api/photos/search", json={"query": "Alex", "mode": "keyword"}
        )

    assert response.json()[0]["caption"] == "Alex's birthday"


def test_list_photos_returns_page(client):
    photos = [
        {
            "id": "a",
            "filename": "a.jpg",
            "uploaded_at": "2026-01-01T00:00:00Z",
            "file_size": 100,
            "caption": "a cat",
        },
        {
            "id": "b",
            "filename": "b.jpg",
            "uploaded_at": "2026-01-02T00:00:00Z",
            "file_size": 200,
            "caption": "a dog",
        },
    ]
    with patch(
        "app.routers.photos.list_photos",
        new_callable=AsyncMock,
        return_value=(photos, "b"),
    ):
        response = client.get("/api/photos")
    assert response.status_code == 200
    body = response.json()
    assert body["photos"] == photos
    assert body["next_offset"] == "b"


def test_list_photos_passes_pagination_params(client):
    with patch(
        "app.routers.photos.list_photos",
        new_callable=AsyncMock,
        return_value=([], None),
    ) as mock_list:
        client.get("/api/photos?limit=10&offset=xyz")
    mock_list.assert_called_once_with(limit=10, offset="xyz")


def test_storage_stats(client):
    one_gib = 1 * 1024**3
    with patch(
        "app.routers.photos.get_total_storage_bytes",
        new_callable=AsyncMock,
        return_value=12345,
    ):
        response = client.get("/api/storage")
    assert response.status_code == 200
    assert response.json() == {"used_bytes": 12345, "limit_bytes": one_gib}


def test_get_photo_redirects(client):
    with patch(
        "app.routers.photos.photo_exists",
        new_callable=AsyncMock,
        return_value=True,
    ):
        response = client.get(
            "/api/photos/00000000-0000-4000-8000-000000000001", follow_redirects=False
        )
    assert response.status_code == 302
    assert response.headers["location"] == "https://r2.example.com/photo"


def test_get_photo_not_found(client):
    response = client.get("/api/photos/00000000-0000-4000-8000-000000000002")
    assert response.status_code == 404


def test_delete_photo_success(client):
    with patch(
        "app.routers.photos.photo_exists",
        new_callable=AsyncMock,
        return_value=True,
    ):
        response = client.delete("/api/photos/00000000-0000-4000-8000-000000000001")
    assert response.status_code == 200
    assert response.json() == {"deleted": "00000000-0000-4000-8000-000000000001"}


def test_delete_photo_not_found(client):
    response = client.delete("/api/photos/00000000-0000-4000-8000-000000000002")
    assert response.status_code == 404


def test_edit_caption_success(client):
    existing = {
        "id": "00000000-0000-4000-8000-000000000001",
        "filename": "img.jpg",
        "uploaded_at": "",
        "file_size": 1,
        "caption": "a cat on a mat",
        "caption_override": "",
    }
    with (
        patch(
            "app.routers.photos.get_photo_record",
            new_callable=AsyncMock,
            return_value=existing,
        ),
        patch(
            "app.routers.photos.update_caption_override", new_callable=AsyncMock
        ) as mock_update,
    ):
        response = client.patch(
            "/api/photos/00000000-0000-4000-8000-000000000001",
            json={"caption": "Alex's birthday"},
        )

    assert response.status_code == 200
    assert response.json() == {
        "id": "00000000-0000-4000-8000-000000000001",
        "caption": "Alex's birthday",
    }
    mock_update.assert_called_once_with(
        "00000000-0000-4000-8000-000000000001", "Alex's birthday"
    )


def test_edit_caption_not_found(client):
    response = client.patch(
        "/api/photos/00000000-0000-4000-8000-000000000002", json={"caption": "anything"}
    )
    assert response.status_code == 404


def test_edit_caption_empty_string_reverts_to_auto_caption(client):
    existing = {
        "id": "00000000-0000-4000-8000-000000000001",
        "filename": "img.jpg",
        "uploaded_at": "",
        "file_size": 1,
        "caption": "a cat on a mat",
        "caption_override": "old note",
    }
    with patch(
        "app.routers.photos.get_photo_record",
        new_callable=AsyncMock,
        return_value=existing,
    ):
        response = client.patch(
            "/api/photos/00000000-0000-4000-8000-000000000001", json={"caption": ""}
        )

    assert response.status_code == 200
    assert response.json() == {
        "id": "00000000-0000-4000-8000-000000000001",
        "caption": "a cat on a mat",
    }


@pytest.mark.parametrize("operation", ["encode_image", "caption_image"])
def test_failed_inference_leaves_no_blob(client, operation):
    with (
        patch(f"app.routers.photos.{operation}", side_effect=RuntimeError),
        patch("app.routers.photos.upload_photo") as upload,
        pytest.raises(RuntimeError),
    ):
        client.post(
            "/api/photos/upload",
            files={"file": ("cat.jpg", _jpeg_bytes(), "image/jpeg")},
        )
    upload.assert_not_awaited()


def test_retry_after_failed_index_reuses_blob(client):
    files = {"file": ("cat.jpg", _jpeg_bytes(), "image/jpeg")}
    with (
        patch(
            "app.routers.photos.photo_exists", side_effect=[False, False, True, True]
        ),
        patch("app.routers.photos.upload_photo") as upload,
        patch("app.routers.photos.delete_photo_from_storage") as delete,
        patch(
            "app.routers.photos.upsert_photo", side_effect=[TimeoutError, None]
        ) as index,
    ):
        with pytest.raises(TimeoutError):
            client.post("/api/photos/upload", files=files)
        assert client.post("/api/photos/upload", files=files).status_code == 200
    upload.assert_awaited_once()
    delete.assert_not_awaited()
    assert index.await_count == 2


def test_delete_retries_after_index_failure(client):
    with (
        patch("app.routers.photos.photo_exists", side_effect=[True, False]),
        patch("app.routers.photos.get_photo_record", return_value={"id": "x"}),
        patch("app.routers.photos.delete_photo_from_storage") as delete_blob,
        patch(
            "app.routers.photos.delete_photo", side_effect=[TimeoutError, None]
        ) as delete,
    ):
        with pytest.raises(TimeoutError):
            client.delete("/api/photos/00000000-0000-4000-8000-000000000001")
        delete_blob.assert_awaited_once_with("00000000-0000-4000-8000-000000000001")
        assert (
            client.delete(
                "/api/photos/00000000-0000-4000-8000-000000000001"
            ).status_code
            == 200
        )
    assert delete.await_count == 2


@pytest.fixture
def store(client):
    """Stateful storage and index whose calls yield, so requests can interleave."""
    blobs, records = set(), {}

    async def exists(photo_id):
        await asyncio.sleep(0)
        return photo_id in blobs

    async def upload(photo_id, *_):
        await asyncio.sleep(0)
        blobs.add(photo_id)

    async def record(photo_id):
        await asyncio.sleep(0)
        return records.get(photo_id)

    async def index(photo_id, **payload):
        await asyncio.sleep(0)
        records[photo_id] = payload

    async def used():
        total = sum(r["file_size"] for r in records.values())
        await asyncio.sleep(0)
        return total

    with (
        patch("app.routers.photos._store_lock", asyncio.Lock()),
        patch("app.routers.photos.photo_exists", exists),
        patch("app.routers.photos.upload_photo", upload),
        patch("app.routers.photos.get_photo_record", record),
        patch("app.routers.photos.upsert_photo", index),
        patch("app.routers.photos.get_total_storage_bytes", used),
    ):
        yield records


def _upload_together(client, images):
    async def run():
        transport = httpx.ASGITransport(app=client.app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", headers=dict(client.headers)
        ) as http:
            return await asyncio.gather(
                *(
                    http.post(
                        "/api/photos/upload",
                        files={"file": ("a.jpg", image, "image/jpeg")},
                    )
                    for image in images
                )
            )

    return asyncio.run(run())


def test_concurrent_uploads_respect_the_storage_limit(client, store, monkeypatch):
    monkeypatch.setattr("app.routers.photos.STORAGE_LIMIT_BYTES", 10)
    responses = _upload_together(client, [bytes([i]) * 6 for i in range(5)])
    assert sorted(r.status_code for r in responses) == [200, 400, 400, 400, 400]
    assert len(store) == 1


def test_slow_duplicate_upload_keeps_an_edited_caption(client, store, monkeypatch):
    calls = 0

    async def caption(_):
        nonlocal calls
        calls += 1
        if calls == 2:
            while not store:
                await asyncio.sleep(0)
            next(iter(store.values()))["caption_override"] = "edited"
        return "generated"

    monkeypatch.setattr("app.routers.photos.caption_image", caption)
    responses = _upload_together(client, [b"same", b"same"])
    assert calls == 2
    assert [r.json()["caption"] for r in responses] == ["generated", "edited"]
    assert next(iter(store.values()))["caption_override"] == "edited"


@pytest.mark.parametrize("photo_id", ["x" * 300, "%00", "0" * 32])
def test_malformed_photo_id_is_not_found(client, photo_id):
    url = f"/api/photos/{photo_id}"
    assert client.get(url).status_code == 404
    assert client.delete(url).status_code == 404
    assert client.patch(url, json={"caption": "cat"}).status_code == 404


@pytest.mark.parametrize("used", [0, 1024**3])
def test_restore_missing_blob_preserves_caption(client, used):
    record = {"caption": "original", "caption_override": "edited"}
    with (
        patch("app.routers.photos.get_photo_record", return_value=record),
        patch("app.routers.photos.get_total_storage_bytes", return_value=used),
        patch("app.routers.photos.upload_photo") as upload,
        patch("app.routers.photos.upsert_photo") as index,
    ):
        response = client.post(
            "/api/photos/upload", files={"file": ("a.jpg", b"same", "image/jpeg")}
        )
    assert response.status_code == 200
    assert response.json()["caption"] == "edited"
    upload.assert_awaited_once_with(response.json()["id"], b"same", "image/jpeg")
    index.assert_not_awaited()


def test_duplicate_filling_last_space_during_capacity_check(client, store, monkeypatch):
    monkeypatch.setattr("app.routers.photos.STORAGE_LIMIT_BYTES", 4)
    first = True

    async def used():
        nonlocal first
        if first:
            first = False
            for _ in range(20):
                if store:
                    break
                await asyncio.sleep(0)
        return sum(r["file_size"] for r in store.values())

    monkeypatch.setattr("app.routers.photos.get_total_storage_bytes", used)
    responses = _upload_together(client, [b"same", b"same"])
    assert [r.status_code for r in responses] == [200, 200]
    assert len(store) == 1


@pytest.mark.parametrize("operation", ["upload", "edit", "delete"])
def test_cancelled_write_keeps_store_locked(client, monkeypatch, operation):
    from app.routers import photos
    from fastapi import Request, UploadFile
    from starlette.datastructures import Headers

    async def run():
        started = asyncio.Event()
        finish = asyncio.Event()
        lock = asyncio.Lock()
        monkeypatch.setattr(photos, "_store_lock", lock)

        async def write(*args, **kwargs):
            started.set()
            await finish.wait()

        async def lookup(photo_id):
            assert lock.locked()
            return {"caption": "old"}

        request = Request({"type": "http", "path": "/photos", "headers": []})
        if operation == "upload":
            monkeypatch.setattr(photos, "upsert_photo", write)
            file = UploadFile(
                io.BytesIO(b"photo"), headers=Headers({"content-type": "image/jpeg"})
            )
            action = photos.upload_photo_endpoint(request, file)
        else:
            monkeypatch.setattr(photos, "get_photo_record", lookup)
            photo_id = photos._photo_id(b"photo")
            if operation == "edit":
                monkeypatch.setattr(photos, "update_caption_override", write)
                action = photos.edit_caption(
                    request, photo_id, photos.CaptionEditRequest(caption="new")
                )
            else:
                monkeypatch.setattr(photos, "delete_photo", write)
                action = photos.delete_photo_endpoint(request, photo_id)

        task = asyncio.create_task(action)
        try:
            await asyncio.wait_for(started.wait(), timeout=1)
            for _ in range(2):
                task.cancel()
                await asyncio.sleep(0)
                assert lock.locked()
        finally:
            finish.set()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert not lock.locked()

    asyncio.run(run())
