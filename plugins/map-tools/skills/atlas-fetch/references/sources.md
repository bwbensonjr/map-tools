# Finding a source

`list` accepts three kinds of source. It decides which by the URL's form and
the server's answer, not by the host, so any IIIF collection works.

| Source | Looks like | Gives |
|---|---|---|
| IIIF Presentation manifest (v2 or v3) | `.../manifest.json`, `.../manifests/<id>` | every page of the item, in order, with labels |
| IIIF image | `<base>/info.json`, `<base>`, or `<base>/full/full/0/default.jpg` | one page |
| URL template and range | a IIIF image URL with `{n}` (or `{n:04d}`) for the id, plus `--range A-B` | one page per id; no labels |

**Prefer a manifest:** it lists exactly the item's pages and usually labels
them with plate numbers. Use a range when only image links are known. Its
pages have no labels, so plate numbers come from `--plate-offset` or from
filling in `pages.csv`.

If a URL answers with an HTML page, an empty response or a challenge, `list`
stops and says so. Do not retry it with other headers. Find a manifest or
image link as below, or ask the user for one.

## Harvard Library (CURIOSity, HOLLIS, Harvard Library Viewer)

- **Catalog pages** (`curiosity.lib.harvard.edu/.../catalog/...`) answer
  scripts with an empty HTTP 202, a bot challenge. They cannot be read; do not
  try.
- **Manifest from the catalog record (try first):** the number after `44-`
  in a CURIOSity catalog link is the record id. Harvard's LibraryCloud API
  answers scripts:
  `https://api.lib.harvard.edu/v2/items.json?recordIdentifier=<record id>`.
  In its JSON, find the `url` whose note says it gives access to page images
  (`"@access":"raw object"`), such as `https://nrs.harvard.edu/urn-3:FHCL:9988221`.
  The manifest is then `https://mps.lib.harvard.edu/iiif/3/URN-3:FHCL:9988221`.
  For the 1912 Boston atlas (record 990046907720203941) this gives a v3
  manifest of the whole atlas. Its labels are only "(seq. N)", so plate
  numbers have to be filled in from the pages. Not every record has that link:
  the 1916 Cambridge record (990012143240203941) does not.
- **Manifest from the viewer:** in the item's Harvard Library Viewer, the
  viewer link has the form `https://iiif.lib.harvard.edu/manifests/view/drs:<id>$1i`.
  Remove `/view` and everything from `$` on to get the manifest:
  `https://iiif.lib.harvard.edu/manifests/drs:<id>` (some items use `ids:<id>`).
  The id there is the **item's** id, not a page's: a page id gives 404. Ask
  the user to copy the viewer link (or the IIIF manifest link the viewer
  offers) if neither the record nor a range works.
- **Image links:** a page's download link,
  `https://mps.lib.harvard.edu/assets/images/drs:<n>/full/full/0/default.jpg?download=true`,
  is a IIIF image. `list` reads its `info.json` and never downloads the full
  image to list it.
- **Ranges:** an atlas's pages usually have consecutive drs ids. Use a range
  with the image server's `info.json`:
  ```bash
  uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_fetch.py" list "https://mps.lib.harvard.edu/assets/images/drs:{n}/info.json" --range 6592068-6592105
  ```
  That is the whole 1916 Bromley Cambridge atlas: drs:6592070 is the index
  map, and plate N is drs:<6592070 + N>, so `--plate-offset 6592070` numbers
  the plates. For an atlas where only one example link is known (such as
  drs:45087175 in the 1912 Boston atlas), list a small range around it first,
  look at a downscaled page or two, and widen the range until it covers the
  plates the user wants. Ids past the item's end belong to other items:
  watch for a change in page size.

## Library of Congress (loc.gov)

- **Item and resource pages** (`www.loc.gov/item/...`,
  `www.loc.gov/resource/...`), including their `manifest.json`, sit behind a
  challenge for scripts, and sometimes answer "server overloaded" in a browser too.
- **Image server:** `tile.loc.gov` answers directly. An image's IIIF id is
  built from the resource id in the page link: `g3764sm.gla00253` becomes
  `service:gmd:gmd376m:g3764m:g3764sm:gla00253`, followed by `:` and the page
  name. (`gmd` plus the first three digits and `m`; `g`, the four digits and
  `m`; then the two parts of the resource id.)
- **Give `list` the resource link itself.** It never reads the www.loc.gov
  page. It builds the image id, checks the page named in `?sp=N` (or page 1),
  prints the template it found and lists pages from 1 until three ids in a
  row are missing (or only `--range A-B`):
  ```bash
  uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_fetch.py" list "https://www.loc.gov/resource/g3764sm.gla00253/?sp=4" --plate-offset 5
  ```
  This works for atlases whose page names are `ca000001`, `ca000002`, ...,
  where the number is the viewer's `sp` number: land ownership atlases (ids
  starting `gla`), at least. If `list` says the images are
  not at the usual address, ask the user for one page's image link from the
  viewer's download menu and use a template made from it.
- **Sanborn sheets** are named differently: a sheet's image link looks like
  `https://tile.loc.gov/image-services/iiif/service:gmd:gmd376m:g3764m:g3764bm:g03693190901:03693_01_1909-0011/full/pct:25/0/default.jpg`.
  The base is everything before `/full/`. They end in a zero-padded sheet
  number, so use `{n:04d}`:
  ```bash
  uv run "${CLAUDE_SKILL_DIR}/scripts/atlas_fetch.py" list "https://tile.loc.gov/image-services/iiif/service:gmd:gmd376m:g3764m:g3764bm:g03693190901:03693_01_1909-{n:04d}/info.json" --range 1-40
  ```
- **Plate numbers:** LoC pages have no labels, so set `--plate-offset`. The
  first pages are usually the cover, title, street index and index map, so
  plate 1 is rarely page 1. In the Somerville atlas above (gla00253), id 5 is the
  index map and plates 1-25 are ids 6-30 (offset 5); id 3 does not exist,
  and id 31, the back cover, comes out as plate 26: clear its `plate` cell.
  Look at a downscaled copy of the first few pages
  (`.../full/!800,800/0/default.jpg`) before trusting the offset, and write
  `index` in the index map's `plate` column.
- **Missing ids:** `tile.loc.gov` answers 404, and sometimes 500 or 503, for
  ids that do not exist. While listing, `list` retries a 5xx once and then
  reports the id as missing.

## Other IIIF collections

David Rumsey, the Boston Public Library (Digital Commonwealth), the NYPL,
university libraries and archive.org serve IIIF. Look for a "IIIF" link,
icon or manifest link on the item page, or in the viewer's share or download
menu. A manifest URL usually ends in `manifest` or `manifest.json`. Any image
URL ending `/full/<size>/0/default.jpg` is a IIIF image whose base is the
part before `/full/`.

If a collection offers no IIIF at all, this skill does not cover it. Tell
the user, and do not scrape its pages.
