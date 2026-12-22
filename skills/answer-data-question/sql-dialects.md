# SQL syntax by database

`list_data_sources` shows each data source's type.

## PostgreSQL / Redshift (type `pg`, `redshift`)
- Intervals: `INTERVAL '7 days'` (not `INTERVAL 7 DAY`)
- Last N days of data: `WHERE dt >= (SELECT MAX(dt) - INTERVAL '30 days' FROM t)`
- Month: `DATE_TRUNC('month', dt)`
- Case-insensitive match: `ILIKE '%text%'`
- Latest row per group: `SELECT DISTINCT ON (group_col) * FROM t ORDER BY group_col, dt DESC`
- Cast: `value::numeric`, `value::text`

## MySQL / MariaDB (type `mysql`)
- Intervals: `DATE_SUB(NOW(), INTERVAL 30 DAY)`
- Month: `DATE_FORMAT(dt, '%Y-%m')`
- Case-insensitive match: `LOWER(col) LIKE '%text%'`
- Latest row per group: subquery with `MAX(dt) ... GROUP BY group_col`, joined back
- Quote identifiers with backticks: `` `column name` ``

## BigQuery (type `bigquery`)
- Intervals: `DATE_SUB(CURRENT_DATE(), INTERVAL 30 DAY)`
- Month: `DATE_TRUNC(dt, MONTH)`
- Latest row per group: `QUALIFY ROW_NUMBER() OVER (PARTITION BY col ORDER BY dt DESC) = 1`
- Tables are `project.dataset.table`; filter on the partition column

## Snowflake (type `snowflake`)
- Intervals: `DATEADD(day, -30, CURRENT_DATE())`
- Month: `DATE_TRUNC('month', dt)`
- Latest row per group: `QUALIFY ROW_NUMBER() OVER (PARTITION BY col ORDER BY dt DESC) = 1`
- JSON fields: `col:field::string`

## Any database
Latest row per group:
```sql
SELECT * FROM (
  SELECT t.*, ROW_NUMBER() OVER (PARTITION BY group_col ORDER BY dt DESC) AS rn
  FROM t
) x WHERE rn = 1
```
