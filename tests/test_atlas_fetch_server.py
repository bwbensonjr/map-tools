"""The local IIIF fixture serves what the atlas-fetch tests rely on."""

import io
import json
import urllib.request

from PIL import Image


def get(url):
    with urllib.request.urlopen(url) as r:
        return r.status, r.read()


def test_fixture_serves_manifest_info_image_and_tile(iiif_server):
    status, body = get(iiif_server.url("/manifest-v3.json"))
    assert status == 200 and len(json.loads(body)["items"]) == 6
    status, body = get(iiif_server.image_url("p1") + "/info.json")
    info = json.loads(body)
    assert (info["width"], info["height"]) == (300, 200)
    status, body = get(iiif_server.image_url("p1") + "/full/full/0/default.jpg")
    assert Image.open(io.BytesIO(body)).size == (300, 200)
    status, body = get(iiif_server.image_url("p1") + "/0,0,256,200/256,/0/default.jpg")
    assert Image.open(io.BytesIO(body)).size == (256, 200)
    assert len(iiif_server.log) == 4
