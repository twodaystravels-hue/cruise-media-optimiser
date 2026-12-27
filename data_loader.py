"""Reads the model inputs, either from the sample files beside this one or from uploaded Excel optimisers."""
from dataclasses import dataclass
from pathlib import Path

import openpyxl
import pandas as pd

from optimiser import InputError, check_curves

DATA = Path(__file__).parent


@dataclass
class Model:
    curves: pd.DataFrame    # index = spend, one column per channel, last year's prices
    channels: pd.DataFrame  # index = channel; last_year, minimum, maximum, inflation
    budget: float
    sales_target: float
    non_media: float


def load_bundled() -> dict[str, Model]:
    """The sample data, one model per product. A product only has the channels it uses."""
    curves = pd.read_csv(DATA / "response_curves.csv")
    channels = pd.read_csv(DATA / "channels.csv")
    out = {}
    for row in pd.read_csv(DATA / "products.csv").itertuples():
        mine = channels[channels["product"] == row.product].drop(columns="product").set_index("channel")
        out[row.product] = Model(
            curves=curves[curves["product"] == row.product].set_index("spend")[list(mine.index)],
            channels=mine, budget=float(row.budget), sales_target=float(row.sales_target), non_media=float(row.non_media))
    return out


def load_workbook(file) -> Model:
    """file is a path or an uploaded file object."""
    try:
        wb = openpyxl.load_workbook(file, data_only=True)
        rc, st, inf = wb["Response Curves (Last 52)"], wb["Settings"], wb["Media Inflation"]
        base = wb["Assumptions"]["B1"].value
    except KeyError as e:
        raise InputError(f"This doesn't look like an optimiser workbook: {e.args[0]}") from e
    except Exception as e:
        raise InputError("That file couldn't be opened as an Excel workbook.") from e

    names = []
    for c in range(4, rc.max_column + 1):
        if rc.cell(9, c).value in (None, ""):
            break
        names.append(str(rc.cell(9, c).value).strip())
    if not names:
        raise InputError("No channel names found in row 9 of 'Response Curves (Last 52)'.")
    spend, rows = [], []
    for r in range(10, rc.max_row + 1):
        if rc.cell(r, 3).value is None:
            break
        spend.append(rc.cell(r, 3).value)
        rows.append([rc.cell(r, 4 + i).value for i in range(len(names))])
    try:
        curves = pd.DataFrame(rows, index=pd.Index(spend, name="spend", dtype=float), columns=names, dtype=float)
    except (TypeError, ValueError) as e:
        raise InputError("The response curves contain something that isn't a number.") from e
    check_curves(curves)

    limits, rates = {}, {}
    for r in range(9, st.max_row + 1):
        name = st.cell(r, 9).value
        if name and name != "Total":
            limits[str(name).strip()] = [st.cell(r, c).value for c in (10, 11, 12)]
    for r in range(7, inf.max_row + 1):
        if inf.cell(r, 2).value:
            rates[str(inf.cell(r, 2).value).strip()] = inf.cell(r, 3).value or 0
    missing = [n for n in names if n not in limits]
    if missing:
        raise InputError(f"No row on the Settings sheet for: {', '.join(missing)}.")
    channels = pd.DataFrame.from_dict(limits, orient="index", columns=["last_year", "minimum", "maximum"]).loc[names]
    channels["inflation"] = pd.Series(rates).reindex(names).fillna(0)
    channels.index.name = "channel"

    values = {"budget": st["C2"].value, "sales_target": st["C4"].value, "non_media": base}
    if not all(isinstance(v, (int, float)) for v in values.values()):
        raise InputError("Total Budget, Sales Target or non-media revenue is blank in the workbook.")
    return Model(curves=curves, channels=channels.astype(float), **{k: float(v) for k, v in values.items()})
