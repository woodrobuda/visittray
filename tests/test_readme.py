"""E-7 regression: the README examples must work exactly as written."""
import json
import re
from pathlib import Path

README = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")


def _example(title: str) -> dict:
    match = re.search(rf"{re.escape(title)}:\s*```json\s*(\{{.*?\}})\s*```", README, re.S)
    assert match, f"README example '{title}' not found"
    return json.loads(match.group(1))


def test_readme_person_example_succeeds(pc):
    person = pc.create_person(_example("Example person"), "clerk")
    assert person["person_id"] and person["middle_name"] == "" and person["street"] == ""


def test_readme_document_example_succeeds(pc):
    pc.create_person(_example("Example person"), "clerk")
    pc.create_person(_example("Example provider"), "clerk")
    doc = pc.create_document(_example("Example document"), "clerk")
    assert doc["text"] == "Synthetic example text"


def test_readme_person_example_over_http(api):
    status, body, _ = api.call("POST", "/people", _example("Example person"), token=api.tokens["write"])
    assert status == 201, body
