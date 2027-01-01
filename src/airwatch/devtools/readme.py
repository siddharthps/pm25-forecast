"""The README's result tables, written from `results/` between markers (#34, D-122).

GitHub shows the README as it is, with no macros, so its figures can't be read at build time as
the docs pages' are. Each block sits between `<!-- results:NAME -->` and `<!-- /results -->`, and
this command rewrites what is between them from `results/results.json` and the bad-air chart's
data. A core test fails while the committed README differs, or holds a number typed outside the
blocks: the docs rule's literals (dates, clock times, `PM2.5`, `D+1`) and the names `S3`,
`ERA5` and `CC BY 4.0` are allowed, and `bash` code blocks are commands, not prose.

Run `python -m airwatch.devtools.readme` from the project folder; `--check` writes nothing.
"""

import argparse
import json
import re
import sys
import textwrap
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from airwatch.devtools.docs_check import prose_numbers
from airwatch.errors import ReportableError
from airwatch.evaluation.names import display

README = "README.md"
RESULTS = "results/results.json"
BAD_AIR = "results/chart_bad_air.json"
PENDING = "*(pending)*"
BASELINES = ("persistence", "climatology", "cams")
VARIANTS = ("ridge", "forest", "xgboost", "lightgbm", "lstm", "tcn")

BLOCK = re.compile(
    r"(<!-- results:(\w+) -->\n)((?:(?!<!-- results:).)*?)(<!-- /results -->)", re.DOTALL
)
MARKER = re.compile(r"<!-- /?results\b")
SHELL = re.compile(r"```bash\n.*?```", re.DOTALL)
PRODUCTS = re.compile(r"\b(?:S3|ERA5|CC BY 4\.0)\b")


def _num(value: float | None) -> str:
    return PENDING if value is None else f"{value:.2f}"


def _said(value: object) -> str:
    return PENDING if value is None else str(value)


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join("| " + " | ".join(cells) + " |" for cells in lines).replace("|  |", "| |")


def _comparison(against: Mapping[str, Any], ci_level: int) -> str:
    return _table(
        ["Compared with", "Its MAE", "Gap", f"{ci_level}% interval", "Verdict"],
        [
            [
                display(key, "short"),
                _num(against[key]["mae"]),
                _num(against[key]["gap"]),
                f"{_num(against[key]['ci_low'])} to {_num(against[key]['ci_high'])}",
                _said(against[key]["verdict"]),
            ]
            for key in BASELINES
        ],
    )


def _test(results: Mapping[str, Any]) -> str:
    headline = results["headline"]
    return (
        f"The {display(headline['model'], 'short')}'s MAE on 2025: "
        f"**{_num(headline['test_mae'])} µg/m³**.\n\n"
        + _comparison(results["test_vs"], results["design"]["ci_level"])
    )


def _live(results: Mapping[str, Any]) -> str:
    live = results["live"]
    model = live["model"]
    return (
        f"The {display(results['headline']['model'], 'short')}'s live MAE from "
        f"{_said(model['first_day'])} to {_said(live['as_of'])} "
        f"({_said(model['days_scored'])} days): **{_num(model['mae'])} µg/m³**.\n\n"
        + _comparison(live["model_vs"], results["design"]["ci_level"])
    )


def _models(results: Mapping[str, Any]) -> str:
    cv = results["cv"]
    chosen = results["headline"]["model"]
    rows = []
    for key in VARIANTS:
        name = display(key, "short")
        shown = f"**{name}** (chosen)" if key == chosen else name
        scores = cv["variants"][key]
        rows.append([shown, _num(scores["mae"]), _num(scores["skill"])])
    rows += [
        [f"{display(key, 'short')} (baseline)", _num(scores["mae"]), ""]
        for key, scores in cv["baselines"].items()
    ]
    return _table(["Forecaster", "Mean CV MAE (µg/m³)", "Skill vs persistence"], rows)


def _design(results: Mapping[str, Any]) -> str:
    design, cv = results["design"], results["cv"]
    return _table(
        ["At a glance", ""],
        [
            ["Monitors forecast", str(design["monitors"])],
            ["Inputs per forecast", str(design["features"])],
            ["Hourly EPA readings checked", f"{results['validation']['aqs']['rows_in']:,}"],
            ["Model variants compared", str(design["variants"])],
            ["Settings tried across them", str(sum(design["grid_settings"].values()))],
            ["Cross-validation years", f"{cv['first_year']} to {cv['last_year']}"],
            ["Baselines to beat", str(design["baselines"])],
        ],
    )


def _bad_air(results: Mapping[str, Any], bad_air: Mapping[str, Any]) -> str:
    called = {bar["forecaster"]: _said(bar["called"]) for bar in bad_air["bars"]}
    model = results["headline"]["model"]
    others = ", ".join(f"{display(key, 'short')} {called[key]}" for key in BASELINES)
    sentence = (
        f"Of {_said(bad_air['bad_air_days'])} monitor-days in {bad_air['year']} rated "
        f'"Unhealthy for Sensitive Groups" or worse, the {display(model, "short")} called '
        f"{called[model]} ({others})."
    )
    return textwrap.fill(sentence, width=100)


def blocks(results: Mapping[str, Any], bad_air: Mapping[str, Any]) -> dict[str, str]:
    return {
        "test": _test(results),
        "bad_air": _bad_air(results, bad_air),
        "live": _live(results),
        "models": _models(results),
        "design": _design(results),
    }


def load(root: Path) -> dict[str, str]:
    results, bad_air = (
        json.loads((root / name).read_text(encoding="utf-8")) for name in (RESULTS, BAD_AIR)
    )
    return blocks(results, bad_air)


def names(text: str) -> list[str]:
    return [match.group(2) for match in BLOCK.finditer(text)]


def fill(text: str, written: Mapping[str, str]) -> str:
    """`text` with each block's content replaced; an unknown or broken block is refused."""
    found = names(text)
    unknown = sorted(set(found) - set(written))
    if unknown:
        raise ReportableError(f"no such block: {', '.join(unknown)}")
    if len(MARKER.findall(text)) != 2 * len(found):
        raise ReportableError(f"{README} has a results marker without its pair")
    return BLOCK.sub(lambda m: f"{m.group(1)}\n{written[m.group(2)]}\n\n{m.group(4)}", text)


def _blank(match: re.Match[str]) -> str:
    return re.sub(r"[^\n]", " ", match.group(0))


def typed_numbers(text: str) -> list[tuple[int, str]]:
    """Each number typed outside the blocks, with its line."""
    for pattern in (BLOCK, SHELL, PRODUCTS):
        text = pattern.sub(_blank, text)
    return prose_numbers(text)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the README's result tables from results/.")
    parser.add_argument("--root", type=Path, default=Path())
    parser.add_argument("--check", action="store_true", help="compare only, write nothing")
    args = parser.parse_args(argv)
    page = args.root / README
    text = page.read_text(encoding="utf-8")
    try:
        filled = fill(text, load(args.root))
    except ReportableError as exc:
        print(f"readme: {exc}", file=sys.stderr)  # noqa: T201
        return 1
    if filled == text:
        print(f"{README} is up to date")  # noqa: T201
        return 0
    if args.check:
        print(f"{README} differs from results/: run this without --check", file=sys.stderr)  # noqa: T201
        return 1
    page.write_bytes(filled.encode("utf-8"))
    print(f"{README} rewritten")  # noqa: T201
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
