# Fixing a query that failed or returned nothing

## "column X does not exist"
You used a column that table doesn't have. Views often have different columns from their base tables. Call `get_table_columns` for that table and use only the columns it lists.

## 0 rows, no error
The SQL is valid but nothing matched.
- Most often a date filter on `CURRENT_DATE` while the data is older. Check the real range with `get_table_profile` and anchor the filter to `MAX(dt)`.
- Check filter values with `get_column_values(data_source_id, table, column)`: the spelling or case may differ ("Punjab" vs "PUNJAB").
- Remove filters one at a time until rows come back, to find the one that excludes everything.

## "syntax error at or near X"
The construct doesn't exist in this database. Check [sql-dialects.md](sql-dialects.md). "Top 1 per group" needs a window function (`ROW_NUMBER() OVER (...)`), not `LIMIT`.

## Repeated errors with many joins
Go back to one table, make it work, then add one join at a time, testing after each.

## After 5 failed attempts
Stop. Tell the user what you tried, the exact error, and what data would be needed, and suggest checking the data source with `test_data_source`.
