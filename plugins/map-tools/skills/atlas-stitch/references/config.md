# atlas.toml reference

An atlas project is one directory:

```
my-atlas/
  atlas.toml            # this file
  control_points.csv    # shared features: point,plate,x,y
  control_lines.csv     # optional street lines: name,a,xa,ya,b,xb,yb,nx,ny
  transforms.json       # written by solve
  corrections.json      # written by solve
  debug/                # images written by the inspection commands
  .cache/               # per-plate geometry cache (safe to delete)
  .gitignore            # written by init: debug/ and .cache/
  scans/                # usually; any directory set by scans.dir
```

Pixel positions in the config are full-resolution **scan pixels of the plate
named**, not mosaic-frame positions. Unknown keys are reported by `validate`.

A **region** is either a rectangle `[x0, y0, x1, y1]` or a polygon: a list of
at least three `[x, y]` points, in order around the area. Use a polygon for
anything that follows a diagonal street or an irregular ward boundary,
instead of a staircase of rectangles.

## Example

```toml
plates = "1-16"
anchor = 13
adjacency = [[13, 14], [13, 12], [14, 15], [8, 9], [8, 13], [9, 13]]

[scans]
dir = "scans"
pattern = "drs-{n}.jpg"
offset = 6592070

[content]
rule = "colour"
min_saturation = 70
min_value = 120

[page]
frame_margin = [250, 250, 150, 150]
border = [170, 80, 230, 80]

[fit]
affine_weight = 1000
correction_radius = 300

[render]
scale = 0.5
out = "mosaic.jpg"

[plate.13]
add_content = [[3440, 1180, 4600, 2700]]   # Cambridge Field
```

## Top level

### `plates`
Required. The plates to stitch: a range string (`"1-16"`, `"1-5,7,9-12"`), a
single number, or a list of numbers. Every plate named anywhere else must be
listed here.

### `anchor`
Required. The plate whose pixel coordinates are the **mosaic frame**: its
transform is the identity, and every position given to `panels`,
`seam-composite`, `profile`, `pick` and `line` is in its pixels. Pick a plate
near the middle of the atlas so errors spread evenly.

### `adjacency`
Default `[]`. Plate pairs that share a seam, read from the atlas's index map,
for example `[[13, 14], [13, 12]]`. `validate` warns about every listed seam
that no control point or line joins, and the workflow checks every listed
seam in `seam-composite`.

## `[scans]`

### `scans.dir`
Default `"scans"`. Directory holding the scan images, relative to the project
directory or absolute. Scans are read in place, never copied.

### `scans.pattern`
Default none. File name of a plate's scan, with `{n}` replaced by the plate
number plus `scans.offset`. Python format specs work: `"plate-{n:03d}.tif"`.
Needed unless every plate has a `plate.N.scan`.

### `scans.offset`
Default `0`. Added to the plate number before it fills `{n}`. With
`pattern = "drs-{n}.jpg"` and `offset = 6592070`, plate 13 is
`drs-6592083.jpg`.

## `[content]`

Content is the part of a plate the plate maps itself. Each output pixel comes
from the plate whose content is nearest, so this rule decides the seams.

### `content.rule`
Default `"colour"` (`"color"` also accepted). `"colour"`: coloured fills
(buildings, parks, water) inside the frame, with streets between blocks
bridged and fully enclosed blank areas filled. Suits hand-coloured atlases
(Bromley, Sanborn, Hopkins). `"frame"`: the whole frame interior, whatever its
colours. Use it for uncoloured atlases.

### `content.min_saturation`
Default `70` (0-255, OpenCV HSV). A pixel must be at least this saturated to
count as a coloured fill. Lower it for faded colouring; raise it if yellowed
paper counts as content.

### `content.min_value`
Default `120` (0-255). A pixel must be at least this bright to count as a
coloured fill, which keeps dark ink and brown book edges out.

### `content.close_px`
Default `150` (scan px). Gap between coloured blocks that is bridged when
building the content region. It should exceed the widest street on the plates.

## `[frame]`

The printed frame (neat line) is found as the strongest row or column of dark,
unsaturated ink in a band near each page edge, inside the book edges.

### `frame.max_value`
Default `110` (0-255). Frame ink is darker than this.

### `frame.max_saturation`
Default `90` (0-255). Frame ink is less saturated than this, which rejects
brown book edges.

## `[page]`

The page mask is the part of a scan a plate may contribute: the frame grown
by `frame_margin`, kept `border` pixels from the image edges and
`book_edge_inset` pixels inside any brown book-edge band.

### `page.frame_margin`
Default `150` (scan px). How far past the frame the page mask reaches, since
map content can run past the frame. One number or `[left, top, right, bottom]`.

### `page.border`
Default `0` (scan px). Minimum distance of the page mask from the image
edges, for scans with dark backgrounds the book-edge detection misses. One
number or `[left, top, right, bottom]`.

### `page.book_edge_inset`
Default `30` (scan px). How far inside a detected brown book-edge band the
page mask stops.

## `[fit]`

### `fit.affine_weight`
Default `1000`. How strongly each plate's affine is pulled toward a
similarity (rotation, uniform scale, shift), in px per unit of shear or
stretch. The default absorbs mild page-curl stretch (anisotropy up to about
1.04). `0` fits a pure similarity. `solve --affine-weight` overrides it.

### `fit.correction_radius`
Default `300` (mosaic px; it was 600 before map-tools 0.3.0). Reach of each
local correction: the Gaussian radius of the displacement field that closes
residuals at control features. Smaller keeps corrections more local but bends
plates more sharply. Keep it no larger than the usual spacing between
neighbouring features on a plate: when features sit much closer together than
the radius, the corrections cannot pull them apart, and `solve` reports a
worst disagreement after corrections well above 5 px. The Cambridge, Boston
and Somerville stitches all settled on 300, on scans 5000 to 9000 px wide
with a few features per seam block. `validate` prints a note while the key is
not set.

### `fit.correction_ridge`
Default `0.02`. Regularisation of the correction fit. Larger values smooth
the field and leave a little more residual at each feature.

## `[render]`

### `render.scale`
Default `0.1`. Output size as a fraction of scan resolution. `render --scale`
overrides it. Use 0.1 for previews, 0.5 for working copies, 1.0 for the final.

### `render.quality`
Default `90`. JPEG quality of the rendered mosaic.

### `render.out`
Default `"mosaic.jpg"`. Output image, relative to the project directory. A
`.png` name writes PNG. A `.json` file of the same name records how mosaic-frame
positions map to output pixels.

### `render.outside_penalty`
Default `250` (mosaic px). Added to a plate's distance to its content outside
its frame, so titles, margins and frame lines give way to a neighbour's map.

### `render.label_resolution`
Default `0.05`. Resolution of the map that decides which plate supplies each
pixel, in label pixels per mosaic pixel (0.05 = one decision per 20 px).

## `[recolour]`

Mutes hand-coloured lines, such as red or pink ward and city boundaries, in
everything that is shown: panels, scan-panels, seam-composite and render.
Pixels in a hue range become grey or the plate's paper tone. The table is off
unless it is present, and `hue` is then required. It changes only what is
shown: content masks and seams still come from the original colours, so a
pink building fill keeps its place in the mosaic even where its colour is
muted. No copy of the scans is written. `--no-recolour` on the display
commands shows the original colours for comparison.

```toml
[recolour]                 # Hopkins 1874: pink boundaries and pink street tint
hue = [340, 15]
min_saturation = 90
to = "grey"

[recolour]                 # Bromley: red ward lines, but brick buildings are red too
hue = [345, 12]
min_saturation = 110
max_width = 14             # only lines up to 14 scan px wide; wider fills kept

[plate.3]
recolour = false           # this plate keeps its colours
```

Judge the result in seam-composite or a 0.5 render, not a 0.1 preview, and
start with a narrow hue range: open a `panels` window on a boundary line with
and without `--no-recolour`. A plate can replace the table with its own
(`[plate.N.recolour]`, the whole table, no keys inherited) or opt out with
`recolour = false`.

### `recolour.hue`
Required when `[recolour]` is present. `[from, to]` in degrees, 0-360 (red is
0, yellow 60, green 120, blue 240). The range wraps through 0 when `from` is
larger than `to`: `[340, 15]` covers pinks and reds.

### `recolour.min_saturation`
Default `80` (0-255, OpenCV HSV). Pixels at least this saturated are recoloured
fully.

### `recolour.soft`
Default `60`. Saturation ramp below `min_saturation`: a pixel `soft` below it is
left alone, and pixels between are recoloured in proportion. The ramp fades
a line's pale, anti-aliased fringe with it instead of leaving a pink halo.
Keep `min_saturation - soft` above the paper's saturation (about 30-50 on
yellowed paper).

### `recolour.min_value`
Default `100` (0-255). Darker pixels are ink and are left alone.

### `recolour.to`
Default `"grey"`. `"grey"` keeps the line as information: its lightness stays
and its colour drops to half the paper's saturation, in the paper's hue.
`"paper"` removes it: it becomes the plate's paper tone, measured from the
paper inside the frame.

### `recolour.max_width`
Default `0` (off). When set, only lines up to this width in scan pixels are
recoloured; coloured areas wider than that, such as building fills in the
same hue, are kept. Set it a little above the boundary line width (read it in
`panels`).

## `[plate.N]` overrides

One table per plate that needs one, named by plate number, for example
`[plate.13]`. Regions (rectangles `[x0, y0, x1, y1]` or polygons
`[[x, y], ...]`) are in that plate's scan pixels.

### `plate.N.scan`
An explicit scan file for plate N, relative to `scans.dir`. Overrides
`scans.pattern` for that plate only.

### `plate.N.frame`
A manual frame box `[x0, y0, x1, y1]`. Frame detection is skipped for this
plate. Use it when the detected frame is wrong (check the page masks in the
first preview).

### `plate.N.add_content`
Regions added to the plate's content. Use for unshaded areas the plate
draws that touch its frame, such as a park or field at the plate edge, which
the hole filling cannot claim; otherwise a neighbour's blank margin wins
there.

### `plate.N.remove_content`
Regions removed from the plate's content, for coloured areas that are not
the plate's own map, such as a coloured inset, legend or stamp inside the
frame.

### `plate.N.content`
One region that replaces the content rule for this plate: its content is
exactly the region's interior, before `add_content` and `remove_content`
apply. Use it for barely coloured atlases whose plates each map an irregular
area (a ward), where the colour rule cannot tell the plate's own blocks from
the blank blocks it draws around them (Somerville 1874):

```toml
[plate.3]
content = [[1200, 900], [6100, 900], [7950, 2780], [5100, 4300], [1390, 4780]]
```

### `plate.N.clip`
One region outside which the plate contributes nothing, even where no other
plate covers the spot. Use it when only part of a scan belongs in the mosaic,
above all the index map added as a plate to fill an area no plate draws (a
park with no buildings): clip it to that area, together with `content` (the
same polygon, since pale park greens fail the colour rule) and
`nominal_scale`. This replaces cropping the index into a new scan file.

```toml
[plate.37]
scan = "index.jpg"
nominal_scale = 5          # 500 ft/in index in a 100 ft/in atlas
frame = [300, 150, 10400, 6950]
clip = [[5800, 2700], [6200, 2850], [7200, 3250], [7150, 3600], [5500, 3350]]
content = [[5800, 2700], [6200, 2850], [7200, 3250], [7150, 3600], [5500, 3350]]
recolour = { hue = [340, 15], min_saturation = 70, to = "paper" }
```

### `plate.N.blank`
Regions painted with the plate's paper tone wherever the plate is shown, for
insets, stamps and notes inside the map that no neighbour covers (a sub-plan
at another scale in a plate's corner). Content and seams are unaffected;
use `remove_content` as well if a neighbour draws that area.

### `plate.N.rule`
`"colour"` or `"frame"`: the content rule for this plate only, replacing
`content.rule`. `"frame"` suits a faded overview plate whose colouring
barely counts as content.

### `plate.N.min_saturation`
Replaces `content.min_saturation` for this plate only, for example lower for
pale park greens.

### `plate.N.min_value`
Replaces `content.min_value` for this plate only.

### `plate.N.nominal_scale`
Default `1`. The plate's drawing scale relative to the anchor plate, as mosaic
pixels per scan pixel: `1.5` for a 150 ft/in plate in a 100 ft/in atlas, `3`
for a 300 ft/in overview, `0.5` for a 50 ft/in detail. `solve` checks a
plate's fitted scale against it, and `seams` checks each pair's scale ratio
against the ratio of their nominal scales.

### `plate.N.recolour`
`false` to keep this plate's colours when `[recolour]` is set, or a table with
the `[recolour]` keys that replaces the atlas-wide rule for this plate.

## Cache

Commands cache each plate's reduced copy, frame box, book edges, paper tone
and content mask in `.cache/` inside the project. An item is rebuilt when
its scan file changes (size or modification time) or when a config value it
depends on changes, so later commands do not decode every full-resolution
scan again; `seam-composite` and `render` then decode only the plates that
supply pixels. The directory can be deleted at any time; it is rebuilt on
the next command. `init` puts it in `.gitignore`.
