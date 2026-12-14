"""Check the local design against documented work. No agent or application calls."""
import sqlite3
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
CL01 = Path("Last-Light/Claire-and-Lucy")
LOCAL_V4 = {
    CL01 / name for name in (
        "Perry-Performance-Brief_v1.md", "Perry-Performance-Review_v1.md",
        "Kit-Direction_v1.md", "Sol-Audition_v1.md", "Inez-Edit_v1.md",
        "Della-Continuity_v1.md", "Last-Light_Claire-and-Lucy_Performance_v4.fcproj",
    )
}


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        for name in ("registry.sql", "baseline.sql"):
            self.db.executescript((HERE / name).read_text())

    def check_evidence(self, local):
        paths = {Path(row[0]) for row in self.db.execute("""
            SELECT profile FROM resident UNION SELECT brief FROM project
            UNION SELECT brief FROM assignment UNION SELECT handoff FROM assignment
            UNION SELECT review FROM candidate UNION SELECT output FROM candidate
        """)}
        self.assertTrue(LOCAL_V4 <= paths, LOCAL_V4 - paths)
        for path in sorted(LOCAL_V4 if local else paths - LOCAL_V4):
            self.assertTrue((HERE.parent / path).is_file(), path)
        assignments = self.db.execute("SELECT worker_path, handoff FROM assignment").fetchall()
        self.assertEqual(len({worker for worker, _ in assignments}), 6)
        for worker, handoff in assignments:
            if (Path(handoff) in LOCAL_V4) == local:
                self.assertIn(worker, (HERE.parent / handoff).read_text())

    def test_evidence(self):
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.check_evidence(local=False)

    def test_local_v4_evidence(self):
        media = {CL01 / "Performance-Media_v4", CL01 / "Voice-Auditions_v1"}
        if not any((HERE.parent / path).exists() for path in LOCAL_V4 | media):
            self.skipTest("CL01 v4 evidence is local to the production checkout")
        self.check_evidence(local=True)
        for path in media:
            self.assertTrue((HERE.parent / path).is_dir(), path)

    def test_studio_routing(self):
        for job, right, wrong in (("film", "studio", "last-light"),
                                  ("series adaptation", "studio", "last-light"),
                                  ("trailer", "last-light", "studio")):
            sql = "INSERT INTO commission VALUES (?, 'hall', ?, ?, NULL)"
            with self.assertRaises(sqlite3.IntegrityError):
                self.db.execute(sql, (job, job, wrong))
            self.db.execute(sql, (job, job, right))
        self.assertEqual(self.db.execute("SELECT count(*) FROM owner_desk WHERE decision='no candidate'").fetchone()[0], 3)

    def test_decisions_are_revision_specific(self):
        self.assertEqual(self.db.execute("SELECT decision FROM owner_desk").fetchall(), [('awaiting owner',)])
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO owner_decision VALUES ('CL01','missing','approved','fixture')")
        self.db.execute("INSERT INTO owner_decision VALUES ('CL01','v4','sent back','fixture')")
        self.db.execute("INSERT INTO candidate VALUES ('CL01','test','fixture','fixture')")
        self.assertEqual(dict(self.db.execute("SELECT revision, decision FROM owner_desk")),
                         {'v4': 'sent back', 'test': 'awaiting owner'})

    def test_no_silent_success(self):
        def health():
            return self.db.execute("SELECT health FROM service_health WHERE service='KDSPY analytics'").fetchone()[0]
        self.assertEqual(health(), 'unknown')
        # A newer expired check must not fall back to an older green result.
        for start, end, result, expected in [(-90, 60, 'passed', 'passed'),
                                             (-60, -30, 'passed', 'stale'),
                                             (-10, 60, 'failed', 'failed'),
                                             (30, 90, 'passed', 'failed')]:
            self.db.execute("""INSERT INTO observation VALUES
                ('KDSPY analytics',unixepoch()+?,unixepoch()+?,?,'fixture')""", (start, end, result))
            self.assertEqual(health(), expected)


if __name__ == "__main__":
    unittest.main()
