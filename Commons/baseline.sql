-- Snapshot of the design and documented work as of 13 December 2026.
-- Null reporting lines are deliberately undecided. Proposed roles have no worker history.
PRAGMA foreign_keys = ON;
BEGIN;
INSERT INTO unit VALUES
 ('executive','Executive Office','Coordinate priorities and return decisions to the owner','proposed',NULL),
 ('commons','The Commons','Shared services and project records','confirmed',NULL),
 ('discovery','Discovery','Investigate reader demand and opportunities','confirmed',NULL),
 ('books','Books','Develop, edit and publish books','proposed',NULL),
 ('marketing','Marketing','Position releases and plan campaigns','proposed',NULL),
 ('studio','Major studio','Full productions, films, series and adaptations','confirmed',NULL),
 ('last-light','Last Light Studios','Trailers only','confirmed',NULL),
 ('technology','Technology','Software development and infrastructure','proposed',NULL),
 ('oversight','Independent oversight','Report service and monitoring failures to the owner','proposed',NULL);
INSERT INTO remit VALUES
 ('market research','discovery'),('book development','books'),('publishing','books'),
 ('campaign','marketing'),('film','studio'),('series adaptation','studio'),
 ('trailer','last-light'),('trailer performance test','last-light'),('software','technology');
INSERT INTO dependency VALUES
 ('KDSPY analytics','discovery','Retrieve dated Amazon results for the requested marketplace and query, with estimates labelled');
-- Chrome listed the extension. An analytics result still has to be verified.
INSERT INTO resident (id,name,home,role,profile)
SELECT id,name,'last-light',role,'Last-Light/Last-Light_Founding-Crew_v1.md'
FROM (
 SELECT 'perry' AS id,'Perry Nance' AS name,'Producer' AS role
 UNION ALL SELECT 'roz','Roz Fine','Adaptation'
 UNION ALL SELECT 'kit','Kit Varela','Director'
 UNION ALL SELECT 'sol','Sol Baca','Sound director'
 UNION ALL SELECT 'inez','Inez Bell','Editor'
 UNION ALL SELECT 'della','Della Roy','Continuity'
);
INSERT INTO project VALUES
 ('hall','Claire and Lucy','Last-Light/Claire-and-Lucy/Last-Light_Claire-and-Lucy_Commission_v1.md');
INSERT INTO commission VALUES ('CL01','hall','trailer performance test','last-light','perry');
INSERT INTO assignment
SELECT id,'CL01',resident,'/root/perry_nance'||suffix,
       'Last-Light/Claire-and-Lucy/'||brief||'_v1.md',
       'Last-Light/Claire-and-Lucy/'||handoff||'_v1.md'
FROM (
 SELECT 'intake' AS id,'perry' AS resident,'' AS suffix,'Perry-Brief' AS brief,'Perry-Review' AS handoff
 UNION ALL SELECT 'extract','roz','/roz_fine','Perry-Brief','Roz-Extract'
 UNION ALL SELECT 'production review','perry','','Perry-Performance-Brief','Perry-Performance-Review'
 UNION ALL SELECT 'direction','kit','/kit_varela','Perry-Performance-Brief','Kit-Direction'
 UNION ALL SELECT 'voices','sol','/sol_baca','Perry-Performance-Brief','Sol-Audition'
 UNION ALL SELECT 'edit','inez','/inez_bell','Perry-Performance-Brief','Inez-Edit'
 UNION ALL SELECT 'continuity','della','/della_roy','Perry-Performance-Brief','Della-Continuity'
);
INSERT INTO candidate VALUES ('CL01','v4',
 'Last-Light/Claire-and-Lucy/Last-Light_Claire-and-Lucy_Performance_v4.fcproj',
 'Last-Light/Claire-and-Lucy/Perry-Performance-Review_v1.md');
COMMIT;
