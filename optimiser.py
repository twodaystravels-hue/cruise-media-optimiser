"""Budget allocation engine. 

Every channel starts at its minimum spend. The remaining budget is handed out one
step at a time (£10k in the current curves), each step going to the channel whose
next step returns the most revenue. Because every curve flattens as spend rises,
this finds the best possible split on the £10k grid.
"""
from dataclasses import dataclass

import numpy as np
import pandas as pd

WORKBOOK = "Revenue-based"
COST = "Cost-based"


class InputError(ValueError):
    """Inputs that cannot produce a plan. The message is shown to the user."""


@dataclass
class Result:
    spend: pd.Series      # optimised spend by channel, £
    revenue: pd.Series    # media-driven revenue by channel, £
    steps: pd.DataFrame   # one row per step handed out after the minimums
    target_met: bool | None  # None when optimising to a budget
    cap: float            # most the optimiser was allowed to spend, £


def check_curves(curves: pd.DataFrame) -> None:
    """No blanks, even spend steps, unique channels."""
    if curves.isna().any().any():
        raise InputError("Every channel needs a revenue figure for every spend step.")
    if curves.columns.duplicated().any():
        raise InputError("Channel names on the response curves must be unique.")
    if len(curves) < 2:
        raise InputError("The response curves need at least two spend steps.")
    gaps = np.diff(curves.index.to_numpy(float))
    if gaps[0] <= 0 or not np.allclose(gaps, gaps[0]):
        raise InputError("Response curve spend steps must be evenly spaced.")
    if curves.index[0] != 0:
        raise InputError("Response curves must start at £0 spend.")


def non_concave(curves: pd.DataFrame) -> list[str]:
    """Channels whose returns rise with spend anywhere. The split may not be optimal for these."""
    bend = np.diff(curves.to_numpy(float), n=2, axis=0)
    return [c for c, b in zip(curves.columns, bend.max(axis=0)) if b > 1.0]


def apply_inflation(curves: pd.DataFrame, inflation: pd.Series, method: str = WORKBOOK) -> pd.DataFrame:
    """Restate last year's curves at this year's media prices.

    WORKBOOK divides revenue by (1 + inflation), which treats every £1 as losing the average return.
    COST divides the spend instead: £105 at 5% inflation buys what £100 bought last year.
    """
    rate = 1 + inflation.reindex(curves.columns).fillna(0).astype(float)
    if (rate <= 0).any():
        raise InputError("Inflation must be above -100%.")
    if method == WORKBOOK:
        return curves / rate
    x = curves.index.to_numpy(float)
    out = {}
    for c in curves.columns:
        y = curves[c].to_numpy(float)
        old_spend = x / rate[c]
        new = np.interp(old_spend, x, y)
        # Deflation reads past the end of the curve: carry on at the final slope.
        past = old_spend > x[-1]
        new[past] = y[-1] + (old_spend[past] - x[-1]) * (y[-1] - y[-2]) / (x[-1] - x[-2])
        out[c] = new
    return pd.DataFrame(out, index=curves.index)


def revenue_at(curves: pd.DataFrame, spend: pd.Series) -> pd.Series:
    """Revenue at any spend, reading between curve points."""
    x = curves.index.to_numpy(float)
    return pd.Series({c: float(np.interp(spend[c], x, curves[c])) for c in curves.columns})


def next_step_return(curves: pd.DataFrame, spend: pd.Series) -> pd.Series:
    """Revenue per extra £1 on the next step, ignoring any maximum the user has set."""
    step = curves.index[1] - curves.index[0]
    now, then = revenue_at(curves, spend), revenue_at(curves, spend + step)
    return ((then - now) / step).where(spend < curves.index[-1])


def snap_limits(curves: pd.DataFrame, minimum: pd.Series, maximum: pd.Series):
    """Whole-step limits. Blank min = 0, blank max = end of curve; min rounds up, max down."""
    step, top = curves.index[1] - curves.index[0], curves.index[-1]
    lo = np.ceil(minimum.reindex(curves.columns).astype(float).fillna(0) / step - 1e-9) * step
    hi = np.floor(maximum.reindex(curves.columns).astype(float).fillna(top).clip(upper=top) / step + 1e-9) * step
    bad = [c for c in curves.columns if lo[c] > hi[c] or lo[c] < 0]
    if bad:
        raise InputError(f"Minimum spend is above the maximum (or below zero) for: {', '.join(bad)}.")
    return lo, hi


def optimise(curves: pd.DataFrame, minimum: pd.Series, maximum: pd.Series,
             budget: float | None = None, media_target: float | None = None) -> Result:
    """Allocate spend. Stops at the budget, the target or the maximums, whichever comes first.

    budget=None means spend is limited only by the channel maximums.
    media_target is the revenue media must deliver, i.e. net of non-media revenue.
    """
    check_curves(curves)
    lo, hi = snap_limits(curves, minimum, maximum)
    step = curves.index[1] - curves.index[0]
    y = curves.to_numpy(float)
    names, cols = list(curves.columns), np.arange(curves.shape[1])
    at, top = (lo / step).round().to_numpy(int), (hi / step).round().to_numpy(int)

    if budget is not None and budget < lo.sum():
        raise InputError(f"The channel minimums add up to £{lo.sum():,.0f}, more than the £{budget:,.0f} budget.")
    cap = hi.sum() if budget is None else min(budget, hi.sum())
    n_steps = int((cap - lo.sum()) / step + 1e-9)

    marginal = np.vstack([np.diff(y, axis=0), np.full(len(names), -np.inf)])
    total, rows = y[at, cols].sum(), []
    for _ in range(n_steps):
        if media_target is not None and total >= media_target:
            break
        gain = np.where(at < top, marginal[at, cols], -np.inf)
        j = int(gain.argmax())  # ties go to the first channel
        at[j] += 1
        total += gain[j]
        rows.append((at.sum() * step, names[j], at[j] * step, gain[j], total))

    return Result(
        spend=pd.Series(at * step, index=names, dtype=float),
        revenue=pd.Series(y[at, cols], index=names),
        steps=pd.DataFrame(rows, columns=["total_spend", "channel", "channel_spend", "step_revenue", "media_revenue"]),
        target_met=None if media_target is None else bool(total >= media_target),
        cap=float(cap),
    )
