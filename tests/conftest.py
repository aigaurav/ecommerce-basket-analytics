import pytest

from basket_analytics import pipeline
from basket_analytics.config import AnalysisParams
from basket_analytics.synthetic import generate

# Synthetic data is small, so loosen the support thresholds.
TEST_PARAMS = AnalysisParams(min_item_support=0.01, min_pair_support=0.005, min_pair_baskets=5,
                             min_rule_confidence=0.05, top_rules_for_conversion=50)


@pytest.fixture(scope="session")
def raw_df():
    return generate()


@pytest.fixture(scope="session")
def con(raw_df, tmp_path_factory):
    db = tmp_path_factory.mktemp("wh") / "test.duckdb"
    c = pipeline.build(db_path=db, source=raw_df, params=TEST_PARAMS, export=False, verbose=False)
    yield c
    c.close()


@pytest.fixture
def q(con):
    return lambda sql, *p: con.execute(sql, list(p)).fetchall()
