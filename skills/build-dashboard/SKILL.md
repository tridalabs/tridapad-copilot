---
name: build-dashboard
description: Build a TridaPad dashboard, chart, counter or table from a plain-language request, using the TridaPad MCP tools. Use when the user asks for a dashboard, chart, graph, plot, KPI or any visualization of their data in TridaPad.
---

# Build a TridaPad dashboard

Goal: tested queries, the right visualization for each, one finished dashboard. Use as few tool calls and as little context as the job allows: every tool result stays in the conversation and is paid for again on every later step.

## Rules

**Everything you create ends up on a published dashboard.** Every query you save gets a visualization (a TABLE when no chart fits) on a dashboard, whether or not the user said "dashboard". Use the dashboard you already built in this conversation for the same topic; otherwise create one named after the topic.

1. Use only tables and columns you have seen in the schema. Never guess a column name.
2. Test every query before building, and build only on queries that return rows. A query that errors or returns 0 rows gets fixed first (the `answer-data-question` skill has the fixes).
3. Keep results small. `execute_adhoc_query` returns up to 5,000 rows into the conversation. Chart queries should already be aggregated in SQL (`GROUP BY`, `SUM`, `COUNT`) so they return tens of rows, not thousands. Add `LIMIT` to any query that returns raw rows.
4. Make independent calls in the same turn (several tables to inspect, several queries to test).
5. Tell the user what was built in plain language. Don't paste tool JSON or raw rows.
6. Don't say the dashboard is finished until the build call has returned its id.

## Steps

1. **Data source.** If the user didn't name one, call `list_data_sources` and pick the one whose name fits the request. Say which one you used.
2. **Find the tables.** Call `search_schema(data_source_id, "keywords from the request")`. Then `get_table_columns(data_source_id, "table_a,table_b")` for only the tables you will use. Call `get_schema` only if `search_schema` is not available, because it returns many tables at once.
3. **Check the data.** Call `get_table_profile(data_source_id, table, columns="...")` for the columns you need: row count, nulls, and the date range in one call. Don't filter on `CURRENT_DATE` until you know the data reaches today; anchor date filters to the data instead, e.g. `WHERE dt >= (SELECT MAX(dt) - INTERVAL '30 days' FROM t)`.
4. **Plan.** Decide on 1 to 6 visualizations, each answering one question, and pick each type with [chart-reference.md](chart-reference.md). A request for "a chart" still gets a dashboard holding that one chart, so the user has something to open and share.
5. **Test.** Run every planned query with `execute_adhoc_query`, all in one turn. Each must return rows and the columns its visualization needs.
6. **Build in one call** with `create_dashboard_with_widgets(spec)`. It runs every query again, creates queries, visualizations, the dashboard and its widgets, publishes them, and undoes everything if any step fails. After it returns, check each query's `row_count`; if one is 0, fix that query with `update_query`.

   ```json
   {
     "name": "Sales overview",
     "queries": [
       {"ref": "q1", "data_source_id": 1, "name": "Revenue by month",
        "query": "SELECT date_trunc('month', order_date) AS month, SUM(amount) AS revenue FROM orders GROUP BY 1 ORDER BY 1"},
       {"ref": "q2", "data_source_id": 1, "name": "Total revenue",
        "query": "SELECT SUM(amount) AS total FROM orders"}
     ],
     "visualizations": [
       {"ref": "v1", "query": "q1", "name": "Revenue by month", "type": "CHART",
        "options": {"globalSeriesType": "line", "columnMapping": {"month": "x", "revenue": "y"}}},
       {"ref": "v2", "query": "q2", "name": "Total revenue", "type": "COUNTER",
        "options": {"counterColName": "total", "rowNumber": 1}}
     ],
     "widgets": [
       {"visualization": "v2", "col": 0, "row": 0, "size_x": 3, "size_y": 4},
       {"visualization": "v1", "col": 0, "row": 4, "size_x": 12, "size_y": 8}
     ]
   }
   ```

   Layout: the grid is 12 columns wide. Counters along the top (`size_x` 3, `size_y` 4), charts half width (`size_x` 6, `size_y` 8) or full width (12), tables full width. Widgets without positions stack full width in list order.

   If `create_dashboard_with_widgets` is not available, build step by step: `create_query`, `create_visualization`, `create_dashboard`, then `add_widget` for each visualization. A visualization that isn't on a dashboard is something the user never sees.
7. **Share only when asked.** If the user wants a public or shareable link, call `share_dashboard(dashboard_id)` and give them the `public_url`.
8. **Reply.** Give the dashboard name and link, and one line per visualization saying what it shows. The build returns a path like `/dashboard/sales-overview`; put the user's TridaPad address in front of it when you know it.

## Changing what you just built

For follow-ups such as "make it a bar chart" or "add a filter", change the existing items (the `change-dashboard` skill) rather than building a new dashboard, unless the user asks for a new one.
