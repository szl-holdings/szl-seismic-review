"""Verify the installed service and its assets outside the source checkout."""

from importlib import metadata
from pathlib import Path
import sys

from szl_seismic_review import app as service


def main():
    checkout = Path(__file__).resolve().parents[1]
    installed = Path(service.__file__).resolve().parent
    if installed == checkout or not installed.is_relative_to(Path(sys.prefix).resolve()):
        raise RuntimeError(f"Expected the installed wheel in the test environment, found {installed}")
    if metadata.version("szl-seismic-review") != service.app.version:
        raise RuntimeError("Distribution version differs from the served API version")
    expected_routes = {"/", "/healthz", "/live", "/api/live/{source}", "/api/evidence",
                       "/hazards", "/api/hazards/{source}", "/api/hazard-places"}
    missing = expected_routes - service.app.openapi()["paths"].keys()
    if missing:
        raise RuntimeError(f"Missing application routes: {sorted(missing)}")
    if not service.health()["fixture_verified"] or len(service.PUBLISHED) != 200:
        raise RuntimeError("The installed application could not load its published reference panel")
    count = 0
    for dirname in ("data", "models", "frontend"):
        for source in sorted((checkout / dirname).rglob("*")):
            if not source.is_file() or "__pycache__" in source.parts:
                continue
            relative = source.relative_to(checkout)
            if (installed / relative).read_bytes() != source.read_bytes():
                raise RuntimeError(f"Packaged resource differs from the release checkout: {relative}")
            count += 1
    print(f"Installed {metadata.version('szl-seismic-review')} with {len(service.PUBLISHED)} cases and {count} verified assets.")


if __name__ == "__main__":
    main()
