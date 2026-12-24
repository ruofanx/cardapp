"""SPA shell must not be cached by iOS WKWebView; hashed assets may be."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import app as app_module


def _assert_no_store(headers):
    cache = (headers.get("cache-control") or "").lower()
    assert "no-cache" in cache
    assert "no-store" in cache
    assert "must-revalidate" in cache
    assert (headers.get("pragma") or "").lower() == "no-cache"


def test_index_html_is_not_cached():
    client = TestClient(app_module.app)
    for path in ("/", "/index.html"):
        res = client.get(path)
        assert res.status_code == 200
        assert "text/html" in (res.headers.get("content-type") or "")
        _assert_no_store(res.headers)


def test_hashed_frontend_assets_stay_cacheable():
    dist = Path(app_module.FRONTEND_DIR)
    assets = sorted((dist / "assets").glob("index-*.js"))
    assert assets, "expected a hashed Vite JS bundle in static/dist/assets"
    res = TestClient(app_module.app).get(f"/assets/{assets[0].name}")
    assert res.status_code == 200
    cache = (res.headers.get("cache-control") or "").lower()
    assert "no-store" not in cache
