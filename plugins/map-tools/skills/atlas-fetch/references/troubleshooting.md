# Troubleshooting

## `list` says the URL is not a manifest or image

The server answered with an HTML page, a login page, an empty response or a
bot challenge. This is common for catalog and item pages. Do not try again
with browser headers or other tricks. Find the item's manifest or an image
link ([sources.md](sources.md)), or ask the user to copy one from the
library's viewer.

## HTTP 403 or 401 for a page

The server refuses that image. It may be restricted to on-site or signed-in
users. `fetch` does not retry it and goes on to the other pages. Report the
failed plates. Do not work around the restriction.

## HTTP 429, 5xx, timeouts

These are retried automatically (5 times, waits doubling from 2 s, or the
server's `Retry-After` when longer). While `list` checks ids in a range it
retries a 5xx only once and then reports the id as missing, because some
servers (tile.loc.gov) answer 500 or 503 for ids that do not exist. A
missing id inside the atlas may then be a server hiccup: list again later. If a run still fails, wait and run
`fetch` again: complete scans are kept. Do not lower `--delay` to go faster.

## "image came back smaller", "using regions" or "using tiles"

The server will not send the whole image in one request. Either its
`info.json` sets `maxWidth`, `maxHeight` or `maxArea`, or it quietly answers
with a smaller image: Harvard sends at most 5000 px on the long side, so a
10529 x 7078 Boston plate comes back 5000 x 3361. `fetch` then builds the
image from regions as large as the server sends (6 requests for that plate),
and from the server's 512-pixel tiles only if regions fail (about 300
requests, several minutes per plate at the default delay). The result is JPEG
re-encoded at quality 95. If full resolution is not needed, `--max-size 5000`
gets each plate in one request.

## Which size to fetch

Full resolution keeps every detail the library scanned. Harvard's standard
download, which the Cambridge example and its `download.sh` use, is 5000 px
on the long side, about half that scale. `atlas-stitch`'s pixel-valued
settings (`content.close_px`, `page.frame_margin`, `page.book_edge_inset`) were tuned at 5000 px,
so full-resolution scans may need them roughly doubled, and renders take four
times the memory. Fetch every plate of an atlas at the same size. Switching
sizes later re-downloads every plate, and control points read on one size do
not fit the other.

## Plate numbers wrong or missing

- No labels (id ranges, "Seq. 41"): fill in the `plate` column of `pages.csv`,
  and write `index` for the index map. With a range where plate N is id
  K + N, list again with `--plate-offset K --force`.
- Scans out of order or misread labels: correct the `plate` column. Look at
  a downscaled copy of a page to read its plate number when unsure.
- Two pages with one plate number: `fetch` refuses to run and names both.
  Usually one is a duplicate scan or an inset. Clear or change one.
- Letter suffixes ("12A"): saved as `plate-12A.jpg`. Give the plate an
  integer number for `atlas-stitch`, or point a `[plate.N] scan` entry at it.

## Gaps in a range

`list` names each id whose `info.json` gave 404 or another error and lists
the rest. A gap may be a missing scan or an id that belongs to another item.
Check it against the index map before going on.

## A scan looks incomplete

`fetch` keeps a file under its final name only when it decodes at the size
the server reports. A rerun downloads any scan that is missing, unreadable
or the wrong size, and removes leftover `.part` files.

## `atlas.toml` does not find the scans

`fetch` never edits `atlas.toml`. When its `[scans]` table points elsewhere
(for example `pattern = "drs-{n}.jpg"`), `fetch` prints the settings that
match the downloaded files: `dir = "scans"`, `pattern = "plate-{n}.jpg"`,
`offset = 0`. Change the table to those, or move the files.
