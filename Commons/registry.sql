-- Local design trial. Run in an empty database with foreign keys enabled on every connection.
PRAGMA foreign_keys = ON;
BEGIN;
CREATE TABLE unit (
    id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL UNIQUE,
    mandate TEXT NOT NULL,
    standing TEXT NOT NULL CHECK (standing IN ('confirmed','proposed')),
    parent_id TEXT REFERENCES unit(id) CHECK (parent_id <> id)
);
CREATE TABLE remit (
    job TEXT PRIMARY KEY NOT NULL,
    unit_id TEXT NOT NULL REFERENCES unit(id),
    UNIQUE (job, unit_id)
);
CREATE TABLE resident (
    id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL,
    home TEXT NOT NULL REFERENCES unit(id),
    role TEXT NOT NULL,
    profile TEXT NOT NULL
);
CREATE TABLE project (
    id TEXT PRIMARY KEY NOT NULL,
    title TEXT NOT NULL,
    brief TEXT NOT NULL
);
-- The delivery format picks a unit. A project can commission several units.
CREATE TABLE commission (
    id TEXT PRIMARY KEY NOT NULL,
    project_id TEXT NOT NULL REFERENCES project(id),
    job TEXT NOT NULL,
    unit_id TEXT NOT NULL,
    lead TEXT REFERENCES resident(id),
    FOREIGN KEY (job,unit_id) REFERENCES remit(job,unit_id)
);
-- Only recorded runs go here. A roster entry never creates an assignment.
CREATE TABLE assignment (
    id TEXT PRIMARY KEY NOT NULL,
    commission_id TEXT NOT NULL REFERENCES commission(id),
    resident_id TEXT NOT NULL REFERENCES resident(id),
    worker_path TEXT NOT NULL CHECK (worker_path GLOB '/root/?*'),
    brief TEXT NOT NULL,
    handoff TEXT
);
CREATE TABLE candidate (
    commission_id TEXT NOT NULL REFERENCES commission(id),
    revision TEXT NOT NULL,
    output TEXT NOT NULL,
    review TEXT NOT NULL,
    PRIMARY KEY (commission_id,revision)
);
-- Record an explicit decision against exactly one candidate. No automatic approval.
CREATE TABLE owner_decision (
    commission_id TEXT NOT NULL,
    revision TEXT NOT NULL,
    verdict TEXT NOT NULL CHECK (verdict IN ('approved','sent back')),
    evidence TEXT NOT NULL CHECK (length(trim(evidence)) > 0),
    PRIMARY KEY (commission_id,revision),
    FOREIGN KEY (commission_id,revision) REFERENCES candidate(commission_id,revision)
);
CREATE VIEW owner_desk AS
SELECT p.title, c.id AS commission_id, u.name AS division, r.name AS lead,
       v.revision, v.output, v.review,
       CASE WHEN v.revision IS NULL THEN 'no candidate'
            ELSE coalesce(d.verdict,'awaiting owner') END AS decision
FROM commission c JOIN project p ON p.id=c.project_id
JOIN unit u ON u.id=c.unit_id LEFT JOIN resident r ON r.id=c.lead
LEFT JOIN candidate v ON v.commission_id=c.id
LEFT JOIN owner_decision d ON d.commission_id=v.commission_id AND d.revision=v.revision;

-- Times are UTC Unix seconds. Missing or expired observations cannot certify a service.
CREATE TABLE dependency (
    service TEXT PRIMARY KEY NOT NULL,
    consumer TEXT NOT NULL REFERENCES unit(id),
    obligation TEXT NOT NULL
);
CREATE TABLE observation (
    service TEXT NOT NULL REFERENCES dependency(service),
    checked_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL CHECK (expires_at > checked_at),
    result TEXT NOT NULL CHECK (result IN ('passed','failed')),
    evidence TEXT NOT NULL CHECK (length(trim(evidence)) > 0),
    PRIMARY KEY (service,checked_at)
);
CREATE VIEW service_health AS
SELECT d.service, d.consumer, d.obligation, o.checked_at, o.evidence,
       CASE WHEN o.checked_at IS NULL THEN 'unknown'
            WHEN o.expires_at <= unixepoch() THEN 'stale'
            ELSE o.result END AS health
FROM dependency d LEFT JOIN observation o ON o.service=d.service
AND o.checked_at=(SELECT max(checked_at) FROM observation
                  WHERE service=d.service AND checked_at<=unixepoch());
COMMIT;
