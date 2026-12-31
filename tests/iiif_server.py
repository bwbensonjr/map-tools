"""A local IIIF server for the atlas-fetch tests: manifests, info.json, images, tiles, faults.

Images are generated with Pillow and served from memory. Every request is
logged with its User-Agent. Faults are set per path or per image id:

    srv.queue["/iiif/p3/info.json"] = [(429, {"Retry-After": "30"}, b"")]   # next responses for a path
    srv.missing.add("p2")      # 404 for everything under that image
    srv.forbidden.add("p2")    # 403
    srv.truncated.add("p2")    # full image body cut short
    srv.reduced.add("p2")      # full image request answered at half size
    srv.quiet_cap = 150        # like Harvard: no output wider or taller than this, undeclared
    srv.offby = 1              # best-fit (!w,h) sizes come back this many px too large
"""

import io
import json
import re
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image, ImageDraw


def make_image(seed, width, height):
    """A deterministic test image: colour gradient, grid lines and a seed-dependent block."""
    ramp = Image.linear_gradient("L")                     # 256x256, dark to light downwards
    red = ramp.rotate(90, expand=True).transpose(Image.Transpose.FLIP_LEFT_RIGHT).resize((width, height))
    green = ramp.resize((width, height))
    blue = Image.new("L", (width, height), (seed * 37) % 256)
    img = Image.merge("RGB", (red, green, blue))
    d = ImageDraw.Draw(img)
    for x in range(0, width, 50):
        d.line([(x, 0), (x, height)], fill=(0, 0, 0), width=2)
    for y in range(0, height, 50):
        d.line([(0, y), (width, y)], fill=(0, 0, 0), width=2)
    d.rectangle([20 + seed * 7, 20, 60 + seed * 7, 60], fill=(255, 255, 255))
    return img


def jpeg(img, quality=95):
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


@dataclass
class TestImage:
    id: str
    label: str
    image: Image.Image
    version: int = 2
    max_width: int | None = None
    tile: int = 256
    full_bytes: bytes = b""

    @property
    def size(self):
        return self.image.size


@dataclass
class IIIFServer:
    images: dict = field(default_factory=dict)
    order: list = field(default_factory=list)
    log: list = field(default_factory=list)
    queue: dict = field(default_factory=dict)
    missing: set = field(default_factory=set)
    forbidden: set = field(default_factory=set)
    truncated: set = field(default_factory=set)
    reduced: set = field(default_factory=set)
    quiet_cap: int | None = None
    offby: int = 0
    base: str = ""

    def add(self, id, label, width=300, height=200, version=2, max_width=None, tile=256, seed=None):
        img = make_image(seed if seed is not None else len(self.images) + 1, width, height)
        t = TestImage(id, label, img, version, max_width, tile)
        t.full_bytes = jpeg(img)
        self.images[id] = t
        self.order.append(id)
        return t

    def url(self, path):
        return f"{self.base}{path}"

    def image_url(self, id):
        return f"{self.base}/iiif/{id}"

    def paths(self):
        return [p for p, _ in self.log]

    # ---- documents

    def info(self, t):
        w, h = t.size
        tiles = [{"width": t.tile, "height": t.tile, "scaleFactors": [1, 2, 4]}]
        if t.version == 3:
            doc = {"@context": "http://iiif.io/api/image/3/context.json", "id": self.image_url(t.id),
                   "type": "ImageService3", "protocol": "http://iiif.io/api/image", "profile": "level2",
                   "width": w, "height": h, "tiles": tiles}
            if t.max_width:
                doc["maxWidth"] = t.max_width
        else:
            profile = ["http://iiif.io/api/image/2/level2.json", {"formats": ["jpg"]}]
            if t.max_width:
                profile[1]["maxWidth"] = t.max_width
            doc = {"@context": "http://iiif.io/api/image/2/context.json", "@id": self.image_url(t.id),
                   "protocol": "http://iiif.io/api/image", "width": w, "height": h,
                   "tiles": tiles, "profile": profile}
        return doc

    def manifest_v3(self):
        items = []
        for i, id in enumerate(self.order, 1):
            t = self.images[id]
            w, h = t.size
            items.append({
                "id": self.url(f"/canvas/{i}"), "type": "Canvas", "label": {"en": [t.label]},
                "width": w, "height": h,
                "items": [{"id": self.url(f"/page/{i}"), "type": "AnnotationPage", "items": [{
                    "id": self.url(f"/anno/{i}"), "type": "Annotation", "motivation": "painting",
                    "target": self.url(f"/canvas/{i}"),
                    "body": {"id": f"{self.image_url(id)}/full/max/0/default.jpg", "type": "Image",
                             "format": "image/jpeg", "width": w, "height": h,
                             "service": [{"id": self.image_url(id), "type": "ImageService3",
                                          "profile": "level2"}]}}]}]})
        return {"@context": "http://iiif.io/api/presentation/3/context.json",
                "id": self.url("/manifest-v3.json"), "type": "Manifest",
                "label": {"en": ["Test atlas"]}, "items": items}

    def manifest_v2(self):
        canvases = []
        for i, id in enumerate(self.order, 1):
            t = self.images[id]
            w, h = t.size
            canvases.append({
                "@id": self.url(f"/canvas/{i}"), "@type": "sc:Canvas", "label": t.label,
                "width": w, "height": h,
                "images": [{"@type": "oa:Annotation", "motivation": "sc:painting", "on": self.url(f"/canvas/{i}"),
                            "resource": {"@id": f"{self.image_url(id)}/full/full/0/default.jpg",
                                         "@type": "dctypes:Image", "format": "image/jpeg",
                                         "width": w, "height": h,
                                         "service": {"@context": "http://iiif.io/api/image/2/context.json",
                                                     "@id": self.image_url(id),
                                                     "profile": "http://iiif.io/api/image/2/level2.json"}}}]})
        return {"@context": "http://iiif.io/api/presentation/2/context.json",
                "@id": self.url("/manifest-v2.json"), "@type": "sc:Manifest", "label": "Test atlas",
                "sequences": [{"@type": "sc:Sequence", "canvases": canvases}]}

    # ---- routing

    def respond(self, path):
        """(status, headers, body) for a request path."""
        if self.queue.get(path):
            return self.queue[path].pop(0)
        clean = path.split("?", 1)[0]
        if clean == "/manifest-v3.json":
            return self._json(self.manifest_v3())
        if clean == "/manifest-v2.json":
            return self._json(self.manifest_v2())
        if clean == "/challenge":
            return 202, {"Content-Type": "text/html; charset=UTF-8"}, b""
        if clean == "/challenge-html":
            return 403, {"Content-Type": "text/html"}, (b"<!DOCTYPE html><html><head><title>Just a moment..."
                                                        b"</title></head><body>cf-chl</body></html>")
        m = re.match(r"^/static/([^/]+)\.jpg$", clean)
        if m and m.group(1) in self.images:
            return 200, {"Content-Type": "image/jpeg"}, self.images[m.group(1)].full_bytes
        m = re.match(r"^/iiif/([^/]+)(/.*)?$", clean)
        if not m or m.group(1) not in self.images:
            return 404, {"Content-Type": "text/plain"}, b"not found"
        id, rest = m.group(1), m.group(2) or ""
        t = self.images[id]
        if id in self.missing:
            return 404, {"Content-Type": "text/plain"}, b"not found"
        if id in self.forbidden:
            return 403, {"Content-Type": "text/plain"}, b"forbidden"
        if rest in ("", "/"):
            return 303, {"Location": f"{self.image_url(id)}/info.json"}, b""
        if rest == "/info.json":
            return self._json(self.info(t))
        m = re.match(r"^/(full|\d+,\d+,\d+,\d+)/([^/]+)/0/default\.jpg$", rest)
        if not m:
            return 400, {"Content-Type": "text/plain"}, b"bad request"
        region, size = m.groups()
        w, h = t.size
        if region == "full":
            x, y, rw, rh = 0, 0, w, h
        else:
            x, y, rw, rh = (int(v) for v in region.split(","))
        if size in ("full", "max"):
            out = (rw, rh)
        elif (bm := re.match(r"^!(\d+),(\d+)$", size)):
            k = min(int(bm.group(1)) / rw, int(bm.group(2)) / rh, 1.0)
            out = (int(rw * k + 0.5) + self.offby, int(rh * k + 0.5) + self.offby)
        elif (sm := re.match(r"^(\d+),$", size)):
            out = (int(sm.group(1)), round(rh * int(sm.group(1)) / rw))
        else:
            return 400, {"Content-Type": "text/plain"}, b"unsupported size"
        if t.max_width and out[0] > t.max_width:
            return 400, {"Content-Type": "text/plain"}, b"size above maxWidth"
        if self.quiet_cap and max(out) > self.quiet_cap:
            k = self.quiet_cap / max(out)
            out = (round(out[0] * k), round(out[1] * k))
        if region == "full" and out == (w, h):
            if id in self.reduced:
                return 200, {"Content-Type": "image/jpeg"}, jpeg(t.image.resize((w // 2, h // 2)))
            body = t.full_bytes
            if id in self.truncated:
                body = body[: len(body) // 2]
            return 200, {"Content-Type": "image/jpeg"}, body
        piece = t.image.crop((x, y, x + rw, y + rh))
        if piece.size != out:
            piece = piece.resize(out)
        return 200, {"Content-Type": "image/jpeg"}, jpeg(piece)

    def _json(self, doc):
        return 200, {"Content-Type": "application/json"}, json.dumps(doc).encode()


def start(srv):
    """Serve srv on a free localhost port in a daemon thread; returns the HTTP server."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            srv.log.append((self.path, self.headers.get("User-Agent", "")))
            status, headers, body = srv.respond(self.path)
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.base = f"http://127.0.0.1:{httpd.server_address[1]}"
    threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    return httpd
