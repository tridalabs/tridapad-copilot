---
name: change-dashboard
description: Change, fix or extend an existing TridaPad dashboard, query or visualization using the TridaPad MCP tools. Use when the user asks to update, edit, add to, rearrange, fix, share or copy something already built in TridaPad, including follow-ups like "make it a bar chart".
---

# Change an existing TridaPad dashboard

Always look before changing anything, and change the existing items rather than rebuilding.

## Find what exists

- Dashboard by name: `list_dashboards(search="name")`, then `get_dashboard(dashboard_id)` for its widgets, visualizations and queries.
- Query by name or SQL: `list_queries(search="name")` or `search_queries_by_sql("table_name")`, then `get_query(query_id)`.
- Visualization settings: `get_visualization(visualization_id)`.
- Free space on the dashboard: `get_dashboard_layout(dashboard_id)`.

## Common changes

**Change chart type or columns** ("make it a bar chart"): `update_chart_visualization(visualization_id, series_type="bar", x_column=..., y_columns=...)`. For other types use `update_visualization(visualization_id, options=...)`; `options` replaces the current options whole, so start from `get_visualization` and change only what's needed.

**Change a query's SQL**: test the new SQL with `execute_adhoc_query` first (it must return rows), then `update_query(query_id, query=new_sql)`. If the columns changed, update the visualization's column mapping too.

**Add a visualization**: test its query, then `create_query`, `create_visualization`, and `add_widget(dashboard_id, visualization_id, col, row, size_x, size_y)` in a free row from `get_dashboard_layout`. A visualization must never be left off a dashboard.

**Dashboard not showing in the list**: it is probably still a draft. Publish it with `update_dashboard(dashboard_id, is_draft=false)`, and publish its queries with `update_query(query_id, is_draft="false")`.

**Rearrange or resize**: `update_widget_position(widget_id, col=..., row=..., size_x=..., size_y=...)`. The grid is 12 columns wide.

**Remove a widget**: `delete_widget(widget_id)`. Confirm with the user first.

**Rename or retag a dashboard**: `update_dashboard`.

**Fix an empty or broken widget**: `get_query` for its SQL, run it with `execute_adhoc_query`, and fix it as in the `answer-data-question` skill (usually a date filter on `CURRENT_DATE` while the data is older). Then `update_query`, and `refresh_dashboard(dashboard_id)`.

**Share**: `share_dashboard(dashboard_id)` returns a public link anyone can open; only do this when asked. `unshare_dashboard` turns it off.

**Copy**: `fork_dashboard(dashboard_id)` copies the dashboard; `duplicate_dashboard_with_queries(dashboard_id, new_name)` also copies its queries, so the copy can be edited without changing the original.

## Deleting and archiving

Archiving or deleting dashboards, queries, visualizations or widgets can't easily be undone. Ask the user before doing it.

## Reply

Say what changed in plain language and give the dashboard link. Don't paste tool output.
