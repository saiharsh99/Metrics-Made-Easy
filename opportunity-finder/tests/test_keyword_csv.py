import csv

from ofinder.ingest import keyword_csv


def _write(tmp_path, rows, name="kw.csv", **kwargs):
    path = tmp_path / name
    with path.open("w", newline="", **kwargs) as fh:
        csv.writer(fh, delimiter=kwargs.pop("delimiter", ",")).writerows(rows)
    return path


def test_reads_keyword_planner_wide_export(tmp_path):
    path = _write(
        tmp_path,
        [
            ["Keyword", "Searches: Nov 2024", "Searches: Dec 2024"],
            ["6 inch ceramic pot", "1,300", "1450"],
        ],
    )
    (rec,) = keyword_csv.read(path)
    assert rec.phrase == "6 inch ceramic pot"
    assert rec.volumes == {"2024-11": 1300, "2024-12": 1450}


def test_reads_iso_month_headers_with_prefix(tmp_path):
    path = _write(tmp_path, [["Keyword", "Searches: 2025-04"], ["12 inch planter", "480"]])
    (rec,) = keyword_csv.read(path)
    assert rec.volumes == {"2025-04": 480}


def test_skips_blank_and_dash_cells(tmp_path):
    path = _write(
        tmp_path,
        [["Keyword", "2025-01", "2025-02", "2025-03"], ["self watering pot", "", "-", "900"]],
    )
    (rec,) = keyword_csv.read(path)
    assert rec.volumes == {"2025-03": 900}


def test_skips_preamble_rows_above_the_header(tmp_path):
    path = _write(
        tmp_path,
        [
            ["Keyword Planner historical metrics"],
            [],
            ["Keyword", "2025-01"],
            ["ceramic pot", "100"],
        ],
    )
    (rec,) = keyword_csv.read(path)
    assert rec.phrase == "ceramic pot"


def test_reads_long_format(tmp_path):
    path = _write(
        tmp_path,
        [
            ["keyword", "month", "searches"],
            ["hanging planter", "2025-01", "100"],
            ["hanging planter", "2025-02", "120"],
        ],
    )
    (rec,) = keyword_csv.read(path)
    assert rec.volumes == {"2025-01": 100, "2025-02": 120}


def test_rejects_a_file_with_no_month_information(tmp_path):
    path = _write(tmp_path, [["Keyword", "Avg. monthly searches"], ["ceramic pot", "1300"]])
    try:
        keyword_csv.read(path)
    except ValueError as exc:
        assert "month" in str(exc)
    else:
        raise AssertionError("expected a ValueError naming the missing month columns")
