"""Permanent file store (Supabase Storage) against an in-memory fake of its REST API."""
import io

import httpx
import pytest
from PIL import Image

from app.config import get_settings
from app.services import photos, storage


@pytest.fixture
def fake_store(monkeypatch):
    objects: dict[str, bytes] = {}
    calls = {"fail": False}

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["authorization"] == "Bearer service-key"
        if calls["fail"]:
            return httpx.Response(500, text="down")
        path = req.url.path.removeprefix("/storage/v1")
        if req.method == "POST" and path.startswith("/object/"):
            objects[path.removeprefix("/object/")] = req.content
            return httpx.Response(200, json={"Key": path})
        if req.method == "GET" and path.startswith("/object/"):
            key = path.removeprefix("/object/")
            return httpx.Response(200, content=objects[key]) if key in objects else httpx.Response(400)
        if req.method == "DELETE":
            import json
            b = path.removeprefix("/object/")
            for p in json.loads(req.content)["prefixes"]:
                objects.pop(f"{b}/{p}", None)
            return httpx.Response(200, json=[])
        if req.method == "GET" and path.startswith("/bucket/"):
            return httpx.Response(200, json={"id": path})
        return httpx.Response(404)

    s = get_settings()
    monkeypatch.setattr(s, "supabase_url", "https://fake.supabase.co")
    monkeypatch.setattr(s, "supabase_service_role_key", "service-key")
    monkeypatch.setattr(storage, "_client", lambda: httpx.Client(
        base_url="https://fake.supabase.co/storage/v1", transport=httpx.MockTransport(handler),
        headers={"Authorization": "Bearer service-key"}))
    return objects, calls


def _jpeg():
    b = io.BytesIO()
    Image.new("RGB", (200, 200), "teal").save(b, "JPEG")
    return b.getvalue()


def test_disabled_without_settings():
    assert not storage.enabled() and storage.probe() is None
    storage.put("x/abc.jpg", b"1", private=False)          # no-op, no error


def test_saved_photo_survives_loss_of_local_disk(fake_store):
    objects, _ = fake_store
    rel = photos.save_private(_jpeg())
    assert f"private-uploads/{rel}" in objects
    local = get_settings().private_upload_path / rel
    original = local.read_bytes()
    local.unlink()                                          # what a Render restart does
    assert photos.read_private(rel) == original             # restored from the permanent store
    assert local.is_file()
    pub = photos.publish(rel, "employees")
    assert f"uploads/{pub}" in objects
    photos.delete(rel, private=True)
    assert f"private-uploads/{rel}" not in objects and not local.exists()


def test_public_upload_route_restores_missing_file(client, fake_store):
    pub = photos.save(photos.clean(_jpeg()), "employees", private=False)
    (get_settings().upload_path / pub).unlink()
    r = client.get(f"/uploads/{pub}")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert client.get("/uploads/employees/" + "0" * 24 + ".jpg").status_code == 404
    assert client.get("/uploads/%2e%2e/%2e%2e/app/config.py").status_code == 404


def test_pending_photos_are_not_served_publicly(client, fake_store):
    rel = photos.save_private(_jpeg())
    assert client.get(f"/uploads/{rel}").status_code == 404


def test_store_failure_refuses_the_upload(fake_store):
    _, calls = fake_store
    calls["fail"] = True
    with pytest.raises(Exception) as e:
        photos.save_private(_jpeg())
    assert getattr(e.value, "status_code", None) == 503
    assert storage.probe() == {"uploads": "HTTP 500", "private-uploads": "HTTP 500"}


def test_unsafe_paths_rejected(fake_store):
    assert storage.ensure_local("../../etc/passwd", private=False) is None
    with pytest.raises(ValueError):
        storage._check("a/../b.jpg")
