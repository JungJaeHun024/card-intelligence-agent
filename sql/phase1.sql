-- Phase 1 quality and baseline aggregates. Run by src/quality.py; each block becomes one CSV.
-- raw        : all 15 published fields as text, empty string = missing (in memory only)
-- complaints : the loaded table (data/complaints.db)
-- Every share states its denominator in the column name or comment. Companies are never named.

-- name: monthly_volume
SELECT substr(received_date,1,7) AS month, count(*) AS complaints,
       count(DISTINCT received_date) AS days_with_data,
       CAST(julianday(date(min(received_date),'start of month','+1 month'))-julianday(date(min(received_date),'start of month')) AS INTEGER) AS calendar_days,
       round(count(*)*1.0/count(DISTINCT received_date),1) AS per_day
FROM complaints GROUP BY 1 ORDER BY 1;

-- name: issue_by_year
-- share denominator: all complaints received in the same year
WITH t AS (SELECT coalesce(issue,'(Unknown)') AS issue, sum(received_date<'2025') AS n_2024, sum(received_date>='2025') AS n_2025 FROM complaints GROUP BY 1)
SELECT issue, n_2024, n_2025, n_2025-n_2024 AS change,
       round(n_2024*1.0/sum(n_2024) OVER (),4) AS share_2024, round(n_2025*1.0/sum(n_2025) OVER (),4) AS share_2025
FROM t ORDER BY n_2024+n_2025 DESC;

-- name: timely_by_issue
-- timely_share denominator: Yes + No. Unknown is counted separately.
SELECT coalesce(issue,'(Unknown)') AS issue, count(*) AS complaints, sum(timely IS NULL) AS unknown,
       sum(timely='No') AS not_timely, round(avg(timely='Yes'),5) AS timely_share
FROM complaints GROUP BY 1 ORDER BY 2 DESC;

-- name: timely_by_year
SELECT substr(received_date,1,4) AS year, count(*) AS complaints, sum(timely IS NULL) AS unknown,
       sum(timely='No') AS not_timely, round(avg(timely='Yes'),5) AS timely_share
FROM complaints GROUP BY 1;

-- name: response_by_timely
SELECT coalesce(response,'(Missing)') AS response, sum(timely='Yes') AS timely_yes, sum(timely='No') AS timely_no, count(*) AS complaints,
       round(count(*)*1.0/sum(count(*)) OVER (),4) AS share
FROM complaints GROUP BY 1 ORDER BY 4 DESC;

-- name: response_by_year
SELECT coalesce(response,'(Missing)') AS response, sum(received_date<'2025') AS n_2024, sum(received_date>='2025') AS n_2025 FROM complaints GROUP BY 1 ORDER BY 2 DESC;

-- name: sub_product
SELECT coalesce(sub_product,'(Missing)') AS sub_product, sum(received_date<'2025') AS n_2024, sum(received_date>='2025') AS n_2025 FROM complaints GROUP BY 1 ORDER BY 2 DESC;

-- name: submitted_via
SELECT coalesce(submitted_via,'(Missing)') AS submitted_via, sum(received_date<'2025') AS n_2024, sum(received_date>='2025') AS n_2025 FROM complaints GROUP BY 1 ORDER BY 2 DESC;

-- name: company_concentration
-- How much of the volume, and of the 2024-2025 change, comes from the largest companies (not named)
WITH c AS (SELECT company, count(*) AS n, sum(received_date<'2025') AS a, sum(received_date>='2025') AS b,
                  row_number() OVER (ORDER BY count(*) DESC) AS rk FROM complaints GROUP BY company)
SELECT count(*) AS companies, sum(n) AS complaints, round(sum(CASE WHEN rk<=5 THEN n END)*1.0/sum(n),4) AS top5_share,
       round(sum(CASE WHEN rk<=10 THEN n END)*1.0/sum(n),4) AS top10_share, sum(b)-sum(a) AS change,
       sum(CASE WHEN rk<=10 THEN b-a END) AS top10_change FROM c;

-- name: weekday
SELECT strftime('%w',received_date) AS weekday_0_sunday, count(*) AS complaints, count(DISTINCT received_date) AS days,
       round(count(*)*1.0/count(DISTINCT received_date),1) AS per_day FROM complaints GROUP BY 1;

-- name: unusual_days
-- Screening only: count at least 1.75x or at most 0.5x the mean of the previous 8 same weekdays
WITH d AS (SELECT received_date, count(*) AS n FROM complaints GROUP BY 1),
     b AS (SELECT *, avg(n) OVER w AS baseline, count(*) OVER w AS k FROM d
           WINDOW w AS (PARTITION BY strftime('%w',received_date) ORDER BY received_date ROWS BETWEEN 8 PRECEDING AND 1 PRECEDING))
SELECT received_date, n AS complaints, round(baseline,1) AS baseline, round(n/baseline,2) AS ratio
FROM b WHERE k=8 AND (n>=1.75*baseline OR n<=0.5*baseline) ORDER BY 1;

-- name: unusual_day_drivers
-- For each high day: excess over baseline by the leading issue and the leading company's share
WITH d AS (SELECT received_date, count(*) AS n FROM complaints GROUP BY 1),
     b AS (SELECT *, avg(n) OVER w AS baseline, count(*) OVER w AS k FROM d
           WINDOW w AS (PARTITION BY strftime('%w',received_date) ORDER BY received_date ROWS BETWEEN 8 PRECEDING AND 1 PRECEDING)),
     h AS (SELECT received_date, n FROM b WHERE k=8 AND n>=1.75*baseline),
     i AS (SELECT received_date, issue, count(*) AS c, row_number() OVER (PARTITION BY received_date ORDER BY count(*) DESC) AS r FROM complaints GROUP BY 1,2),
     f AS (SELECT received_date, count(*) AS c, row_number() OVER (PARTITION BY received_date ORDER BY count(*) DESC) AS r FROM complaints GROUP BY received_date, company)
SELECT h.received_date, h.n AS complaints, i.issue AS top_issue, round(i.c*1.0/h.n,3) AS top_issue_share, round(f.c*1.0/h.n,3) AS top_company_share
FROM h JOIN i ON i.received_date=h.received_date AND i.r=1 JOIN f ON f.received_date=h.received_date AND f.r=1 ORDER BY 1;

-- name: issue_lifespan
-- Taxonomy check: labels that do not span the whole period may be renames rather than real change
SELECT coalesce(issue,'(Unknown)') AS issue, count(*) AS complaints, min(received_date) AS first_day, max(received_date) AS last_day,
       count(DISTINCT substr(received_date,1,7)) AS months_present, count(DISTINCT sub_issue) AS sub_issues
FROM complaints GROUP BY 1 ORDER BY 2 DESC;

-- name: send_lag
-- Whole days between receipt by CFPB and forwarding to the company
WITH l AS (SELECT CAST(julianday(sent_date)-julianday(received_date) AS INTEGER) AS lag FROM complaints)
SELECT CASE WHEN lag IS NULL THEN 'missing' WHEN lag<0 THEN 'negative' WHEN lag=0 THEN '0' WHEN lag<=7 THEN '1-7' WHEN lag<=30 THEN '8-30' ELSE '31+' END AS lag_days,
       count(*) AS complaints, round(count(*)*1.0/sum(count(*)) OVER (),4) AS share, max(lag) AS max_lag FROM l GROUP BY 1 ORDER BY 2 DESC;

-- name: repeated_content
-- Same day, issue, sub-issue, company, response, ZIP, state, tags and channel but different IDs.
-- Candidates for repeat submissions; not deleted, because IDs differ and consumers are anonymous.
WITH g AS (SELECT count(*) AS n FROM raw GROUP BY "Date received","Sub-product","Issue","Sub-issue","Company","Company response to consumer","ZIP code","State","Tags","Submitted via","Timely response?")
SELECT count(*) AS groups, sum(n) AS rows_in_groups, sum(n-1) AS surplus_rows, max(n) AS largest_group FROM g WHERE n>1;

-- name: zip_format
SELECT CASE WHEN "ZIP code"='' THEN 'missing' WHEN "ZIP code" GLOB '[0-9][0-9][0-9][0-9][0-9]' THEN '5 digits'
            WHEN "ZIP code" GLOB '[0-9][0-9][0-9]*' AND "ZIP code" LIKE '%XX' THEN '3 digits + XX' WHEN "ZIP code"='XXXXX' THEN 'fully masked XXXXX' ELSE 'other' END AS format, count(*) AS complaints
FROM raw GROUP BY 1 ORDER BY 2 DESC;

-- name: checks
-- failures must be 0 for every row
SELECT 'duplicate complaint IDs' AS check_name, count(*)-count(DISTINCT "Complaint ID") AS failures FROM raw
UNION ALL SELECT 'non-numeric complaint IDs', count(*) FROM raw WHERE "Complaint ID"='' OR "Complaint ID" GLOB '*[^0-9]*'
UNION ALL SELECT 'invalid received date', count(*) FROM raw WHERE date("Date received") IS NOT "Date received"
UNION ALL SELECT 'invalid sent date', count(*) FROM raw WHERE "Date sent to company"<>'' AND date("Date sent to company") IS NOT "Date sent to company"
UNION ALL SELECT 'sent before received', count(*) FROM raw WHERE "Date sent to company"<>'' AND "Date sent to company"<"Date received"
UNION ALL SELECT 'timely outside Yes/No/missing', count(*) FROM raw WHERE "Timely response?" NOT IN ('Yes','No','')
UNION ALL SELECT 'literal None or N/A text', count(*) FROM raw WHERE 'None' IN ("Issue","Sub-issue","State","Tags","Company","ZIP code") OR 'N/A' IN ("Issue","Sub-issue","State","Tags","Company","ZIP code")
UNION ALL SELECT 'untrimmed issue or company', count(*) FROM raw WHERE "Issue"<>trim("Issue") OR "Company"<>trim("Company")
UNION ALL SELECT 'calendar days without data', (SELECT CAST(julianday(max(received_date))-julianday(min(received_date)) AS INTEGER)+1-count(DISTINCT received_date) FROM complaints)
UNION ALL SELECT 'raw rows missing or different in complaints', (SELECT count(*) FROM (
  SELECT "Complaint ID","Date received",nullif("Issue",''),nullif("Sub-issue",''),nullif("Company",''),nullif("Company response to consumer",''),nullif("Timely response?",''),nullif("State",''),nullif("Sub-product",''),nullif("Submitted via",''),nullif("Date sent to company",'') FROM raw
  EXCEPT SELECT complaint_id,received_date,issue,sub_issue,company,response,timely,state,sub_product,submitted_via,sent_date FROM complaints))
UNION ALL SELECT 'complaints rows not in raw', (SELECT count(*) FROM complaints WHERE complaint_id NOT IN (SELECT "Complaint ID" FROM raw))
UNION ALL SELECT 'monthly_issue view total differs from table', (SELECT abs((SELECT sum(complaints) FROM monthly_issue)-(SELECT count(*) FROM complaints)));

-- name: untimely_concentration
-- If few companies produce most late responses, complaints are not independent observations
WITH c AS (SELECT company, sum(timely='No') AS late, count(*) AS n FROM complaints GROUP BY 1),
     r AS (SELECT *, row_number() OVER (ORDER BY late DESC, n DESC) AS rk FROM c)
SELECT sum(late) AS not_timely, sum(late>0) AS companies_with_any, max(late) AS top1, sum(CASE WHEN rk<=5 THEN late END) AS top5,
       (SELECT count(*) FROM c WHERE n<30) AS companies_under_30_complaints FROM r;

-- name: weekly_dispersion
-- Complete Monday-Sunday weeks only. Variance/mean far above 1 means a plain Poisson model is wrong.
WITH w AS (SELECT date(received_date,'-'||((strftime('%w',received_date)+6)%7)||' days') AS week, count(*) AS n, count(DISTINCT received_date) AS d FROM complaints GROUP BY 1 HAVING d=7)
SELECT count(*) AS weeks, round(avg(n),1) AS mean, min(n) AS min_week, max(n) AS max_week, round((avg(n*n)-avg(n)*avg(n))/avg(n),1) AS variance_to_mean FROM w;

-- name: january_2025
-- What rose against the mean of the neighbouring months (Dec 2024, Feb 2025)? Per-day rates.
WITH t AS (SELECT issue, sum(received_date BETWEEN '2025-01-01' AND '2025-01-31')/31.0 AS jan,
                  sum(received_date BETWEEN '2024-12-01' AND '2024-12-31' OR received_date BETWEEN '2025-02-01' AND '2025-02-28')/59.0 AS near FROM complaints GROUP BY 1)
SELECT issue, round(near,1) AS neighbours_per_day, round(jan,1) AS january_per_day, round(jan-near,1) AS excess,
       round((jan-near)/sum(jan-near) OVER (),3) AS share_of_excess FROM t ORDER BY 4 DESC LIMIT 6;

-- name: january_2025_companies
WITH t AS (SELECT company, sum(received_date BETWEEN '2025-01-01' AND '2025-01-31')/31.0 -
                  sum(received_date BETWEEN '2024-12-01' AND '2024-12-31' OR received_date BETWEEN '2025-02-01' AND '2025-02-28')/59.0 AS excess FROM complaints GROUP BY 1),
     r AS (SELECT *, row_number() OVER (ORDER BY excess DESC) AS rk FROM t)
SELECT round(sum(excess),1) AS total_excess_per_day, round(max(excess),1) AS top1_excess, round(sum(CASE WHEN rk<=5 THEN excess END),1) AS top5_excess FROM r;

-- name: missing_state_by_channel
SELECT submitted_via, count(*) AS complaints, sum(state IS NULL) AS missing_state, round(avg(state IS NULL),4) AS missing_share FROM complaints GROUP BY 1 ORDER BY 2 DESC;
