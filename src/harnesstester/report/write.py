"""Write a run's report into its folder (``harnesstester report`` and the shell's /report)."""

from __future__ import annotations

from pathlib import Path

from harnesstester.fs import write_text_atomic
from harnesstester.report.aggregate import aggregate
from harnesstester.report.csv_export import render_csv
from harnesstester.report.markdown import render
from harnesstester.storage.duckdb_index import build_index
from harnesstester.storage.files import FileStore, load_report_inputs

FORMATS = {"md": ("report.md", render), "csv": ("scores.csv", render_csv)}


def write_report(run_dir: Path, fmt: str) -> Path:
    """Render ``fmt`` (md or csv) into ``run_dir``, rebuild the DuckDB index, return the file.

    ``ValueError`` for an unknown format.
    """
    if fmt not in FORMATS:
        raise ValueError(f"unknown format '{fmt}' (md or csv)")
    name, renderer = FORMATS[fmt]
    data = aggregate(*load_report_inputs(FileStore(run_dir)))
    path = run_dir / name
    write_text_atomic(path, renderer(data))
    build_index(run_dir)
    return path
