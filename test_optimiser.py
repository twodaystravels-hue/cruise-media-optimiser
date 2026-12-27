import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent))
import optimiser as opt
from data_loader import load_bundled


@pytest.fixture(scope="module", params=list(load_bundled()))
def model(request):
    return load_bundled()[request.param]


def run(m, **kw):
    return opt.optimise(m.curves, m.channels["minimum"], m.channels["maximum"], **kw)


def test_no_better_split_exists(model):
    """Exhaustive search (dynamic programming) over every £10k split."""
    y, n = model.curves.to_numpy(), int(model.budget // 10_000)
    best = np.full(n + 1, -np.inf)
    best[0] = 0
    for j, c in enumerate(model.curves.columns):
        new = np.full(n + 1, -np.inf)
        for k in range(int(model.channels["minimum"][c] / 1e4), int(model.channels["maximum"][c] / 1e4) + 1):
            new[k:] = np.maximum(new[k:], best[:n + 1 - k] + y[k, j])
        best = new
    assert run(model, budget=model.budget).revenue.sum() == pytest.approx(best[n], rel=1e-12)


def test_target_stops_at_first_step_that_reaches_it(model):
    t = model.sales_target - model.non_media
    r = run(model, budget=model.budget, media_target=t)
    assert r.target_met and r.revenue.sum() - r.steps["step_revenue"].iloc[-1] < t <= r.revenue.sum()


def test_limits_always_respected(model):
    lo, hi = model.channels["minimum"], model.channels["maximum"]
    for b in (lo.sum(), model.budget, hi.sum() * 2):
        r = run(model, budget=b)
        assert (r.spend >= lo).all() and (r.spend <= hi).all() and r.spend.sum() <= b


def test_budget_below_minimums_is_refused(model):
    with pytest.raises(opt.InputError):
        run(model, budget=model.channels["minimum"].sum() - 10_000)


def test_inflation(model):
    ten = pd.Series(0.10, index=model.curves.columns)
    assert np.allclose(opt.apply_inflation(model.curves, ten, opt.WORKBOOK) * 1.1, model.curves)
    assert np.allclose(opt.apply_inflation(model.curves, ten, opt.COST).loc[1_100_000], model.curves.loc[1_000_000])
