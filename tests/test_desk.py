def test_changed_clip(owner, source):
    desk = owner.get("/api/desk").json()
    assert [row["id"] for row in desk["commissions"]] == ["CL01"]
    assert desk["discovery"]["query"] == "unverified"

    clip = source / "Performance-Media_v4/07A.mp4"
    url = "/api/evidence/07A"
    original = clip.read_bytes()
    response = owner.get(url)
    assert response.content == original
    assert response.headers["content-type"] == "video/mp4"
    assert response.headers["cache-control"] == "no-store"
    part = owner.get(url, headers={"Range": "bytes=0-1"})
    assert part.status_code == 206 and part.content == original[:2]

    clip.write_bytes(b"changed")
    assert owner.get(url).status_code == 409
    clip.unlink()
    row = owner.get("/api/commissions/CL01").json()
    assert "07A" in row["missing"] and row["read_only"]
    owner.cookies.clear()
    assert owner.get(url).status_code == 401


def test_detail_does_not_expose_original_paths(owner, source):
    response = owner.get("/api/commissions/CL01")
    assert response.status_code == 200
    assert str(source) not in response.text
    row = response.json()
    assert "File → Open" in row["filmcraft"]["instructions"]
    assert {item["id"]: item["url"] for item in row["evidence"]}["project"] is None
    for asset_id in ("project", "index", "unknown", "%2Fprivate"):
        assert owner.get(f"/api/evidence/{asset_id}").status_code == 404
    assert owner.get("/api/evidence/07B").status_code == 200
    assert owner.get("/api/evidence/Cast1-L01").headers["content-type"] == "audio/wav"
    report = owner.get("/api/evidence/Perry-Performance-Review")
    assert report.status_code == 200
    assert report.headers["content-type"].startswith("text/plain")


def test_changed_project_and_symlink_evidence(owner, source):
    project = source / "Last-Light_Claire-and-Lucy_Performance_v4.fcproj"
    project.unlink()
    row = owner.get("/api/commissions/CL01").json()
    assert row["variant_status"]["38"] == "missing"
    clip = source / "Performance-Media_v4/07A.mp4"
    original = clip.read_bytes()
    clip.unlink()
    alternate = source / "alternate"
    alternate.write_bytes(original)
    clip.symlink_to(alternate)
    assert owner.get("/api/evidence/07A").status_code == 409
    row = owner.get("/api/commissions/CL01").json()
    assert "07A" in row["changed"]
    assert row["filmcraft"]["status"] == "missing"
    assert row["active_sequence"] is None
    assert row["variants"]["38"] == "Cast 1 A"
    assert row["variant_status"]["38"] == "changed"
    assert row["variant_status"]["13"] == "missing"


def test_report_and_operator_proofs_are_rechecked(owner, source):
    url = "/api/evidence/Inez-Edit"
    report = owner.get(url)
    assert report.status_code == 200
    assert str(source) not in report.text
    assert "private folder" not in report.text
    assert "Drive/folder/project.fcproj" not in report.text
    assert "/root/private-store" not in report.text
    assert "cache/voice.wav" not in report.text
    assert "Private Folder" not in report.text
    assert "Export.md" not in report.text
    assert "/root/perry_nance/inez_bell" in report.text
    assert "The cut's timing is verified." in report.text
    (source / "Inez-Edit_v1.md").write_text("New unverified report.")
    (source / "README.md").unlink()
    assert owner.get(url).status_code == 409
    record = owner.get("/api/commissions/CL01").json()
    credits = {item["name"]: item["status"] for item in record["credits"]}
    assert credits["Inez Bell"] == "changed"
    assert record["operator_work"][0]["status"] == "missing"


def test_verify_has_three_states(tmp_path, owner, source):
    from tus.evidence import verify

    home = tmp_path / "private"
    assert verify(home, "unknown") == "missing"
    assert verify(home, "07B") == "verified"
    clip = source / "Performance-Media_v4/07B.mp4"
    clip.write_bytes(b"different")
    assert verify(home, "07B") == "changed"
    clip.unlink()
    assert verify(home, "07B") == "missing"


def test_evidence_lookup_requires_owner(owner, monkeypatch):
    from tus import app

    class NoLookup:
        def get(self, key):
            raise AssertionError(f"Premature lookup: {key}")

    owner.cookies.clear()
    monkeypatch.setattr(app, "PREVIEW_TYPES", NoLookup())
    assert owner.get("/api/evidence/07A").status_code == 401
