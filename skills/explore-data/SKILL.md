---
name: explore-data
description: Explore what data a TridaPad data source holds and find patterns, trends or anomalies in it, using the TridaPad MCP tools. Use when the user asks what data exists, what a table contains, or asks to find something interesting without naming a specific metric.
---

# Explore data in TridaPad

Goal: tell the user what data exists, what period it covers, what looks interesting, and what could be built from it. Don't build a dashboard unless they ask for one.

## Steps

1. **Data source.** `list_data_sources` if none was named.
2. **Survey.** `search_schema(data_source_id, "keywords")` when the user named a topic; otherwise `get_schema` once. Pick the 3 to 5 most promising tables from their names and columns. Skip tables shown as empty.
3. **Profile.** `get_table_profile` on each candidate, all in one turn: row count, date range, nulls and distinct values per column. Use `get_column_values` for the categories in a column, and `get_table_preview(limit=5)` only when you need to see actual rows.
4. **Look for findings** when the user wants insights. Run a few aggregate queries in one turn with `execute_adhoc_query`, each returning a small result:
   - Trend: `SELECT DATE_TRUNC('month', dt) AS month, SUM(v) FROM t GROUP BY 1 ORDER BY 1`
   - Top and bottom: `... GROUP BY category ORDER BY metric DESC LIMIT 10`
   - Spread: `SELECT category, COUNT(*) FROM t GROUP BY 1 ORDER BY 2 DESC LIMIT 20`
   - Coverage: `SELECT MIN(dt), MAX(dt), COUNT(*) FROM t`
   - Gaps and spikes: periods with zero or unusually high values
5. **Summarize in plain language**, most surprising or useful finding first, with real numbers:
   - what the main tables hold and the period they cover
   - empty tables, mostly-empty columns, or stale data (latest date long ago)
   - 2 or 3 findings, each with its numbers
6. **Suggest the next step**, e.g. "The monthly trend rises steadily since March. Want a dashboard with this trend and the top 10 regions?" (the `build-dashboard` skill).

Don't explore every table, don't write complex joins while exploring, and don't paste raw rows.
