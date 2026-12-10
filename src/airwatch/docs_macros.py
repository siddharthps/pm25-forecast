"""The docs macros (T11, D-016, D-044): `results/results.json` becomes the `results` variable.

Zensical's native macros extension imports this module (`modules` in `zensical.toml`) and calls
`define_env` once per page. Pages write `{{ results.design.variants }}`. A result that is still
null shows as *(pending)*, so no filter is needed (a filter's `|` would break a table row).
A forecaster's code key is shown through `{{ model_name(results.headline.model) }}`, or
`model_name(…, "short")`, from `evaluation.names` (#208); the docs check fails a bare one.

A chart is shown with `{{ chart("chart_months.json") }}` (#80, D-094): its drawn SVG from
`docs/charts/` with its alt text. The macro fails the build on an undeclared chart, on a chart
not drawn and on a drawing older than its data (its `<desc>` no longer matches), since
Zensical's strict build doesn't check an image's target.
"""

import json
from pathlib import Path
from typing import Any

from airwatch.errors import ReportableError
from airwatch.evaluation.chart_text import desc_element, describe, svg_name
from airwatch.evaluation.names import display

RESULTS = Path("results") / "results.json"
CHARTS = Path("docs") / "charts"
REDRAW = "run python -m airwatch.evaluation.draw (D-094)"
PENDING = "*(pending)*"


def model_name(key: str, form: str = "prose") -> str:
    """A forecaster's name for readers; a still-pending result stays the placeholder."""
    return PENDING if key == PENDING else display(key, form)


def chart_markdown(project_dir: Path, name: str) -> str:
    """Chart `name` as a Markdown image of its drawn SVG, with its alt text and source."""
    svg = svg_name(name)
    data = json.loads((project_dir / RESULTS.parent / name).read_text(encoding="utf-8"))
    alt = describe(name, data)
    drawn = project_dir / CHARTS / svg
    if not drawn.is_file():
        raise ReportableError(f"{svg} is not drawn: {REDRAW}")
    if desc_element(alt) not in drawn.read_text(encoding="utf-8"):
        raise ReportableError(f"{svg} is stale: {REDRAW}")
    return f"![{alt}](charts/{svg})\n\n*Drawn from `results/{name}` when the site is built.*"


def for_display(value: object) -> object:
    if isinstance(value, dict):
        return {key: for_display(item) for key, item in value.items()}
    if isinstance(value, list):
        return [for_display(item) for item in value]
    return PENDING if value is None else value


def define_env(env: Any) -> None:
    path = Path(env.project_dir) / RESULTS
    env.variables["results"] = for_display(json.loads(path.read_text(encoding="utf-8")))
    env.macro(model_name)

    def chart(name: str) -> str:
        return chart_markdown(Path(env.project_dir), name)

    env.macro(chart)
