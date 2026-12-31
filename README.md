# Map Tools

A Claude Code plugin marketplace for working with historical maps. It holds one
plugin, `map-tools`, which carries the map skills; more will be added there.

## Skills

### `map-tools:atlas-stitch`

Stitches the scanned plates of a bound map atlas into one continuous mosaic.
It covers fire-insurance and real-estate atlases (Sanborn, Bromley, Hopkins,
Baist and similar, roughly 1870-1930), whose plates each show a few blocks,
overlap a little, and are drawn at slightly different rotation and scale.

The skill gives Claude a proven workflow: read shared features (fire hydrant
symbols, street lines) across neighbouring plates, fit each plate (an affine
held near a similarity, plus a smooth local correction), and composite the
mosaic, taking each pixel from the plate that actually draws it. It checks
every seam along the way. One script does the work, with subcommands for
setup, validation, solving, rendering and seam inspection. It runs with `uv`
and needs no install step.

Automatic image registration does not work on atlas plates, so this skill
does not try it. Georeferencing to real-world coordinates is out of scope.

A worked example, the 1916 Bromley atlas of Cambridge, Massachusetts (plates
1-16), is in [examples/cambridge-1916-bromley](examples/cambridge-1916-bromley).

## Install

Requires [Claude Code](https://code.claude.com) and
[uv](https://docs.astral.sh/uv/) (the skill's script runs with `uv run`).

In Claude Code:

```
/plugin marketplace add bwbensonjr/map-tools
/plugin install map-tools@map-tools
```

On Claude Code 2.1.275 or later this can be one step:
`/plugin install map-tools --marketplace bwbensonjr/map-tools`.

Start a new session; the skill is listed as `map-tools:atlas-stitch` and loads
when you ask to stitch atlas plates.

To update:

```
/plugin marketplace update map-tools
```

Installed copies move to a new release only when its version number is raised
(see [Releasing](#releasing)). Remove the plugin with
`/plugin uninstall map-tools@map-tools`.

## Repository layout

```
.claude-plugin/marketplace.json    marketplace manifest (lists the map-tools plugin)
plugins/map-tools/                 the plugin: the only directory installed
  .claude-plugin/plugin.json       plugin manifest; the version lives here only
  skills/atlas-stitch/
    SKILL.md                       when to use the skill, workflow, commands, pitfalls
    references/                    workflow, config keys, seam inspection, pitfalls
    scripts/atlas_stitch.py        the whole implementation (PEP 723 inline deps)
    templates/                     files copied by `init`
examples/cambridge-1916-bromley/   worked example (scans downloaded, not committed)
tests/                             pytest suite on synthetic atlases
openspec/                          specs and change proposals
pyproject.toml                     development only (pytest and the script's deps)
```

## Development

### Try the plugin from a working copy

No release or version bump is needed to try edits:

```bash
claude --plugin-dir plugins/map-tools
```

After editing `SKILL.md`, a reference or the script, run `/reload-plugins`
in that session to load the change.

Alternatively, add the local checkout as a marketplace; its plugins load in
place from the working copy:

```
/plugin marketplace add ./path/to/map-tools
/plugin install map-tools@map-tools
```

### Run the script directly

The script declares its dependencies inline, so `uv` resolves them on first
use:

```bash
uv run plugins/map-tools/skills/atlas-stitch/scripts/atlas_stitch.py --help
uv run plugins/map-tools/skills/atlas-stitch/scripts/atlas_stitch.py validate --project examples/cambridge-1916-bromley
```

### Tests

```bash
uv sync --group dev
uv run pytest
```

The tests build synthetic atlases (a street-grid map cut into plates with
known transforms, frames, titles and book edges), so they need no real scans
and run in a few seconds. The Cambridge regression test runs only when the
example's scans have been downloaded. The manifest check runs
`claude plugin validate --strict` and is skipped when the `claude` CLI is
not installed.

`tests/trigger/` holds a trigger evaluation for the skill description: should-
and should-not-trigger prompts, and a runner that starts fresh `claude -p`
sessions with the plugin loaded. It makes model calls, so it is not part of
`pytest`; re-run it after changing the description:

```bash
python3 tests/trigger/run_trigger_eval.py tests/trigger/atlas-stitch.json 2 "$(mktemp -d)"
```

## Releasing

1. Raise `version` in `plugins/map-tools/.claude-plugin/plugin.json`
   (semantic versioning). It is set there only, never in `marketplace.json`.
2. Add an entry to [CHANGELOG.md](CHANGELOG.md).
3. Validate and test:
   ```bash
   claude plugin validate --strict .
   claude plugin validate --strict plugins/map-tools
   uv run pytest
   ```
4. Commit, tag and push:
   ```bash
   git tag v0.1.0
   git push origin main --tags
   ```
5. In a fresh session, run `/plugin marketplace update map-tools` and check
   that the new version is installed and the skill loads.

## License

MIT; see [LICENSE](LICENSE).
