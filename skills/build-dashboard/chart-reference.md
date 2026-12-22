# Choosing and configuring TridaPad visualizations

## Which type fits the data

| Data shape | Use |
|---|---|
| 1 row, 1 number | COUNTER |
| date column + number | CHART, `line` (or `area`) |
| category + number | CHART, `column` |
| category + number, long labels | CHART, `bar` (horizontal) |
| shares of a whole, 7 categories or fewer | CHART, `pie` |
| two numbers | CHART, `scatter` |
| many columns, detailed rows | TABLE |
| stage + count | FUNNEL |
| latitude + longitude | MAP |
| country or region code + value | CHOROPLETH |
| words or text, with how often each occurs | WORD_CLOUD |

## Options each type needs to draw

Use exact column names from the query result. A type that is missing its options is refused.

- **CHART**: `columnMapping` with one `"x"` and at least one `"y"` column (heatmap also `"zVal"`).
  `globalSeriesType`: `line`, `column`, `bar` (horizontal), `area`, `pie`, `scatter`, `bubble`, `heatmap` or `box`.
  `{"globalSeriesType": "line", "columnMapping": {"day": "x", "revenue": "y"}}`
- **TABLE, PIVOT, DETAILS**: no options. `{}`
- **COUNTER**: `counterColName` (value taken from row `rowNumber`, default 1), or `countRow` to count rows.
  `{"counterColName": "total", "rowNumber": 1}`
- **FUNNEL**: `stepCol.colName` and `valueCol.colName`.
  `{"stepCol": {"colName": "stage"}, "valueCol": {"colName": "users"}}`
- **COHORT**: `dateColumn`, `stageColumn`, `totalColumn`, `valueColumn`.
- **MAP**: `latColName` and `lonColName`.
  `{"latColName": "lat", "lonColName": "lon"}`
- **CHOROPLETH**: `keyColumn`, `valueColumn`, and `targetField` (the map field `keyColumn` matches).
  `{"mapType": "countries", "keyColumn": "country", "targetField": "iso_a2", "valueColumn": "n"}`
- **WORD_CLOUD**: `column`; `frequenciesColumn` optional.
  `{"column": "word", "frequenciesColumn": "n"}`
- **SANKEY**: no options. The query returns a numeric column named `value`; its other columns, in name order, are the stages (up to 5), e.g. `stage1, stage2, stage3, value`.
- **SUNBURST_SEQUENCE**: no options. The query returns `sequence, stage, node, value`, or `value` plus stage columns in name order.

There is no BAR, LINE or PIE type: use CHART with that `globalSeriesType`. A text box is a widget, not a visualization: `{"text": "markdown"}` in the build spec, or `add_widget(dashboard_id, visualization_id=0, text="...")`.
