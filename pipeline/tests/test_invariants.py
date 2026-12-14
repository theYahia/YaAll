from pathlib import Path


def test_no_demand_collection_endpoint_in_pipeline():
    forbidden = "search" + "api"
    root = Path(__file__).resolve().parents[1]
    for path in root.rglob("*"):
        if path.is_file() and path.suffix in {".py", ".md", ".toml", ".json"}:
            assert forbidden not in path.read_text(encoding="utf-8").lower(), path
