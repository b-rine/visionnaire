import asyncio
import io
import threading
from unittest.mock import MagicMock, patch

import pytest
from app.services import r2_client, storage, triton_client, vector_store
from botocore.exceptions import ClientError


@pytest.mark.parametrize(
    "service,call",
    [
        (triton_client, triton_client.triton_ready),
        (triton_client, lambda: triton_client.encode_text("cat")),
        (vector_store, vector_store.init_collection),
        (vector_store, vector_store.get_total_storage_bytes),
        (r2_client, lambda: r2_client.object_exists_in_r2("x")),
    ],
)
def test_client_created_off_event_loop(service, call):
    loop_thread = threading.get_ident()

    def create_client(**kwargs):
        assert threading.get_ident() != loop_thread
        raise TimeoutError

    with patch.object(service, "_client", create_client), pytest.raises(TimeoutError):
        asyncio.run(call())


@pytest.mark.parametrize("code", ["404", "NoSuchKey", "AccessDenied", "500"])
def test_r2_only_treats_missing_objects_as_absent(code):
    client = MagicMock()
    client.head_object.side_effect = ClientError(
        {"Error": {"Code": code}}, "HeadObject"
    )
    with patch.object(r2_client, "_client", return_value=client):
        if code in ("404", "NoSuchKey"):
            assert not asyncio.run(r2_client.object_exists_in_r2("x"))
        else:
            with pytest.raises(ClientError):
                asyncio.run(r2_client.object_exists_in_r2("x"))


def test_local_stat_failure_propagates():
    with (
        patch("pathlib.Path.stat", side_effect=PermissionError),
        pytest.raises(PermissionError),
    ):
        asyncio.run(storage._local_exists("x"))


def test_failed_local_upload_leaves_no_partial_file(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "LOCAL_PHOTOS_DIR", tmp_path)
    original_open = io.open

    def open_failing_file(*args, **kwargs):
        file = original_open(*args, **kwargs)
        write = file.write

        def partial_write(data):
            write(data[:2])
            raise OSError("disk full")

        file.write = partial_write
        return file

    with patch("io.open", open_failing_file), pytest.raises(OSError, match="disk full"):
        asyncio.run(storage._local_upload("x", b"photo", "image/jpeg"))
    assert not list(tmp_path.iterdir())
    asyncio.run(storage._local_upload("x", b"photo", "image/jpeg"))
    assert (tmp_path / "x").read_bytes() == b"photo"
