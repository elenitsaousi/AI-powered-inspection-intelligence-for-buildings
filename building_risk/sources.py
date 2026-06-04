from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def load_sources(manifest: Path) -> list[dict[str, str]]:
    with manifest.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def safe_filename(building_name: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", building_name.lower()).strip("-")
    return f"{value}.pdf"


def download_sources(manifest: Path, output: Path, limit: int | None = None) -> list[Path]:
    sources = [source for source in load_sources(manifest) if source["download_url"]]
    if limit is not None:
        sources = sources[:limit]
    output.mkdir(parents=True, exist_ok=True)

    downloaded = []
    for source in sources:
        destination = output / safe_filename(source["building_name"])
        if not destination.exists():
            request = Request(
                source["download_url"],
                headers={"User-Agent": "BuildingRiskIntelligence/1.0"},
            )
            try:
                with urlopen(request, timeout=120) as response:
                    destination.write_bytes(response.read())
            except (HTTPError, URLError, TimeoutError) as exc:
                raise RuntimeError(
                    f"Could not download {source['building_name']}: {exc}"
                ) from exc
        downloaded.append(destination)
    return downloaded


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Download public building condition reports from the source manifest."
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("data/public_report_sources.csv"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/public_reports"),
    )
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()

    for path in download_sources(args.manifest, args.output, args.limit):
        print(path)


if __name__ == "__main__":
    main()
