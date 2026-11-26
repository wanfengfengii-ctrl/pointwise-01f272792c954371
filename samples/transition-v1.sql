BEGIN TRANSACTION;
CREATE TABLE active_routing (
            show TEXT PRIMARY KEY,
            revision INTEGER NOT NULL,
            FOREIGN KEY (show, revision) REFERENCES routing_revisions(show, revision)
        );
INSERT INTO "active_routing" VALUES('studio',1);
CREATE TABLE air_ticks (
            show TEXT NOT NULL,
            tick TEXT NOT NULL,
            position INTEGER NOT NULL CHECK (position > 0),
            revision INTEGER NOT NULL,
            public INTEGER NOT NULL CHECK (public BETWEEN -100 AND 100),
            facts TEXT NOT NULL,
            PRIMARY KEY (show, tick),
            UNIQUE (show, position),
            FOREIGN KEY (show, revision) REFERENCES routing_revisions(show, revision)
        );
INSERT INTO "air_ticks" VALUES('studio','90',1,1,100,'{"total":"0x82","sends":[["bed",null,"0x46"],["mic","jia","0x3c"],["room",null,"0x0"]]}');
CREATE TABLE monitor_receipts (
            show TEXT NOT NULL,
            request TEXT NOT NULL,
            tick TEXT NOT NULL,
            seat TEXT NOT NULL,
            speaker TEXT NOT NULL,
            sample INTEGER NOT NULL CHECK (sample BETWEEN -100 AND 100),
            PRIMARY KEY (show, request),
            FOREIGN KEY (show, tick) REFERENCES air_ticks(show, tick),
            FOREIGN KEY (show, seat) REFERENCES monitor_seats(show, seat)
        );
INSERT INTO "monitor_receipts" VALUES('studio','v1-jia','90','headset','jia',70);
CREATE TABLE monitor_seats (
            show TEXT NOT NULL REFERENCES shows(show),
            seat TEXT NOT NULL,
            speaker TEXT NOT NULL,
            PRIMARY KEY (show, seat)
        );
INSERT INTO "monitor_seats" VALUES('studio','headset','jia');
CREATE TABLE report_receipt_refs (
            show TEXT NOT NULL REFERENCES report_snapshots(show),
            ordinal INTEGER NOT NULL CHECK (ordinal > 0),
            request TEXT NOT NULL,
            PRIMARY KEY (show, ordinal),
            UNIQUE (show, request),
            FOREIGN KEY (show, request) REFERENCES monitor_receipts(show, request)
        );
CREATE TABLE report_snapshots (
            show TEXT PRIMARY KEY REFERENCES shows(show),
            final_position INTEGER,
            tick_count INTEGER NOT NULL CHECK (tick_count >= 0),
            peak INTEGER CHECK (peak BETWEEN 0 AND 100),
            CHECK (
                (tick_count = 0 AND final_position IS NULL AND peak IS NULL) OR
                (tick_count > 0 AND final_position IS NOT NULL AND peak IS NOT NULL)
            ),
            FOREIGN KEY (show, final_position) REFERENCES air_ticks(show, position)
        );
CREATE TABLE routing_revisions (
            show TEXT NOT NULL REFERENCES shows(show),
            revision INTEGER NOT NULL CHECK (revision > 0),
            channels TEXT NOT NULL,
            PRIMARY KEY (show, revision)
        );
INSERT INTO "routing_revisions" VALUES('studio',1,'[{"name": "bed", "speaker": null, "enabled": true, "gain": 1}, {"name": "mic", "speaker": "jia", "enabled": true, "gain": 3}, {"name": "room", "speaker": null, "enabled": true, "gain": 1}]');
CREATE TABLE seed_imports (seed TEXT PRIMARY KEY);
CREATE TABLE shows (
            show TEXT PRIMARY KEY,
            speaker_a TEXT NOT NULL,
            speaker_b TEXT NOT NULL CHECK (speaker_a <> speaker_b),
            closed INTEGER NOT NULL DEFAULT 0 CHECK (closed IN (0, 1)),
            final_position INTEGER CHECK (final_position > 0),
            CHECK (closed = 1 OR final_position IS NULL)
        );
INSERT INTO "shows" VALUES('studio','jia','yi',0,NULL);
COMMIT;
