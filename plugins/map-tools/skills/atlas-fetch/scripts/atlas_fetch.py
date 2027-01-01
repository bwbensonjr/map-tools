# /// script
# requires-python = ">=3.11"
# dependencies = ["pillow"]
# ///
"""Download the plate images of a digitized map atlas for atlas-stitch.

Two steps, with a file to review in between:
  list SOURCE      resolve a source into pages.csv: one row per page with its
                   label, plate number (read from the label), image and size
  fetch            download the plates in pages.csv into scans/ as
                   plate-N.jpg (and index.jpg), at full resolution or at
                   most --max-size pixels on the long side

A SOURCE is one of:
  - a IIIF Presentation manifest URL (version 2 or 3)
  - a IIIF image: its info.json, its base id, or a full image request such
    as .../full/full/0/default.jpg?download=true
  - a URL template with {n} (or {n:04d} for zero-padded ids) plus
    --range A-B, one image per number
  - a Library of Congress resource page (www.loc.gov/resource/<id>/): its
    image template on tile.loc.gov is worked out from the id, and the pages
    are listed from 1 until three ids in a row are missing (or --range)

Fix plate numbers in pages.csv before fetching. Run any command with
--project DIR, or from inside the project directory.
"""

import argparse
import csv
import email.utils
import http.client
import io
import json
import os
import re
import sys
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image

VERSION = "0.3.0"
USER_AGENT = f"map-tools-atlas-fetch/{VERSION} (+https://github.com/bwbensonjr/map-tools)"
PAGES_NAME = "pages.csv"
COLUMNS = ["order", "label", "plate", "image", "width", "height", "service"]
INDEX = "index"
JPEG_QUALITY = 95
DEFAULT_CHUNK = 1024
RETRY_STATUSES = {429, 500, 502, 503, 504}
# While list probes ids in a range, a 5xx usually means the id does not exist
# (tile.loc.gov answers 500 or 503 for some missing ids): retry it only once.
PROBE_SERVER_RETRIES = 1
# Library of Congress image server and the page names it uses after the item id.
LOC_IIIF = "https://tile.loc.gov/image-services/iiif/"
LOC_RESOURCE = re.compile(r"^https?://(?:www\.)?loc\.gov/resource/(?P<cls>[a-z0-9]+)\.(?P<item>[a-z0-9]+)/?"
                          r"(?:\?(?P<query>[^#]*))?(?:#.*)?$", re.I)
LOC_PAGE_FORMS = ["ca{n:06d}"]
LOC_MISSING_RUN = 3
LOC_MAX_PAGES = 2000
# Atlas scans are large; keep Pillow's bomb check but well above any real plate.
Image.MAX_IMAGE_PIXELS = 500_000_000

SOURCE_FORMS = ("Give one of: a IIIF manifest URL; a IIIF image link (its info.json, base id, or a "
                "full image request such as .../full/full/0/default.jpg); or a URL template with "
                "{n} plus --range A-B. See the skill's references/sources.md for how to find them.")


class FetchError(Exception):
    """A problem the user must fix; reported without a traceback."""


class HttpError(FetchError):
    def __init__(self, status, url, reason=""):
        self.status = status
        self.url = url
        super().__init__(f"HTTP {status}{' ' + reason if reason else ''} for {url}")


# ---------------------------------------------------------------- HTTP


class Http:
    """Sequential GETs with a polite delay and retries for transient errors."""

    def __init__(self, delay=1.0, retries=5, backoff=2.0, timeout=60):
        self.delay = delay
        self.retries = retries
        self.backoff = backoff
        self.timeout = timeout
        self.requests = 0

    def get(self, url, server_retries=None):
        """Return (status, headers, body). Retries 429, 5xx and network errors.

        server_retries, when given, caps the retries for 5xx answers (429 and
        network errors still get the full count)."""
        attempt = 0
        while True:
            wait = None
            try:
                status, headers, body = self._once(url)
                return status, headers, body
            except urllib.error.HTTPError as e:
                limit = self.retries
                if server_retries is not None and e.code >= 500:
                    limit = min(limit, server_retries)
                if e.code not in RETRY_STATUSES or attempt >= limit:
                    raise HttpError(e.code, url, e.reason or "") from None
                wait = max(self.backoff * 2 ** attempt, retry_after(e.headers))
                why = f"HTTP {e.code}"
            except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException) as e:
                if attempt >= self.retries:
                    raise FetchError(f"{url}: {getattr(e, 'reason', e)}") from None
                wait = self.backoff * 2 ** attempt
                why = type(e).__name__
            attempt += 1
            print(f"  {why}; retry {attempt}/{self.retries} in {wait:.0f} s", file=sys.stderr)
            time.sleep(wait)

    def _once(self, url):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
        self.requests += 1
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return r.status, r.headers, r.read()
        finally:
            if self.delay:
                time.sleep(self.delay)


def retry_after(headers):
    """Seconds asked for by a Retry-After header (number or HTTP date), else 0."""
    value = (headers or {}).get("Retry-After")
    if not value:
        return 0
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = email.utils.parsedate_to_datetime(value)
        return max(0.0, when.timestamp() - time.time())
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------- IIIF

IMAGE_REQUEST = re.compile(
    r"^(?P<base>.+?)/(?:full|square|pct:[\d.,]+|\d+,\d+,\d+,\d+)"
    r"/(?:full|max|\^?!?(?:pct:[\d.]+|\d*,\d*))"
    r"/!?\d+(?:\.\d+)?/(?:default|color|colour|gray|grey|bitonal|native)"
    r"\.(?:jpg|jpeg|png|tif|tiff|gif|webp|jp2)(?:\?.*)?$", re.I)


def image_base(url):
    """Base id of a IIIF image URL (info.json or image request), or None."""
    m = IMAGE_REQUEST.match(url)
    if m:
        return m.group("base")
    m = re.match(r"^(.+?)/info\.json(?:\?.*)?$", url)
    return m.group(1) if m else None


def context_text(doc):
    ctx = doc.get("@context", "")
    return " ".join(ctx) if isinstance(ctx, list) else str(ctx)


def is_image_info(doc):
    t = doc.get("type") or doc.get("@type") or ""
    return ("iiif.io/api/image" in context_text(doc) or str(t).startswith("ImageService")
            or doc.get("protocol") == "http://iiif.io/api/image")


def is_manifest(doc):
    t = doc.get("type") or doc.get("@type") or ""
    return "presentation" in context_text(doc) or t in ("Manifest", "sc:Manifest")


class ImageInfo:
    """What fetch needs from an info.json."""

    def __init__(self, doc):
        self.id = str(doc.get("id") or doc.get("@id") or "").rstrip("/")
        self.width = int(doc["width"])
        self.height = int(doc["height"])
        t = str(doc.get("type") or "")
        self.version = 3 if ("/image/3" in context_text(doc) or t == "ImageService3") else 2
        limits = dict(doc)
        for p in doc.get("profile", []) if isinstance(doc.get("profile"), list) else []:
            if isinstance(p, dict):
                limits = {**p, **limits}
        self.max_width = limits.get("maxWidth")
        self.max_height = limits.get("maxHeight") or (self.max_width if self.max_width else None)
        self.max_area = limits.get("maxArea")
        tiles = doc.get("tiles") or []
        self.tile = None
        for t in tiles:
            if 1 in t.get("scaleFactors", [1]):
                w = int(t["width"])
                self.tile = (w, int(t.get("height", w)))
                break

    def capped(self):
        return ((self.max_width and self.max_width < self.width)
                or (self.max_height and self.max_height < self.height)
                or (self.max_area and self.max_area < self.width * self.height))

    def full_url(self):
        return f"{self.id}/full/{'max' if self.version == 3 else 'full'}/0/default.jpg"

    def limit_side(self):
        """Largest square region the declared limits allow, or None when none are declared."""
        sides = [int(v) for v in (self.max_width, self.max_height) if v]
        if self.max_area:
            sides.append(int(self.max_area ** 0.5))
        return min(sides) if sides else None

    def tile_size(self):
        """The server's own tile, or a small square within its limits."""
        if self.tile:
            return self.tile
        n = min(DEFAULT_CHUNK, self.limit_side() or DEFAULT_CHUNK)
        return (n, n)


def load_json(body, url):
    try:
        return json.loads(body)
    except (ValueError, UnicodeDecodeError):
        raise FetchError(f"{url}: not JSON") from None


def describe_unusable(status, headers, body):
    ctype = (headers.get("Content-Type") or "").lower() if headers else ""
    if not body:
        return f"empty response (HTTP {status}), probably a bot challenge"
    if "html" in ctype or body.lstrip()[:15].lower().startswith((b"<!doctype", b"<html")):
        text = body[:4000].decode("utf-8", "replace").lower()
        if any(w in text for w in ("just a moment", "challenge", "captcha", "cf-chl", "verify you are")):
            return f"a bot challenge page (HTTP {status})"
        if any(w in text for w in ("sign in", "log in", "login")):
            return f"a login page (HTTP {status})"
        return f"an HTML page (HTTP {status}), not a manifest or image"
    return f"content of type {ctype or 'unknown'} (HTTP {status}), not a manifest or image"


def get_info(http, base, server_retries=None):
    _, _, body = http.get(f"{base}/info.json", server_retries=server_retries)
    doc = load_json(body, f"{base}/info.json")
    if not is_image_info(doc):
        raise FetchError(f"{base}/info.json is not a IIIF image description")
    info = ImageInfo(doc)
    if not info.id:
        info.id = base
    return info


def page_from_info(info, label, image):
    return {"label": label, "plate": "", "image": image, "width": info.width,
            "height": info.height, "service": info.id}


# ---- labels and plate numbers

PLATE_LABEL = re.compile(
    r"\b(?:plates?|pl|sheets?|maps?|blatt|tafel)\b\.?\s*(?:no\.?\s*|#\s*)?"
    r"(\d+[a-z]?|[ivxlc]+)\b", re.I)
INDEX_LABEL = re.compile(r"\b(?:index|key\s*map|key)\b", re.I)
ROMAN = re.compile(r"^c{0,3}(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})$", re.I)


def roman_value(s):
    vals = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}
    s = s.lower()
    total = 0
    for a, b in zip(s, s[1:] + " "):
        v = vals[a]
        total += -v if b != " " and vals[b] > v else v
    return total


def flatten_label(label):
    """Plain text of a IIIF label: string, list, {"@value"} or a v3 language map."""
    if label is None:
        return ""
    if isinstance(label, str):
        return label.strip()
    if isinstance(label, list):
        return flatten_label(label[0]) if label else ""
    if isinstance(label, dict):
        if "@value" in label:
            return flatten_label(label["@value"])
        for key in ("en", "none", *label):
            if key in label:
                return flatten_label(label[key])
    return str(label)


def plate_from_label(label):
    """Plate number ("13", "12A"), INDEX, or "" for a page label."""
    if INDEX_LABEL.search(label):
        return INDEX
    m = PLATE_LABEL.search(label)
    if not m:
        return ""
    v = m.group(1)
    if v.isdigit() or v[:-1].isdigit():
        return v[:-1] + v[-1].upper() if not v.isdigit() else str(int(v))
    if ROMAN.match(v) and v:
        return str(roman_value(v))
    return ""


# ---- manifests


def service_id(service):
    if isinstance(service, list):
        for s in service:
            sid = service_id(s)
            if sid:
                return sid
        return ""
    if isinstance(service, dict):
        t = str(service.get("type") or service.get("@type") or "")
        ctx = context_text(service)
        sid = service.get("id") or service.get("@id") or ""
        if t.startswith("ImageService") or "iiif.io/api/image" in ctx or service.get("profile"):
            return str(sid).rstrip("/")
    return ""


def canvas_pages(doc):
    """(label, image url, service id, width, height) per canvas, v2 or v3."""
    if "items" in doc and not doc.get("sequences"):
        canvases = doc["items"]
        for c in canvases:
            body = {}
            for page in c.get("items", []):
                for anno in page.get("items", []):
                    b = anno.get("body") or {}
                    if isinstance(b, list):
                        b = b[0] if b else {}
                    if b.get("choice") or b.get("type") == "Choice":
                        b = (b.get("items") or [{}])[0]
                    body = b
                    break
                if body:
                    break
            yield (flatten_label(c.get("label")), str(body.get("id", "")), service_id(body.get("service")),
                   body.get("width") or c.get("width"), body.get("height") or c.get("height"))
    else:
        seqs = doc.get("sequences") or [{}]
        for c in seqs[0].get("canvases", []):
            images = c.get("images") or [{}]
            res = images[0].get("resource") or {}
            yield (flatten_label(c.get("label")), str(res.get("@id", "")), service_id(res.get("service")),
                   res.get("width") or c.get("width"), res.get("height") or c.get("height"))


def manifest_pages(doc):
    pages = []
    for label, image, service, w, h in canvas_pages(doc):
        if not image and not service:
            continue
        pages.append({"label": label, "plate": "", "image": image, "width": w or "",
                      "height": h or "", "service": service})
    if not pages:
        raise FetchError("the manifest has no canvases with images")
    return pages


# ---- sources


def parse_range(spec):
    m = re.fullmatch(r"\s*(\d+)\s*-\s*(\d+)\s*", spec or "")
    if not m or int(m.group(1)) > int(m.group(2)):
        raise FetchError(f"--range: expected A-B with A <= B, got {spec!r}")
    return int(m.group(1)), int(m.group(2))


PLACEHOLDER = re.compile(r"\{n(?::([^}]*))?\}")


def fill(template, n):
    """Put n into each {n} or {n:04d} of a URL template."""
    try:
        return PLACEHOLDER.sub(lambda m: format(n, m.group(1) or ""), template)
    except ValueError as e:
        raise FetchError(f"URL template {template!r}: {e}") from None


def probe(http, template, n):
    """(page, None) for id n of a template, or (None, reason) when it is missing."""
    url = fill(template, n)
    base = image_base(url) or url.rstrip("/")
    try:
        info = get_info(http, base, server_retries=PROBE_SERVER_RETRIES)
    except HttpError as e:
        return None, f"HTTP {e.status}"
    except FetchError as e:
        return None, str(e)
    return page_from_info(info, str(n), url), None


def number_page(page, n, plate_offset):
    if plate_offset is not None and n - plate_offset >= 1:
        page["plate"] = str(n - plate_offset)
    return page


def resolve_range(http, template, spec, plate_offset=None):
    lo, hi = parse_range(spec)
    pages, missing = [], []
    for n in range(lo, hi + 1):
        page, why = probe(http, template, n)
        if page:
            pages.append(number_page(page, n, plate_offset))
        else:
            missing.append((n, why))
    return pages, missing


def resolve_open_range(http, template, plate_offset=None, start=1):
    """Pages from start until LOC_MISSING_RUN ids in a row are missing."""
    pages, missing, run = [], [], []
    for n in range(start, start + LOC_MAX_PAGES):
        page, why = probe(http, template, n)
        if page:
            missing += run
            run = []
            pages.append(number_page(page, n, plate_offset))
        else:
            run.append((n, why))
            if len(run) >= LOC_MISSING_RUN:
                break
    return pages, missing


# ---- Library of Congress


def loc_service(cls, item):
    """tile.loc.gov service id for a www.loc.gov resource id such as g3764sm.gla00253."""
    m = re.fullmatch(r"g(\d{4})[a-z0-9]*", cls.lower())
    if not m:
        raise FetchError(f"cannot work out the image link for Library of Congress resource {cls}.{item}: "
                         "only map resources (ids starting g and four digits) are known. "
                         "Copy an image link from the viewer's download menu instead.")
    d = m.group(1)
    return f"{LOC_IIIF}service:gmd:gmd{d[:3]}m:g{d}m:{cls.lower()}:{item.lower()}"


def loc_sp(query):
    m = re.search(r"(?:^|&)sp=(\d+)", query or "")
    return int(m.group(1)) if m else None


def resolve_loc(http, source, range_spec=None, plate_offset=None):
    """Pages for a www.loc.gov resource page, read from tile.loc.gov, never from www.loc.gov."""
    m = LOC_RESOURCE.match(source)
    service = loc_service(m.group("cls"), m.group("item"))
    n = loc_sp(m.group("query")) or 1
    tried = []
    for form in LOC_PAGE_FORMS:
        template = f"{service}:{form}/info.json"
        page, why = probe(http, template, n)
        if page:
            break
        tried.append(f"{fill(template, n)} ({why})")
    else:
        raise FetchError(
            f"{source} is a Library of Congress page, which does not answer scripts, and its images are "
            f"not at the usual address: tried {'; '.join(tried)}. Copy an image link for one page from "
            "the viewer's download menu (it starts https://tile.loc.gov/) and give that, or a template "
            "made from it, with --range. See references/sources.md.")
    print(f"Library of Congress resource {m.group('cls')}.{m.group('item')}: images at {template}")
    if range_spec:
        return resolve_range(http, template, range_spec, plate_offset)
    return resolve_open_range(http, template, plate_offset)


def resolve_source(http, source, range_spec=None, plate_offset=None):
    """Pages (dicts) and missing ids [(n, reason)] for a source."""
    if LOC_RESOURCE.match(source):
        return resolve_loc(http, source, range_spec, plate_offset)
    if PLACEHOLDER.search(source):
        if not range_spec:
            raise FetchError("a URL template with {n} needs --range A-B")
        return resolve_range(http, source, range_spec, plate_offset)
    if range_spec:
        raise FetchError("--range needs a URL template containing {n}")
    base = image_base(source)
    if base:
        info = get_info(http, base)
        return [page_from_info(info, "", source)], []
    try:
        status, headers, body = http.get(source)
    except HttpError as e:
        raise FetchError(f"{source} answered HTTP {e.status}: not a manifest or image. {SOURCE_FORMS}") from None
    ctype = (headers.get("Content-Type") or "").lower()
    if status == 200 and ctype.startswith("image/"):
        info = get_info(http, source.rstrip("/"))
        return [page_from_info(info, "", source)], []
    try:
        doc = json.loads(body) if body and status == 200 else None
    except (ValueError, UnicodeDecodeError):
        doc = None
    if not isinstance(doc, dict):
        raise FetchError(f"{source} gave {describe_unusable(status, headers, body)}. {SOURCE_FORMS}")
    if is_manifest(doc):
        return manifest_pages(doc), []
    if is_image_info(doc):
        info = ImageInfo(doc)
        info.id = info.id or source.rstrip("/")
        return [page_from_info(info, "", source)], []
    raise FetchError(f"{source} is JSON but not a IIIF manifest or image description. {SOURCE_FORMS}")


# ---------------------------------------------------------------- pages.csv


def project_dir(args):
    return Path(args.project).expanduser() if args.project else Path.cwd()


def write_pages(path, pages):
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        for i, p in enumerate(pages, 1):
            w.writerow({**p, "order": i})


def read_pages(path):
    if not path.exists():
        raise FetchError(f"{path} not found: run list first")
    rows = []
    with path.open(newline="") as f:
        lines = (line for line in f if not line.lstrip().startswith("#"))
        reader = csv.DictReader(lines)
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise FetchError(f"{path.name}: missing columns {', '.join(missing)}")
        for row in reader:
            row = {k: (v or "").strip() for k, v in row.items() if k}
            if not row.get("image") and not row.get("service"):
                raise FetchError(f"{path.name}: page {row.get('order')} has no image or service")
            row["plate"] = row["plate"].strip()
            if row["plate"].lower() == INDEX:
                row["plate"] = INDEX
            rows.append(row)
    return rows


def plate_key(plate):
    m = re.match(r"(\d+)(.*)", plate)
    return (int(m.group(1)), m.group(2)) if m else (10 ** 9, plate)


def plate_number(plate):
    """Integer part of a plate value, or None for INDEX or blanks."""
    m = re.match(r"(\d+)", plate or "")
    return int(m.group(1)) if m else None


def format_plates(plates):
    """Compact range string of integer plates."""
    plates = sorted(set(plates))
    out, i = [], 0
    while i < len(plates):
        j = i
        while j + 1 < len(plates) and plates[j + 1] == plates[j] + 1:
            j += 1
        out.append(str(plates[i]) if i == j else f"{plates[i]}-{plates[j]}")
        i = j + 1
    return ",".join(out)


def parse_plates(spec):
    out = set()
    for part in spec.replace(" ", "").split(","):
        if not part:
            continue
        try:
            if "-" in part:
                lo, hi = (int(v) for v in part.split("-", 1))
                out.update(range(lo, hi + 1))
            else:
                out.add(int(part))
        except ValueError:
            raise FetchError(f"--plates: expected a range like 1-16 or 3,5,7-9, got {spec!r}") from None
    return out


# ---------------------------------------------------------------- list


def cmd_list(args):
    project = project_dir(args)
    out = project / PAGES_NAME
    if out.exists() and not args.force:
        raise FetchError(f"{out} already exists; it is left unchanged. "
                         f"Run list again with --force to replace it (your edits to it are lost).")
    http = Http(delay=args.delay, retries=args.retries, backoff=args.backoff)
    pages, missing = resolve_source(http, args.source, args.range, args.plate_offset)
    for p in pages:
        if not p["plate"]:
            p["plate"] = plate_from_label(p["label"])
    if not pages:
        raise FetchError("no pages found" + (f"; missing: {', '.join(str(n) for n, _ in missing)}"
                                              if missing else ""))
    project.mkdir(parents=True, exist_ok=True)
    write_pages(out, pages)

    print(f"{'order':>5}  {'plate':>6}  {'size':>11}  label")
    for i, p in enumerate(pages, 1):
        size = f"{p['width']}x{p['height']}" if p["width"] else "?"
        print(f"{i:>5}  {p['plate'] or '-':>6}  {size:>11}  {p['label']}")
    print(f"wrote {out} ({len(pages)} pages)")
    for n, why in missing:
        print(f"missing: {n} ({why})")
    numbered = [p["plate"] for p in pages if p["plate"] and p["plate"] != INDEX]
    ints = [plate_number(v) for v in numbered]
    if not numbered:
        print("warning: no page label gives a plate number. Fill in the plate column of "
              f"{PAGES_NAME} (and 'index' for the index map) before running fetch.")
    else:
        print(f"plates: {format_plates(ints)}" + (" plus index map" if any(p["plate"] == INDEX for p in pages)
                                                  else ""))
        odd = [v for v in numbered if not v.isdigit()]
        if odd:
            print(f"warning: plates with letter suffixes ({', '.join(odd)}): atlas-stitch numbers "
                  "plates with integers, so give these their own numbers or a [plate.N] scan entry.")
    unlabelled = sum(1 for p in pages if not p["plate"])
    if numbered and unlabelled:
        print(f"note: {unlabelled} page(s) have no plate number and are skipped by fetch unless --all.")
    print(f"Check {PAGES_NAME} against the index map, then run fetch.")
    return 0


# ---------------------------------------------------------------- fetch


def target_name(page):
    if page["plate"] == INDEX:
        return "index.jpg"
    if page["plate"]:
        return f"plate-{page['plate']}.jpg"
    return f"page-{page['order']}.jpg"


def select_pages(pages, plates_spec, include_all):
    wanted = parse_plates(plates_spec) if plates_spec else None
    chosen = []
    for p in pages:
        if p["plate"] == INDEX:
            chosen.append(p)
        elif p["plate"]:
            if wanted is None or plate_number(p["plate"]) in wanted:
                chosen.append(p)
        elif include_all:
            chosen.append(p)
    absent = []
    if wanted is not None:
        have = {plate_number(p["plate"]) for p in pages if p["plate"] and p["plate"] != INDEX}
        absent = sorted(wanted - have)
    by_name = {}
    for p in chosen:
        by_name.setdefault(target_name(p), []).append(p)
    dups = {k: v for k, v in by_name.items() if len(v) > 1}
    if dups:
        lines = [f"  plate {v[0]['plate']}: " + ", ".join(f"page {p['order']} ({p['label'] or 'no label'})"
                                                         for p in v) for v in dups.values()]
        raise FetchError(f"{PAGES_NAME} gives the same plate to more than one page; fix it before fetching:\n"
                         + "\n".join(lines))
    return chosen, absent


def decode(body):
    """Pillow image from bytes, fully loaded (catches truncation), or None."""
    try:
        img = Image.open(io.BytesIO(body))
        img.load()
        return img
    except (OSError, Image.DecompressionBombError, SyntaxError, ValueError):
        return None


def existing_size(path):
    try:
        with Image.open(path) as img:
            img.load()
            return img.size
    except (OSError, SyntaxError, ValueError):
        return None


def jpeg_bytes(img):
    buf = io.BytesIO()
    img.convert("RGB" if img.mode not in ("RGB", "L") else img.mode).save(buf, "JPEG", quality=JPEG_QUALITY)
    return buf.getvalue()


def scaled_size(width, height, max_size):
    """(w, h) with the long side at most max_size, keeping the aspect ratio."""
    if not max_size or max(width, height) <= max_size:
        return width, height
    s = max_size / max(width, height)
    return max(1, round(width * s)), max(1, round(height * s))


def assemble(http, info, tw, th):
    """The full-size image from regions of tw x th requested at full size."""
    canvas = Image.new("RGB", (info.width, info.height), "white")
    for y in range(0, info.height, th):
        for x in range(0, info.width, tw):
            w, h = min(tw, info.width - x), min(th, info.height - y)
            _, _, body = http.get(f"{info.id}/{x},{y},{w},{h}/{w},/0/default.jpg")
            part = decode(body)
            if part is None:
                raise FetchError(f"region {x},{y},{w},{h} is not a readable image")
            if part.size != (w, h):
                raise FetchError(f"region {x},{y},{w},{h} came back {part.size[0]}x{part.size[1]}")
            canvas.paste(part.convert("RGB"), (x, y))
    return canvas


def fetch_pieces(http, info, side):
    """Full-size image from regions of the largest size the server allows, else its tiles.

    side is the largest square region known to work: the size the server sent back
    for a capped full-image request, or its declared limit. None goes straight to tiles.
    """
    if side and side < max(info.width, info.height):
        n = -(-info.width // side) * -(-info.height // side)
        print(f"  using {n} regions of up to {side}x{side}")
        try:
            return assemble(http, info, side, side), "regions"
        except FetchError as e:
            print(f"  regions failed ({e}); using tiles")
    tw, th = info.tile_size()
    print(f"  using {-(-info.width // tw) * -(-info.height // th)} tiles of {tw}x{th}")
    return assemble(http, info, tw, th), "tiles"


def fit(img, size):
    """img resized to exactly size (servers round best-fit sizes either way)."""
    return img if img.size == size else img.convert("RGB").resize(size, Image.Resampling.LANCZOS)


def download_page(http, page, max_size=None):
    """JPEG bytes for a page (full size, or at most max_size on the long side), how, width, height."""
    if not page["service"]:
        _, _, body = http.get(page["image"])
        img = decode(body)
        if img is None:
            raise FetchError("not a readable image")
        if page["width"] and page["height"] and img.size != (int(page["width"]), int(page["height"])):
            raise FetchError(f"image is {img.size[0]}x{img.size[1]}, expected {page['width']}x{page['height']} "
                             "(no image service for a tile fallback)")
        target = scaled_size(*img.size, max_size)
        if target == img.size:
            return (body if img.format == "JPEG" else jpeg_bytes(img)), "image", *img.size
        return jpeg_bytes(fit(img, target)), "image, resized", *target

    info = get_info(http, page["service"])
    full = (info.width, info.height)
    target = scaled_size(*full, max_size)
    side = info.limit_side()
    if not info.capped() or (target != full and max(target) <= (side or max(target))):
        url = info.full_url() if target == full else f"{info.id}/full/!{max(target)},{max(target)}/0/default.jpg"
        try:
            _, _, body = http.get(url)
            img = decode(body)
            if img is not None and img.size == target:
                return (body if img.format == "JPEG" else jpeg_bytes(img)), "full image", *target
            if img is not None and target != full and all(abs(a - b) <= 1 for a, b in zip(img.size, target)):
                return jpeg_bytes(fit(img, target)), "full image, resized", *target
            got = "unreadable" if img is None else f"{img.size[0]}x{img.size[1]}"
            print(f"  image came back {got}, expected {target[0]}x{target[1]}")
            if img is not None and max(img.size) < max(target):
                side = max(img.size)        # what the server will send in one piece
        except FetchError as e:
            print(f"  image request failed ({e})")
    else:
        print(f"  server caps image size below {info.width}x{info.height}")
    canvas, how = fetch_pieces(http, info, side)
    if target != full:
        return jpeg_bytes(fit(canvas, target)), f"{how}, resized", *target
    return jpeg_bytes(canvas), how, *target


def scans_report(project, scans, fetched):
    """Whether atlas.toml's [scans] finds the fetched plates; print settings if not."""
    plates = {plate_number(p["plate"]): scans / target_name(p) for p in fetched
              if p["plate"] and p["plate"] != INDEX and p["plate"].isdigit()}
    rel = os.path.relpath(scans, project) if scans.is_relative_to(project) else str(scans)
    block = f'[scans]\ndir = "{rel}"\npattern = "plate-{{n}}.jpg"\noffset = 0'
    toml = project / "atlas.toml"
    if not plates:
        return
    if not toml.exists():
        print(f"No atlas.toml here. For atlas-stitch, use:\n\n{block}\n")
        return
    try:
        cfg = tomllib.loads(toml.read_text())
    except tomllib.TOMLDecodeError as e:
        print(f"atlas.toml could not be read ({e}). For these scans, use:\n\n{block}\n")
        return
    sc = cfg.get("scans", {}) if isinstance(cfg.get("scans", {}), dict) else {}
    sdir = Path(str(sc.get("dir", "scans"))).expanduser()
    sdir = sdir if sdir.is_absolute() else project / sdir
    pattern, offset = sc.get("pattern"), sc.get("offset", 0)
    overrides = cfg.get("plate", {}) if isinstance(cfg.get("plate", {}), dict) else {}
    wrong = []
    for n, path in sorted(plates.items()):
        explicit = (overrides.get(str(n)) or {}).get("scan") if isinstance(overrides.get(str(n)), dict) else None
        try:
            name = explicit or (pattern.format(n=n + int(offset)) if pattern else None)
        except (KeyError, IndexError, ValueError, TypeError):
            name = None
        if not name or (sdir / name).resolve() != path.resolve():
            wrong.append(n)
    if not wrong:
        print(f"atlas.toml [scans] finds every fetched plate ({format_plates(plates)}).")
    else:
        print(f"atlas.toml [scans] does not find plate(s) {format_plates(wrong)} as downloaded; "
              f"atlas.toml is left unchanged. To use these scans, set:\n\n{block}\n")


def cmd_fetch(args):
    project = project_dir(args)
    pages = read_pages(project / PAGES_NAME)
    chosen, absent = select_pages(pages, args.plates, args.all)
    if not chosen:
        raise FetchError(f"nothing to fetch: no page in {PAGES_NAME} has a plate number"
                         + ("" if args.all else " (fill in the plate column, or use --all)"))
    scans = Path(args.scans).expanduser() if args.scans else project / "scans"
    if not scans.is_absolute():
        scans = project / scans
    scans.mkdir(parents=True, exist_ok=True)
    http = Http(delay=args.delay, retries=args.retries, backoff=args.backoff)

    done, skipped, failed = [], [], []
    for p in sorted(chosen, key=lambda p: (p["plate"] != INDEX, plate_key(p["plate"]) if p["plate"] else
                                           (10 ** 9, ""), int(p["order"] or 0))):
        name = target_name(p)
        dest = scans / name
        part = dest.with_name(dest.name + ".part")
        if part.exists():
            part.unlink()
        expect = (scaled_size(int(p["width"]), int(p["height"]), args.max_size)
                  if p["width"] and p["height"] else None)
        if dest.exists():
            size = existing_size(dest)
            if size and (expect is None or size == expect) and (expect or not args.max_size
                                                                  or max(size) <= args.max_size):
                skipped.append(p)
                print(f"have {name}")
                continue
            got = "unreadable" if size is None else f"{size[0]}x{size[1]}"
            print(f"{name} is incomplete ({got}{f', expected {expect[0]}x{expect[1]}' if expect else ''}); "
                  "fetching again")
        print(f"fetching {name} (page {p['order']}{', ' + p['label'] if p['label'] else ''})")
        try:
            data, how, w, h = download_page(http, p, args.max_size)
            part.write_bytes(data)
            size = existing_size(part)
            if size != (w, h):
                raise FetchError(f"saved file is {size}, expected {w}x{h}")
            os.replace(part, dest)
            done.append(p)
            print(f"  saved {w}x{h} ({how})")
        except FetchError as e:
            if part.exists():
                part.unlink()
            failed.append((p, str(e)))
            print(f"  failed: {e}")

    print(f"\n{len(done)} downloaded, {len(skipped)} skipped (already complete), {len(failed)} failed")
    for p, why in failed:
        print(f"  failed: plate {p['plate'] or '-'} (page {p['order']}, {p['label'] or 'no label'}): {why}")
    if absent:
        print(f"not in {PAGES_NAME}: plate(s) {format_plates(absent)}")
    scans_report(project, scans, done + skipped)
    return 1 if failed else 0


# ---------------------------------------------------------------- CLI


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--project", help="project directory (default: current directory)")
    common.add_argument("--delay", type=float, default=1.0,
                        help="seconds to wait after each request (default 1; keep it unless told otherwise)")
    common.add_argument("--retries", type=int, default=5, help="retries for 429, 5xx and network errors (default 5)")
    common.add_argument("--backoff", type=float, default=2.0,
                        help="first retry wait in seconds, doubled each retry (default 2)")
    ap = argparse.ArgumentParser(prog="atlas_fetch.py", description=__doc__.split("\n\n")[0],
                                 epilog="See the skill's references/ for sources and troubleshooting.")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="command")

    s = sub.add_parser("list", parents=[common], help="resolve a source into pages.csv")
    s.add_argument("source", help="IIIF manifest URL, IIIF image URL, URL template with {n} or {n:04d}, "
                                  "or a www.loc.gov/resource/ page")
    s.add_argument("--range", help="A-B: numbers to put in a {n} template, inclusive "
                                   "(for a loc.gov page: the image ids to list)")
    s.add_argument("--plate-offset", type=int,
                   help="with --range or a loc.gov page: plate number is n minus this "
                        "(e.g. plate N is drs:<6592070+N>)")
    s.add_argument("--force", action="store_true", help="replace an existing pages.csv")

    s = sub.add_parser("fetch", parents=[common], help="download the plates in pages.csv into scans/")
    s.add_argument("--plates", help="plates to fetch, e.g. 1-16 or 3,5,7-9 (default: every numbered plate)")
    s.add_argument("--all", action="store_true", help="also fetch pages with no plate number, as page-N.jpg")
    s.add_argument("--scans", help="scans directory, relative to the project (default scans)")
    s.add_argument("--max-size", type=int, metavar="PX",
                   help="save at most PX on the long side (default: full resolution); "
                        "e.g. 5000 for Harvard's standard download size")
    return ap


COMMANDS = {"list": cmd_list, "fetch": cmd_fetch}


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return COMMANDS[args.cmd](args)
    except FetchError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
