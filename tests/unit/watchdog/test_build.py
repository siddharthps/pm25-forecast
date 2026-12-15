"""The watchdog's zip (#16, T9; D-041): lock-exact packages, for Lambda's platform, reproducible.

The fast tests check the requirements file and the zip writer offline; the `slow` test runs the
real build twice (it needs uv's cache or the network).
"""

import hashlib
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from airwatch.watchdog import build
from tests.repo_config import ROOT, WATCHDOG_EXPORT, uv_export

TERRAFORM = (ROOT / "infra" / "watchdog.tf").read_text(encoding="utf-8")


def test_the_requirements_file_matches_uv_lock() -> None:
    assert build.REQUIREMENTS.read_text(encoding="utf-8") == uv_export(WATCHDOG_EXPORT), (
        "regenerate: " + " ".join(WATCHDOG_EXPORT) + " > requirements/watchdog.txt"
    )


def test_it_ships_only_boto3_and_tzdata_pinned_and_hashed() -> None:
    text = build.REQUIREMENTS.read_text(encoding="utf-8")
    pins = set(re.findall(r"^([A-Za-z0-9_.-]+)==\S+", text, flags=re.MULTILINE))
    assert {"boto3", "botocore", "tzdata"} <= pins
    assert not pins & {"airwatch", "prefect", "pandas", "httpx"}
    blocks = re.split(r"\n(?=[A-Za-z0-9_.-]+==)", text.strip())
    assert all("--hash=sha256:" in b for b in blocks)


def test_the_install_is_hash_checked_and_for_lambdas_platform(tmp_path: Path) -> None:
    cmd = build.install_command(tmp_path)
    assert cmd[:2] == ["pip", "install"]
    for flag in ("--require-hashes", "--no-deps"):
        assert flag in cmd
    assert cmd[cmd.index("--only-binary") + 1] == ":all:"
    assert cmd[cmd.index("--target") + 1] == str(tmp_path)
    assert cmd[cmd.index("-r") + 1] == str(build.REQUIREMENTS)
    platform = cmd[cmd.index("--python-platform") + 1]
    python = cmd[cmd.index("--python-version") + 1]
    assert platform.startswith("aarch64-")
    assert re.search(r'architectures\s*=\s*\["arm64"\]', TERRAFORM)
    assert re.search(rf'runtime\s*=\s*"python{re.escape(python)}"', TERRAFORM)
    project = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
    assert python == ".".join(project.split(".")[:2])


def test_the_lambda_handler_setting_names_the_zipped_module() -> None:
    assert re.search(rf'handler\s*=\s*"{build.HANDLER_MODULE[:-3]}\.lambda_handler"', TERRAFORM)


def _tree(root: Path, mtime: int) -> None:
    for rel, body in {
        "handler.py": b"x = 1\n",
        "boto3/__init__.py": b"",
        "boto3/__pycache__/__init__.cpython-312.pyc": b"junk",
        "tzdata/zoneinfo/America/Chicago": b"TZif",
        "bin/jp.py": b"#!python\n",
        ".lock": b"",
    }.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        os.utime(path, (mtime, mtime))


def test_the_zip_is_reproducible_and_clean(tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    _tree(a, 1_700_000_000)
    _tree(b, 1_800_000_000)
    sha_a = build.write_zip(a, tmp_path / "a.zip")
    sha_b = build.write_zip(b, tmp_path / "b.zip")
    assert sha_a == sha_b == hashlib.sha256((tmp_path / "a.zip").read_bytes()).hexdigest()
    with zipfile.ZipFile(tmp_path / "a.zip") as z:
        names = z.namelist()
        infos = z.infolist()
    assert names == sorted(names)
    assert names == ["boto3/__init__.py", "handler.py", "tzdata/zoneinfo/America/Chicago"]
    assert {i.date_time for i in infos} == {(1980, 1, 1, 0, 0, 0)}
    assert {i.external_attr >> 16 for i in infos} == {0o100644}


RECORD = "jmespath-1.1.0.dist-info/RECORD"
KEPT = [
    "jmespath-1.1.0.dist-info/METADATA,sha256=aaa,10",
    "jmespath/__init__.py,sha256=bbb,20",
    '"jmespath/a,b.py",sha256=ccc,30',
    "jmespath-1.1.0.dist-info/RECORD,,",
]


def _installed(root: Path, shebang: str) -> None:
    """A staging folder as `uv pip install --target` leaves it: the console script's shebang is
    the building interpreter's path, and RECORD lists the script with that file's hash."""
    script = f"#!{shebang}\nimport jmespath\n".encode()
    digest = hashlib.sha256(script).hexdigest()[:12]
    files = {
        "jmespath/__init__.py": b"",
        "jmespath/a,b.py": b"",
        "jmespath/__pycache__/__init__.cpython-312.pyc": b"junk",
        "jmespath-1.1.0.dist-info/METADATA": b"Name: jmespath\n",
        "bin/jp.py": script,
    }
    for rel, body in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(body)
    lines = [
        KEPT[0],
        f"bin/jp.py,sha256={digest},{len(script)}",
        KEPT[1],
        "jmespath/__pycache__/__init__.cpython-312.pyc,,",
        KEPT[2],
        "../../outside/jp.exe,sha256=ddd,40",
        KEPT[3],
    ]
    (root / RECORD).write_bytes(("\n".join(lines) + "\n").encode())


def test_the_zip_is_the_same_from_any_folder(tmp_path: Path) -> None:
    """#174: RECORD lists only what the zip ships, so the folder-dependent script hash is gone."""
    a, b = tmp_path / "a", tmp_path / "b"
    _installed(a, "C:/Users/me/code/pm25-forecast/.venv/Scripts/python.exe")
    _installed(b, "C:/Users/me/AppData/Local/Temp/clone/.venv/Scripts/python.exe")
    assert (a / RECORD).read_bytes() != (b / RECORD).read_bytes()
    assert build.write_zip(a, tmp_path / "a.zip") == build.write_zip(b, tmp_path / "b.zip")
    with zipfile.ZipFile(tmp_path / "a.zip") as z:
        record = z.read(RECORD).decode()
        names = set(z.namelist())
    assert record == "\n".join(KEPT) + "\n"
    listed = {line.rsplit(",", 2)[0].strip('"') for line in record.splitlines()}
    assert listed == names


def test_a_record_outside_a_dist_info_folder_is_zipped_as_it_is(tmp_path: Path) -> None:
    body = b"bin/jp.py,sha256=x,1\n"
    (tmp_path / "pkg" / "data").mkdir(parents=True)
    (tmp_path / "pkg" / "data" / "RECORD").write_bytes(body)
    build.write_zip(tmp_path, tmp_path.parent / "plain.zip")
    with zipfile.ZipFile(tmp_path.parent / "plain.zip") as z:
        assert z.read("pkg/data/RECORD") == body


@pytest.mark.slow
def test_the_real_build_is_reproducible_and_importable(tmp_path: Path) -> None:
    first = build.build(tmp_path / "one.zip")
    second = build.build(tmp_path / "two.zip")
    assert first == second
    unpacked = tmp_path / "unpacked"
    with zipfile.ZipFile(tmp_path / "one.zip") as z:
        names = set(z.namelist())
        z.extractall(unpacked)
    assert {"handler.py", "boto3/__init__.py", "tzdata/zoneinfo/America/Chicago"} <= names
    probe = (
        "import sys; sys.path.insert(0, sys.argv[1]); import handler, boto3; "
        "from zoneinfo import ZoneInfo; import tzdata; "
        "assert handler.__file__.startswith(sys.argv[1]); "
        "assert boto3.__file__.startswith(sys.argv[1]); print('ok')"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", probe, str(unpacked)],
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    assert done.stdout.strip() == "ok"


def test_the_command_line_builds_and_reports_the_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "w.zip"

    def fake_build(path: Path) -> str:
        path.write_bytes(b"z" * 2048)
        return "abc123"

    monkeypatch.setattr(build, "build", fake_build)
    assert build.main(["--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "abc123" in printed and "2 KiB" in printed


def test_the_build_needs_uv(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("airwatch.watchdog.build.shutil.which", lambda _: None)
    with pytest.raises(RuntimeError, match="uv"):
        build.build(tmp_path / "w.zip")
