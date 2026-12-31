# atlas.toml reference

An atlas project is one directory:

```
my-atlas/
  atlas.toml            # this file
  control_points.csv    # shared features: point,plate,x,y
  control_lines.csv     # optional street lines: name,a,xa,ya,b,xb,yb,nx,ny
  transforms.json       # written by solve
  corrections.json      # written by solve
  debug/                # images written by panels and seam-composite
  scans/                # usually; any directory set by scans.dir
```

Pixel positions in the config are full-resolution **scan pixels of the plate
named**, not mosaic-frame positions. Unknown keys are reported by `validate`.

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
correction_radius = 600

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
Default `600` (mosaic px). Reach of each local correction: the Gaussian
radius of the displacement field that closes residuals at control features.
Smaller keeps corrections more local but bends plates more sharply. Scale it
with scan resolution (600 suits scans about 5000 px wide). Keep it no larger
than the usual spacing between neighbouring features on a plate: when features
sit much closer together than the radius, the corrections cannot pull them
apart, and `solve` reports a worst disagreement after corrections well above
5 px.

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

## `[plate.N]` overrides

One table per plate that needs one, named by plate number, for example
`[plate.13]`. Rectangles are `[x0, y0, x1, y1]` in that plate's scan pixels.

### `plate.N.scan`
An explicit scan file for plate N, relative to `scans.dir`. Overrides
`scans.pattern` for that plate only.

### `plate.N.frame`
A manual frame box `[x0, y0, x1, y1]`. Frame detection is skipped for this
plate. Use it when the detected frame is wrong (check the page masks in the
first preview).

### `plate.N.add_content`
Rectangles added to the plate's content. Use for unshaded areas the plate
draws that touch its frame, such as a park or field at the plate edge, which
the hole filling cannot claim; otherwise a neighbour's blank margin wins
there.

### `plate.N.remove_content`
Rectangles removed from the plate's content, for coloured areas that are not
the plate's own map, such as a coloured inset, legend or stamp inside the
frame.
