CREATE TABLE IF NOT EXISTS complaints (
 complaint_id TEXT PRIMARY KEY,
 received_date TEXT NOT NULL,
 product TEXT NOT NULL CHECK(product='Credit card'),
 issue TEXT,
 sub_issue TEXT,
 company TEXT,
 response TEXT,
 timely TEXT CHECK(timely IN ('Yes','No') OR timely IS NULL),
 state TEXT,
 sub_product TEXT,
 submitted_via TEXT,
 sent_date TEXT,
 source_sha256 TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS complaints_date ON complaints(received_date);
CREATE TABLE IF NOT EXISTS imports (
 id INTEGER PRIMARY KEY, imported_at TEXT DEFAULT CURRENT_TIMESTAMP,
 source_sha256 TEXT NOT NULL, source_name TEXT NOT NULL,
 source_kind TEXT NOT NULL CHECK(source_kind IN ('cfpb_export_user_supplied','cfpb_bulk_file','synthetic_test')),
 filter_start TEXT NOT NULL, filter_end TEXT NOT NULL,
 rows_read INTEGER NOT NULL, accepted INTEGER NOT NULL, excluded INTEGER NOT NULL,
 invalid INTEGER NOT NULL, inserted INTEGER NOT NULL, changed INTEGER NOT NULL, unchanged INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS snapshots (
 id INTEGER PRIMARY KEY, loaded_at TEXT DEFAULT CURRENT_TIMESTAMP,
 name TEXT NOT NULL, source_url TEXT NOT NULL, retrieved_at TEXT NOT NULL, published_at TEXT NOT NULL,
 source_sha256 TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL,
 api_count INTEGER, db_rows INTEGER NOT NULL,
 coverage_verified INTEGER NOT NULL CHECK(coverage_verified IN (0,1))
);
CREATE VIEW IF NOT EXISTS monthly_issue AS
 SELECT substr(received_date,1,7) AS month, coalesce(issue,'(Unknown)') AS issue,
 count(*) AS complaints,
 sum(CASE WHEN timely IN ('Yes','No') THEN 1 ELSE 0 END) AS known_response,
 sum(CASE WHEN timely='Yes' THEN 1 ELSE 0 END) AS timely_count
 FROM complaints GROUP BY 1,2;
