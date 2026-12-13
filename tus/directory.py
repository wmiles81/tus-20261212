"""Fixed trial appointments. A directory entry does not grant authority."""

import sqlite3

from .cl01 import REPORTS


PLACES = ("County Seat", "Studio City", "Last Light", "University Town", "Publishing Village",
          "Technology District", "Music Community", "Commercial District")
DIVISIONS = {
    "Discovery": "Assess market evidence, including KDSPY estimates and gaps.",
    "Book Development": "Develop premises, story plans and manuscripts.",
    "Publishing": "Prepare editions for approval.",
    "Major Studio": "Develop adaptations and full productions.",
    "Last Light Studios": "Make trailers only.",
    "Audio & Music": "Record performances and produce music.",
    "Marketing": "Position releases and propose campaigns.",
    "Audience Development": "Build continuing reader relationships.",
    "Software Development": "Develop and support software products.",
    "Research & Development": "Test uncertain methods and report their limits.",
}
SERVICES = {
    "Executive Office": "Coordinate priorities and recommendations.",
    "Project Management": "Schedule handoffs and dependencies.",
    "Library & Archives": "Maintain authoritative editions and provenance.",
    "Institutional Memory": "Retrieve decisions and their scope.",
    "Finance": "Assess limits, commitments and evidence for costs.",
    "Technology Services": "Operate shared platforms and recovery.",
    "Personnel": "Assess qualifications and availability.",
    "Quality Assurance": "Check exact candidates against acceptance criteria.",
    "Rights & Permissions": "Verify permitted uses.",
    "Business Intelligence": "Compare dated figures and uncertainties.",
    "Inspector General": "Report independent findings directly to the Owner.",
}
SPECIALISTS = {
    "discovery": ("Discovery", "university-town"),
    "book-development": ("Book Development", "publishing-village"),
    "marketing": ("Marketing", "commercial-district"),
    "finance": ("Finance", "county-seat"),
}


def _slug(name):
    return name.lower().replace(" & ", "-").replace(" ", "-")


def _routes(routes):
    available = {"Executive Office", *(name for name, _ in SPECIALISTS.values())}
    return [{"id": _slug(name), "name": name, "remit": remit, "available": name in available}
            for name, remit in routes.items()]


def directory(db: sqlite3.Connection) -> dict:
    assignments = {}
    for row in db.execute("SELECT resident,commission_id FROM task ORDER BY commission_id"):
        assignments.setdefault(row["resident"], []).append(row["commission_id"])
    trial = {"chief": ("Chief of Staff", "county-seat"), **SPECIALISTS}
    residents = [
        {"id": key, "name": name, "home_id": None, "workplace_id": workplace,
         "appointment": f"Trial · {name}", "manager_id": "owner" if key == "chief" else None,
         "commission_ids": assignments.get(key, [])}
        for key, (name, workplace) in trial.items()
    ]
    residents.extend(
        {"id": _slug(name), "name": name, "home_id": None, "workplace_id": "last-light",
         "appointment": f"Historical · {role}", "manager_id": None, "commission_ids": ["CL01", *assignments.get(_slug(name), [])]}
        for name, role in REPORTS.values()
    )
    staffing = {a["resident"]: a for a in appointments(db)}
    for item in residents:
        seat = staffing[item["id"]]
        if seat["version"]:
            item["appointment"] = seat["division"] or "Unassigned"
    services = _routes(SERVICES)
    divisions = _routes(DIVISIONS)
    for item in services + divisions:
        item["available"] = any(a["division"] == item["name"] for a in staffing.values())
    for service in services:
        if service["id"] == "inspector-general":
            service.update(manager_id=None, dotted_line="owner")
    return {"places": [{"id": _slug(name), "name": name} for name in PLACES],
            "divisions": divisions, "services": services, "residents": residents}


RESIDENTS = {"chief": "Chief of Staff", **{k: v[0] for k, v in SPECIALISTS.items()},
             **{_slug(name): name for name, _ in REPORTS.values()}}
TRIAL = {"chief": "Executive Office", **{k: v[0] for k, v in SPECIALISTS.items()}}


def appointments(db):
    current = {r["id"]: r for r in db.execute("SELECT * FROM appointment")}
    for resident, name in RESIDENTS.items():
        key = "resident-" + resident
        row = current.get(key)
        yield dict(id=key, resident=resident, name=name, version=row["version"] if row else 0,
                   division=row["division"] if row else TRIAL.get(resident))
