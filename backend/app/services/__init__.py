"""Use cases (docs/architecture.md).

A service holds the rules of one area and is the only thing routes, the worker
and scripts call to change data. It takes the acting Principal in its
constructor, checks permissions itself, uses repositories for data, records
audit entries, and raises app.domain.errors - never HTTP errors.
"""
