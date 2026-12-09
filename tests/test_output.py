"""Phase 4 acceptance: the long-form comparison table emits as CSV + Parquet,
round-trips, and faithfully carries the flags (spec §11)."""

import sys
from pathlib import Path

import pandas as pd

from docx_parse_eval.adapters.ooxml_reference import extract
from docx_parse_eval.cli import main
from docx_parse_eval.comparator import compare
from docx_parse_eval.io import read_record, write_record
from docx_parse_eval.output import RESULT_COLUMNS, results_to_long_df, write_results_table

FIX = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(FIX))
import mutations as mut  # noqa: E402


def _results_for(record_mutator=None):
    gold = read_record(FIX / "synthetic.gold.json")
    pred = extract(FIX / "synthetic.docx") if record_mutator is None else record_mutator(gold)[0]
    return gold, compare(gold, pred)


def test_long_df_shape_and_columns():
    gold, results = _results_for()
    df = results_to_long_df(results, doc_id=gold.doc_id, producer="docling-adapter")
    assert list(df.columns) == RESULT_COLUMNS
    assert len(df) == len(results)
    assert (df["doc_id"] == gold.doc_id).all()


def test_emit_and_roundtrip(tmp_path):
    gold, results = _results_for()
    df = results_to_long_df(results, doc_id=gold.doc_id, producer="ooxml-reference",
                            run_id="r1", gold_commit="abc123")
    paths = write_results_table(df, tmp_path)
    assert paths["csv"].exists() and paths["parquet"].exists()

    back = pd.read_parquet(paths["parquet"])
    assert list(back.columns) == RESULT_COLUMNS
    assert len(back) == len(df)
    assert (back["gold_commit"] == "abc123").all()


def test_flag_column_reflects_mutation():
    gold, results = _results_for(mut.corrupt_identifier)
    df = results_to_long_df(results, doc_id=gold.doc_id, producer="mutated")
    flagged = set(df.loc[df["flag"], "metric"])
    assert flagged == {"identifier_token_overlap"}


def test_green_pair_has_no_flags_in_table():
    gold, results = _results_for()
    df = results_to_long_df(results, doc_id=gold.doc_id, producer="ooxml-reference")
    assert df["flag"].sum() == 0


def test_compare_exports_partial_table_coverage(tmp_path):
    gold_path = FIX / "synthetic.gold.json"
    pred = read_record(gold_path)
    pred.tables[0].cells = None
    pred_path = tmp_path / "pred.json"
    write_record(pred, pred_path)
    assert main(["compare", "--gold", str(gold_path), "--pred", str(pred_path),
                 "--out", str(tmp_path)]) == 0

    stem = f"{pred.doc_id}.{pred.producer}"
    exports = (pd.read_csv(tmp_path / f"{stem}.csv"), pd.read_parquet(tmp_path / f"{stem}.parquet"))
    for df in exports:
        rows = df.set_index("metric")
        for name in ("table_teds", "table_teds_struct"):
            row = rows.loc[name]
            assert row.source_value == row.prediction_value == "2"
            assert row.ratio_or_score == 1.0 and not row.flag
            assert (row.scored_pairs, row.matched_pairs) == (1, 2)
            assert row.skip_reason == "missing cell grid (1)"
