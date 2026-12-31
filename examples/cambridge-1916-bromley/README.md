# Example: Cambridge, 1916 Bromley atlas, plates 1-16

*Atlas of the City of Cambridge, Massachusetts* (G. W. and W. S. Bromley,
1916), plates 1-16: East Cambridge, Kendall Square, Cambridgeport, Central
Square and Wellington-Harrington. The scans are Harvard Library images
drs:6592070 (the index map) to drs:6592086. Plate N is `drs-<6592070+N>.jpg`.

This project was stitched by hand-reading control features, and it is the
source of the skill's method and pitfalls. Its files:

| File | What it is |
|---|---|
| `atlas.toml` | plates, anchor 13, scan pattern, Bromley colour thresholds, adjacency from the index map, Cambridge Field override |
| `control_points.csv` | 58 shared features (mostly intersections, 3 hydrant symbols); 5 dropped intersections are kept as comments with the reason |
| `control_lines.csv` | 2 street lines measured across the street |
| `transforms.json`, `corrections.json` | the fit those files give: identical to the original family-tree stitch |
| `download.sh` | fetches the 17 scans (about 50 MB) into `scans/`; scans are not committed |

## Download with atlas-fetch

`download.sh` keeps this example's original `drs-N.jpg` names, which its
`atlas.toml` uses. Its scans are Harvard's standard 5000 px downloads (for
example plate 13 is 5000 x 3376); the full scans are about 10500 px wide. The
same plates can be fetched with the `atlas-fetch` skill into a new project
instead, named `plate-N.jpg` (the `atlas-stitch init` default). `--max-size
5000` gives the scale this example's control points were read at:

```bash
F=plugins/map-tools/skills/atlas-fetch/scripts/atlas_fetch.py
uv run $F list "https://mps.lib.harvard.edu/assets/images/drs:{n}/info.json" \
  --range 6592070-6592086 --plate-offset 6592070 --project cambridge
# mark the first row (drs:6592070) as the index map: plate = index
uv run $F fetch --plates 1-16 --max-size 5000 --project cambridge
```

## Reproduce the mosaic

From the repository root (`S` is just shorthand for the script path):

```bash
S=plugins/map-tools/skills/atlas-stitch/scripts/atlas_stitch.py
examples/cambridge-1916-bromley/download.sh
uv run $S validate --project examples/cambridge-1916-bromley
uv run $S solve --project examples/cambridge-1916-bromley
uv run $S render --project examples/cambridge-1916-bromley --scale 0.1 --labels --out preview.jpg
uv run $S render --project examples/cambridge-1916-bromley
```

`validate` reports 0 errors and 5 warnings: `inman_broadway` is recorded on
plate 15 only, and four seams on the index map (1-2, 3-6, 4-16, 7-9) have no
feature of their own. They are held in place through the neighbouring plates.

`solve` gives a global-fit rms of 17.3 px (max 34.6 px over 69 pairs) and a
worst disagreement of 3.6 px after local corrections. Plate 1 is flagged with
scale 0.94: its scan shows the map about 6 percent larger than plate 13's.
The original stitch kept that fit; it is the kind of flag to check in `panels`
on the plate's seams before treating it as an error.

The preview renders in about 4 s. The default render (scale 0.5,
`Cambridge-1916-plates-1-16.jpg`, 9556 x 6816) takes about 7 s and 1.6 GB of
memory on a laptop.

## Seam checks

Seams checked against the original mosaic, each centred on a feature shared by
the plates that meet there (positions in the mosaic frame, plate 13 pixels):

```bash
# Hampshire / Plymouth / Windsor: plates 8, 9 and 13 (hydrant_plymouth)
uv run $S seam-composite 2896 3144 --half 500 --zoom 0.8 --project examples/cambridge-1916-bromley
# Lafayette Square: plates 6, 7 and 8 (hydrant_lafayette)
uv run $S seam-composite 1151 6120 --half 500 --zoom 0.8 --project examples/cambridge-1916-bromley
# Central Square: plates 8 and 15 (central_sq)
uv run $S seam-composite -425 5162 --half 500 --zoom 0.8 --project examples/cambridge-1916-bromley
```

In all three, the streets run straight across the red seam lines, matching the
original family-tree mosaic.

To read a seam in detail, for example the Windsor Street line between plates 8
and 9:

```bash
uv run $S panels 2900 3200 8 9 13 --half 80 --zoom 3 --grid 10 --project examples/cambridge-1916-bromley
uv run $S profile 2784 3450 8 9 --half 120 --project examples/cambridge-1916-bromley
```

## Regression test

`tests/test_cambridge_example.py` re-solves a copy of this project and checks
that the transforms and corrections match the committed ones, and that every
feature agrees within 5 px after corrections. It runs only when `scans/` holds
the downloaded plates.
