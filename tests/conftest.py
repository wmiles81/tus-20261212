import json

import pytest


@pytest.fixture
def source(tmp_path):
    source = tmp_path / "fixture"
    source.mkdir()
    items = {}
    for item_id, filename in enumerate(
        [f"{shot:02}.mp4" for shot in range(1, 7)] + ["07A.mp4", "07B.mp4"], 101,
    ):
        items[str(item_id)] = _media(source, f"Performance-Media_v4/{filename}")
    for cast, first_id in ((1, 4), (2, 60)):
        for line in range(1, 7):
            person = "Claire" if line % 2 else "Lucy"
            path = f"Voice-Auditions_v1/Cast{cast}/L{line:02}_{person}_v1.wav"
            items[str(first_id + line - 1)] = _media(source, path)
    for item_id, name in {
        "38": "Cast 1 | A +12f | Kore & Heart",
        "138": "Cast 2 | A +12f | Aoede & Bella",
        "13": "Cast 1 | B +24f | Kore & Heart",
    }.items():
        items[item_id] = {"id": int(item_id), "name": name, "kind": {"Sequence": {}}}
    project = source / "Last-Light_Claire-and-Lucy_Performance_v4.fcproj"
    project.write_text(json.dumps({"project": {"items": items}, "view": {"active_sequence": 38}}))
    for report in (
        "Perry-Performance-Review", "Roz-Extract", "Kit-Direction",
        "Sol-Audition", "Inez-Edit", "Della-Continuity",
    ):
        (source / f"{report}_v1.md").write_text(f"Synthetic report for {report}\n")
    for take in range(1, 4):
        _media(source, f"Performance-Media_v4/Camera/Claire-{take:02}.mp4")
    return source


def _media(source, path):
    file = source / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(f"Synthetic evidence for {path}\n".encode())
    return {"kind": {"Media": {"media": {"File": {"path": path}}}}}
