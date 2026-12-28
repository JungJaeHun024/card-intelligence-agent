-- Queries behind the analyst dashboard. Parameters: :start and :end are inclusive dates,
-- :product is a sub-product or '' for all, :issue is a raw CFPB issue name.
-- Companies are never selected.

-- name: snapshot
SELECT name, source_url, source_sha256, retrieved_at, published_at, start, end, api_count, db_rows, coverage_verified FROM snapshots ORDER BY id DESC LIMIT 1;

-- name: imports
SELECT imported_at, source_kind, rows_read, accepted, excluded, invalid, inserted, changed, unchanged FROM imports ORDER BY id DESC;

-- name: bounds
SELECT min(substr(received_date,1,7)) AS first_month, max(substr(received_date,1,7)) AS last_month, count(*) AS complaints FROM complaints;

-- name: products
SELECT sub_product FROM complaints WHERE sub_product IS NOT NULL GROUP BY 1 ORDER BY count(*) DESC;

-- name: issues
SELECT issue FROM complaints WHERE issue IS NOT NULL GROUP BY 1 ORDER BY count(*) DESC;

-- name: totals
-- relief denominator: every complaint that is not still in progress. timely denominator: Yes + No.
SELECT count(*) AS complaints, coalesce(sum(response='Closed with monetary relief'),0) AS relief,
       coalesce(sum(response IS NOT NULL AND response<>'In progress'),0) AS closed,
       coalesce(sum(timely='Yes'),0) AS timely, coalesce(sum(timely IS NOT NULL),0) AS timely_known
FROM complaints WHERE received_date BETWEEN :start AND :end AND (:product='' OR sub_product=:product);

-- name: monthly
SELECT substr(received_date,1,7) AS month, count(*) AS complaints FROM complaints
WHERE received_date BETWEEN :start AND :end AND (:product='' OR sub_product=:product) GROUP BY 1 ORDER BY 1;

-- name: issue_mix
-- share denominator: all complaints matching the same filter
SELECT coalesce(issue,'(Unknown)') AS issue, count(*) AS complaints, count(*)*1.0/sum(count(*)) OVER () AS share
FROM complaints WHERE received_date BETWEEN :start AND :end AND (:product='' OR sub_product=:product) GROUP BY 1 ORDER BY 2 DESC;

-- name: weekly_issue
-- Complete Monday-Sunday weeks inside the period; weeks without this issue are kept as 0
WITH RECURSIVE weeks(week) AS (
  SELECT date(:start,'weekday 1') UNION ALL SELECT date(week,'+7 days') FROM weeks WHERE date(week,'+13 days')<=:end),
 daily AS (SELECT received_date, count(*) AS n FROM complaints
  WHERE issue=:issue AND received_date BETWEEN :start AND :end AND (:product='' OR sub_product=:product) GROUP BY 1)
SELECT week, coalesce(sum(n),0) AS complaints FROM weeks LEFT JOIN daily ON received_date BETWEEN week AND date(week,'+6 days')
WHERE date(week,'+6 days')<=:end GROUP BY 1 ORDER BY 1;

-- name: sub_issues
SELECT coalesce(sub_issue,'(하위 이슈 없음)') AS sub_issue, count(*) AS complaints, count(*)*1.0/sum(count(*)) OVER () AS share
FROM complaints WHERE issue=:issue AND received_date BETWEEN :start AND :end AND (:product='' OR sub_product=:product) GROUP BY 1 ORDER BY 2 DESC;

-- name: responses
SELECT coalesce(response,'(Missing)') AS response, count(*) AS all_complaints, sum(issue=:issue) AS issue_complaints,
       sum(issue=:issue)*1.0/nullif(sum(sum(issue=:issue)) OVER (),0) AS issue_share, count(*)*1.0/sum(count(*)) OVER () AS all_share
FROM complaints WHERE received_date BETWEEN :start AND :end AND (:product='' OR sub_product=:product) GROUP BY 1 ORDER BY count(*) DESC;
