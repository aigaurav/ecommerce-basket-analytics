from basket_analytics import charts, insights


def test_charts_render(con, tmp_path):
    paths = charts.render_all(con, tmp_path)
    assert len(paths) == 8 and all(p.stat().st_size > 10_000 for p in paths)


def test_insights_report_has_numbers(con, tmp_path):
    out = insights.build_report(con, tmp_path / "INSIGHTS.md")
    text = out.read_text()
    assert "Executive summary" in text and "£" in text and "Champions" in text


def test_export_tables(con, tmp_path):
    from basket_analytics import pipeline
    files = pipeline.export_tables(con, tmp_path)
    assert {f.stem for f in files} == set(pipeline.EXPORTS)
