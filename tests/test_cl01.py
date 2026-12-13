import json
import shutil
from contextlib import closing

import pytest

from tus.cl01 import evidence_metadata, import_cl01, read_cl01
from tus.db import connect


def test_restart(tmp_path, source):
    assert import_cl01(tmp_path, source) == "created"
    assert import_cl01(tmp_path, source) == "unchanged"
    row = read_cl01(tmp_path)
    assert (row["version"], len(row["credits"]), row["decision"]) == (1, 6, None)
    assert row["variants"] == {"38": "Cast 1 A", "138": "Cast 2 A", "13": "Cast 1 B"}
    assert row["active_sequence"] == 38
    assert len(row["evidence"]) == 31
    assert str(source) not in json.dumps(row)
    with closing(connect(tmp_path)) as db:
        assert db.execute("SELECT count(*) FROM cl01_revision").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM audit").fetchone()[0] == 2


def test_no_v4(tmp_path, source):
    next(source.glob("*Performance_v4.fcproj")).unlink()
    assert import_cl01(tmp_path, source) == "incomplete"
    row = read_cl01(tmp_path)
    assert "project" in row["missing"] and row["variants"] == {}
    assert row["active_sequence"] is None
    assert "07A" in row["unverified"] and "07A" not in row["missing"]
    assert evidence_metadata(tmp_path, "Claire-01")["sha256"]
    assert evidence_metadata(tmp_path, "Roz-Extract")["sha256"]


def test_evidence_escape(tmp_path, source):
    project = next(source.glob("*Performance_v4.fcproj"))
    data = json.loads(project.read_text())
    media = data["project"]["items"]["107"]["kind"]["Media"]["media"]["File"]
    media["path"] = "Performance-Media_v4/../../private.mp4"
    project.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        import_cl01(tmp_path, source)


def test_fill_and_preserve_prior_hash(tmp_path, source):
    plate = source / "Performance-Media_v4/07A.mp4"
    content = plate.read_bytes()
    plate.unlink()
    assert import_cl01(tmp_path, source) == "incomplete"
    assert "07A" in read_cl01(tmp_path)["missing"]
    plate.write_bytes(content)
    assert import_cl01(tmp_path, source) == "updated"
    prior = evidence_metadata(tmp_path, "07A")
    plate.write_bytes(b"replacement")
    assert import_cl01(tmp_path, source) == "discrepancy"
    assert read_cl01(tmp_path)["changed"] == ["07A"]
    assert evidence_metadata(tmp_path, "07A") == prior


def test_reject_symlink(tmp_path, source):
    plate = source / "Performance-Media_v4/07A.mp4"
    plate.unlink()
    plate.symlink_to(source / "Performance-Media_v4/07B.mp4")
    with pytest.raises(ValueError):
        import_cl01(tmp_path, source)


def test_absolute_suffix_and_unique_cast_ids(tmp_path, source):
    project = next(source.glob("*Performance_v4.fcproj"))
    data = json.loads(project.read_text())
    for item in data["project"]["items"].values():
        if "Media" in item["kind"]:
            file = item["kind"]["Media"]["media"]["File"]
            file["path"] = "/synthetic-detached-mount/" + file["path"]
    project.write_text(json.dumps(data))
    assert import_cl01(tmp_path, source) == "created"
    cast_one = evidence_metadata(tmp_path, "Cast1-L01")
    cast_two = evidence_metadata(tmp_path, "Cast2-L01")
    assert cast_one["logical_path"] != cast_two["logical_path"]


def test_wrong_sequence_identity_rolls_back(tmp_path, source):
    project = next(source.glob("*Performance_v4.fcproj"))
    data = json.loads(project.read_text())
    data["project"]["items"]["38"]["name"] = data["project"]["items"]["138"]["name"]
    project.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        import_cl01(tmp_path, source)
    assert read_cl01(tmp_path)["status"] == "unimported"
    assert evidence_metadata(tmp_path, "project") is None
    with closing(connect(tmp_path)) as db:
        assert db.execute("SELECT count(*) FROM audit").fetchone()[0] == 0


def test_operator_credit_retains_pin_and_flags_index_loss_and_replacement(tmp_path, source):
    index = source / "README.md"
    index.write_text("Synthetic record: Codex operated LTX.\n")
    assert import_cl01(tmp_path, source) == "created"
    original = evidence_metadata(tmp_path, "index")
    assert original["provenance"] == "Commission index"
    assert read_cl01(tmp_path)["operator_work"][0]["status"] == "historical"

    index.unlink()
    assert import_cl01(tmp_path, source) == "incomplete"
    row = read_cl01(tmp_path)
    assert "index" in row["missing"]
    assert row["operator_work"][0]["status"] == "unverified"

    index.write_text("Synthetic replacement.\n")
    assert import_cl01(tmp_path, source) == "discrepancy"
    row = read_cl01(tmp_path)
    assert "index" in row["changed"]
    assert row["operator_work"][0]["status"] == "unverified"
    assert evidence_metadata(tmp_path, "index") == original


def test_changed_project_rechecks_only_previously_pinned_media(tmp_path, source, paired_client):
    original_plate = source / "Performance-Media_v4/07A.mp4"
    (source / "Performance-Media_v4/07B.mp4").unlink()
    assert import_cl01(tmp_path, source) == "incomplete"
    prior = evidence_metadata(tmp_path, "07A")
    replacement_source = shutil.copytree(source, tmp_path / "replacement")
    next(replacement_source.glob("*Performance_v4.fcproj")).write_text("Changed project")
    (replacement_source / "Performance-Media_v4/07B.mp4").write_text("Unpinned plate")
    original_plate.write_text("Changed original plate")
    (source / "Performance-Media_v4/01.mp4").unlink()

    assert import_cl01(tmp_path, replacement_source) == "discrepancy"
    row = read_cl01(tmp_path)
    assert row["changed"] == ["project", "07A"]
    assert row["variants"] == {}
    assert "01" in row["missing"] and "07B" not in row["missing"]
    assert row["unverified"] == ["07B"]
    assert evidence_metadata(tmp_path, "07A") == prior
    assert evidence_metadata(tmp_path, "07B") is None

    with paired_client(tmp_path) as client:
        detail = client.get("/api/commissions/CL01").json()
        assert detail["filmcraft"]["status"] == "verified"
        assert detail["import_changed"] == ["project", "07A"]
        assert detail["changed"] == ["07A"]


def test_failed_reimport_with_intact_original(tmp_path, source, paired_client):
    assert import_cl01(tmp_path, source) == "created"
    replacement = shutil.copytree(source, tmp_path / "replacement")
    next(replacement.glob("*Performance_v4.fcproj")).write_text("Changed project")
    assert import_cl01(tmp_path, replacement) == "discrepancy"
    client = paired_client(tmp_path)
    with client:
        detail = client.get("/api/commissions/CL01").json()
        assert detail["status"] == "discrepancy"
        assert detail["import_changed"] == ["project"]
        assert detail["changed"] == []
        assert detail["filmcraft"]["status"] == "verified"
        assert detail["filmcraft"]["import_status"] == "changed"
        assert client.get("/api/desk").json()["commissions"][0]["status"] == "discrepancy"
    next(replacement.glob("*Performance_v4.fcproj")).unlink()
    assert import_cl01(tmp_path, replacement) == "discrepancy"
    assert read_cl01(tmp_path)["import_changed"] == ["project"]
    assert import_cl01(tmp_path, source) == "updated"
    with client:
        detail = client.get("/api/commissions/CL01").json()
        assert detail["status"] == "historical"
        assert detail["import_changed"] == []
        assert detail["variant_status"]["38"] == "verified"


def test_recommendation_needs_worker_identity(tmp_path, source, paired_client):
    (source / "Perry-Performance-Review_v1.md").write_text("Start with Cast 1, A.")
    import_cl01(tmp_path, source)
    assert read_cl01(tmp_path)["recommendations"][0]["status"] == "unverified"
    with paired_client(tmp_path) as client:
        detail = client.get("/api/commissions/CL01").json()
        assert detail["recommendations"][0]["status"] == "unverified"


def test_replacement_plate_requires_verified_recheck_of_same_candidate(tmp_path, source, paired_client):
    import_cl01(tmp_path, source)
    replacement = shutil.copytree(source, tmp_path / "replacement")
    project = next(replacement.glob("*.fcproj"))
    plate = replacement / "Performance-Media_v4/07A.mp4"
    plate.write_bytes(b"replacement")
    assert import_cl01(tmp_path, replacement) == "discrepancy"
    project.unlink()
    assert import_cl01(tmp_path, replacement) == "discrepancy"
    with paired_client(tmp_path) as client:
        detail = client.get("/api/commissions/CL01").json()
        assert detail["changed"] == [] and detail["import_changed"] == ["07A"]
    assert import_cl01(tmp_path, source) == "discrepancy"
    shutil.copyfile(source / plate.relative_to(replacement), plate)
    assert import_cl01(tmp_path, replacement) == "discrepancy"
    shutil.copyfile(source / project.name, project)
    assert import_cl01(tmp_path, replacement) == "updated"
    assert read_cl01(tmp_path)["import_changed"] == []
