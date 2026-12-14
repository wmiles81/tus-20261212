import base64
import hashlib
import os

import pytest


ROUTE = "/api/county/map"
# A synthetic one-pixel PNG.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


@pytest.fixture
def art(owner, monkeypatch):
    path = owner.app.state.home / "art" / "county.png"
    path.parent.mkdir()
    path.write_bytes(PNG)
    monkeypatch.setattr("tus.county.COUNTY_SHA256", hashlib.sha256(PNG).hexdigest())
    return path


def test_saved_link_requires_directory_access(operator):
    assert operator.get("/api/directory").status_code == 403
    assert operator.get(ROUTE).status_code == 403


def test_art(owner, operator, art):
    assert operator.get(ROUTE).status_code == 403
    response = owner.get(ROUTE)
    assert response.status_code == 200
    assert response.content == PNG
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "no-store"
    art.write_bytes(b"replacement")
    assert owner.get(ROUTE).status_code == 404
    art.unlink()
    assert owner.get(ROUTE).status_code == 404
    assert owner.get("/api/directory").status_code == 200


@pytest.mark.parametrize("directory", [False, True])
def test_reject_links_to_verified_bytes(owner, art, directory):
    path = art.parent if directory else art
    original = path.rename(path.with_suffix(".original"))
    path.symlink_to(original)
    assert owner.get(ROUTE).status_code == 404


def test_reject_special_files(owner, art):
    art.unlink()
    os.mkfifo(art)
    assert owner.get(ROUTE).status_code == 404
    art.unlink()
    art.mkdir()
    assert owner.get(ROUTE).status_code == 404


def test_oversize_even_with_matching_digest(owner, art, monkeypatch):
    monkeypatch.setattr("tus.county._MAX_BYTES", len(PNG) - 1)
    assert owner.get(ROUTE).status_code == 404
