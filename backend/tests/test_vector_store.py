import asyncio
from unittest.mock import MagicMock, patch

import pytest
from app.services.vector_store import VECTOR_SIZE, init_collection, qdrant_ready
from qdrant_client.models import Distance, VectorParams


def test_qdrant_ready_requires_matching_photos_collection():
    client = MagicMock()
    client.collection_exists.return_value = False
    with patch("app.services.vector_store._client", return_value=client):
        assert asyncio.run(qdrant_ready()) is False
        client.collection_exists.assert_called_once_with("photos")
        client.collection_exists.return_value = True
        params = client.get_collection.return_value.config.params
        params.vectors = VectorParams(size=1, distance=Distance.COSINE)
        assert asyncio.run(qdrant_ready()) is False
        params.vectors = VectorParams(size=VECTOR_SIZE, distance=Distance.COSINE)
        assert asyncio.run(qdrant_ready()) is True
    client.get_collection.assert_called_with("photos")
    client.delete_collection.assert_not_called()
    client.create_collection.assert_not_called()


def test_startup_preserves_incompatible_collection():
    client = MagicMock()
    client.collection_exists.return_value = True
    client.get_collection.return_value.config.params.vectors = VectorParams(
        size=1, distance=Distance.COSINE
    )
    with (
        patch("app.services.vector_store._client", return_value=client),
        pytest.raises(RuntimeError, match="photos.*768"),
    ):
        asyncio.run(init_collection())
    client.delete_collection.assert_not_called()
    client.create_collection.assert_not_called()
    client.create_payload_index.assert_not_called()
