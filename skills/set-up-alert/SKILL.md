---
name: set-up-alert
description: Set up a TridaPad alert that notifies by email, Slack or webhook when a value in the data crosses a threshold, using the TridaPad MCP tools. Use when the user asks to be alerted, notified or warned when a number goes above or below a level.
---

# Set up a TridaPad alert

An alert needs three things: a saved query that returns the value to watch, a condition, and a destination to notify.

## Steps

1. **The query.**
   - Existing: find it with `list_queries(search="name")` and check its columns with `get_query`.
   - New: write SQL that returns the value to watch in one row (e.g. `SELECT AVG(price) AS avg_price FROM ...`), test it with `execute_adhoc_query`, then `create_query`. Like every saved query, show it on a published dashboard: a COUNTER of the watched value is usually right (see the `build-dashboard` skill).
2. **The condition.** Agree on the column, operator and threshold, e.g. "when `avg_price` < 1500". Operators: `>`, `<`, `>=`, `<=`, `==`, `!=`.
3. **Create the alert**: `create_alert(name, query_id, column, operator, threshold)`. `rearm_seconds` (default 3600) is the minimum time between two notifications.
4. **The destination.**
   - Check existing ones: `list_destinations`.
   - Or create one: `create_destination(name, dest_type, options)`:
     - email: `dest_type="email"`, `options='{"addresses": "a@example.com,b@example.com"}'`
     - Slack: `dest_type="slack"`, `options='{"url": "<Slack webhook URL>"}'`
   - Connect it: `subscribe_alert(alert_id, destination_id)`.
5. **Make sure it runs.** An alert is checked when its query runs, so the query needs a refresh schedule. If it has none, tell the user, and offer to set one when `set_dashboard_refresh_schedule` is available for the dashboard that holds the query.
6. **Confirm** in plain language: "Alert created: <name>. You'll be notified at <destination> when <column> <operator> <threshold>."

Ask the user before creating a destination that sends to an address or channel they didn't name.
