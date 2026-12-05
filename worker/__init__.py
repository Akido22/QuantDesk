"""Worker process: huey consumer for backtests, optimization and maintenance.

The worker is a separate OS process because backtests are CPU-bound and must not
block the API event loop (SPEC §8). It reads Parquet freely and writes only
`runs` rows to SQLite.
"""
