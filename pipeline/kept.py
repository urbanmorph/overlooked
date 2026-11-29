"""A table made from a source file that changes a few times a year, kept in R2 and made again only when the source
publishes a new version (the Reptile Database, iNaturalist's taxonomy archive).

Each run asks the source for its version (one small request) and builds the table (a parquet with a version column)
only when the version differs from the kept copy's. A run that cannot reach the source, or cannot build the table,
uses R2's copy, else the last local one.
"""

from pathlib import Path

import duckdb

from pipeline.util import log


def version_of(path):
    """The version a kept table was built from, or None."""
    try:
        got = duckdb.sql(f"SELECT any_value(version) FROM '{path}'").fetchall()
        return got[0][0] if got else None
    except duckdb.Error:
        return None


def refresh(s3, dest: Path, r2_key, label, version, build):
    """dest, up to date. version(): the source's current version. build(version, part): writes the table to part and
    returns how many species it names. None when there is no table at all."""
    from pipeline import r2
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(".part")
    try:
        now = version()
        if s3 and not dest.exists():
            r2.fetch(s3, r2_key, dest)
        if dest.exists() and version_of(dest) == now:
            return dest
        n = build(now, part)
    except Exception as e:  # noqa: BLE001 - any failure: use the copy kept before
        part.unlink(missing_ok=True)
        log(f"{label}: not reached or not read ({e}); using the copy kept before")
        return r2.fetch(s3, r2_key, dest) if s3 else (dest if dest.exists() else None)
    part.replace(dest)
    log(f"{label} {now}: {n:,} species with an English name")
    if s3:
        r2.sync_file(s3, dest, r2_key, immutable=False)
    return dest
