---
name: New warehouse connector
about: Request or propose support for a new data warehouse
title: "[CONNECTOR] Add support for <Warehouse Name>"
labels: connector, enhancement
assignees: ''
---

## Warehouse

Name and version (if relevant): e.g. "Amazon Redshift", "DuckDB 0.9+", "Trino 420"

## Query history API

Where does this warehouse store query history?

> Example: "Redshift exposes `STL_QUERY` and `SVL_STATEMENTTEXT` in the `pg_catalog` schema."

Paste any relevant documentation links.

## Minimum privilege

What is the minimum-privilege role / permission set needed to read schema metadata
and query history without touching user data?

## Are you willing to contribute this connector?

- [ ] Yes — I'll open a PR (see CONTRIBUTING.md for the guide)
- [ ] I can help review and test but not write the initial implementation
- [ ] No — I'm requesting this as a feature

## Additional context

Anything else that would help (sample SQL, edge cases, auth quirks, etc.)
