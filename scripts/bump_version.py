"""버전을 한곳에서 바꾸거나, 버전이 서로 맞는지 확인한다.

python scripts/bump_version.py 0.2.0           # __init__.py와 server.json을 0.2.0으로
python scripts/bump_version.py --check 0.2.0   # 두 파일이 모두 0.2.0인지 확인(배포 워크플로에서 씀)
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INIT = ROOT / "src" / "kr_housing_data" / "__init__.py"
SERVER = ROOT / "server.json"
VERSION_RE = re.compile(r'^__version__ = "([^"]+)"$', re.M)
PIN_RE = re.compile(r"(kr-housing-data\[mcp\]==)[^\s\"]+")


def versions() -> dict[str, str]:
    """파일마다 적힌 버전."""
    match = VERSION_RE.search(INIT.read_text(encoding="utf-8"))
    server = json.loads(SERVER.read_text(encoding="utf-8"))
    found = {"__init__.py": match.group(1) if match else "", "server.json version": server["version"]}
    for i, package in enumerate(server.get("packages", [])):
        found[f"server.json packages[{i}].version"] = package.get("version", "")
        for arg in package.get("runtimeArguments", []):
            pin = PIN_RE.search(str(arg.get("value", "")))
            if pin:
                found[f"server.json packages[{i}] --from"] = str(arg["value"]).split("==", 1)[1]
    return found


def bump(version: str) -> None:
    INIT.write_text(VERSION_RE.sub(f'__version__ = "{version}"', INIT.read_text(encoding="utf-8")), encoding="utf-8")
    server = json.loads(SERVER.read_text(encoding="utf-8"))
    server["version"] = version
    for package in server.get("packages", []):
        package["version"] = version
        for arg in package.get("runtimeArguments", []):
            if "value" in arg:
                arg["value"] = PIN_RE.sub(rf"\g<1>{version}", str(arg["value"]))
    SERVER.write_text(json.dumps(server, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    check = "--check" in argv
    args = [a for a in argv if a != "--check"]
    if len(args) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    version = args[0]
    if not check:
        bump(version)
    wrong = {where: found for where, found in versions().items() if found != version}
    for where, found in wrong.items():
        print(f"{where}: {found!r} (기대값 {version!r})", file=sys.stderr)
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
