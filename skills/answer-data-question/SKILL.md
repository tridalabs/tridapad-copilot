---
name: answer-data-question
description: Answer a question about data in TridaPad by writing and running SQL through the TridaPad MCP tools, without building a dashboard. Use when the user asks how many, how much, top or bottom, trends or comparisons in their TridaPad data, or wants a SQL query written, tested, fixed or saved.
---

# Answer a data question in TridaPad

Goal: one correct, tested query and a short plain-language answer. Create nothing unless the user asks you to save the query or chart the result.

## Steps

1. **Data source.** If the user didn't name one, call `list_data_sources` and use the one whose name fits. Say which one you used.
2. **Find the tables.** `search_schema(data_source_id, "keywords")`, then `get_table_columns` for the tables you will use. Use `get_schema` only if `search_schema` is not available.
3. **Check before filtering.** For dates, ranges or categories you're unsure of, call `get_table_profile` (date range, nulls) or `get_column_values` (exact category spelling) instead of writing probing queries.
4. **Write the query.** Start with one table and no joins, test it, then add one join at a time.
   - Columns ending in `_id`, `_key` or `_code` usually point to a lookup table: join to it when you need readable names; filter on the id directly when you don't.
   - Let SQL do the work: aggregate (`GROUP BY`, `SUM`, `COUNT`, `AVG`) and add `LIMIT`. `execute_adhoc_query` returns up to 5,000 rows into the conversation, and the answer rarely needs more than a few.
   - Use the syntax of the data source's database: [sql-dialects.md](sql-dialects.md).
5. **Run it** with `execute_adhoc_query`. If it errors or returns 0 rows, follow [fixing-queries.md](fixing-queries.md). After 5 failed attempts, stop and tell the user what you tried, the error, and what data would be needed.
6. **Answer.** The key numbers, what they show, the period they cover, and any assumption you made. Summarize; don't list raw rows or paste tool output.
7. **Offer the next step** when the result is worth seeing: "Want me to chart this on a dashboard?" (the `build-dashboard` skill).

## Saving a query

Only when the user asks: `create_query(data_source_id, name, query)` with the exact SQL you tested.

Every saved query must also show on a published dashboard, without the user having to ask: give it a visualization (a chart that fits the result, or a TABLE) and put it on a dashboard, as in the `build-dashboard` skill. Reuse the dashboard from this conversation if there is one; otherwise create one named after the topic. Give the user the dashboard link.

## Dates

Never assume the data reaches today. Check the latest date first (`get_table_profile`, or `SELECT MAX(dt) FROM t`), and anchor "last 30 days" to the data:
`WHERE dt >= (SELECT MAX(dt) - INTERVAL '30 days' FROM t)`
