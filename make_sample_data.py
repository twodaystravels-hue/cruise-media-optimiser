"""Creates the invented figures in data/. Nothing here comes from a real business.

Each channel follows revenue = ceiling * (1 - exp(-spend / pace)), so returns shrink as spend grows.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

# channel: (last year's spend, revenue ceiling, pace), all made up
CHANNELS = {
    "bvod": (260_000, 5_200_000, 700_000), "digital audio": (60_000, 700_000, 250_000),
    "dm": (1_150_000, 17_000_000, 1_900_000), "inserts": (310_000, 2_100_000, 500_000),
    "meta": (420_000, 5_600_000, 650_000), "ppc generic": (640_000, 9_000_000, 800_000),
    "ppc pmax": (560_000, 9_800_000, 900_000), "press": (280_000, 1_900_000, 600_000),
    "radio": (120_000, 900_000, 350_000), "svod": (90_000, 1_700_000, 400_000),
    "tv": (1_310_000, 14_500_000, 2_100_000),
}
NON_MEDIA = 60_000_000


def tens(x):
    return float(round(x, -4))


if __name__ == "__main__":
    out = Path(__file__).parent / "data"
    out.mkdir(exist_ok=True)
    spend = np.arange(0, 3_000_001, 10_000, dtype=float)
    pd.DataFrame({c: top * (1 - np.exp(-spend / pace)) for c, (_, top, pace) in CHANNELS.items()},
                 index=pd.Index(spend, name="spend")).round(2).to_csv(out / "response_curves.csv")
    pd.DataFrame([(c, ly, tens(ly * 0.7), tens(ly * 1.3), 0.0) for c, (ly, _, _) in CHANNELS.items()],
                 columns=["channel", "last_year", "minimum", "maximum", "inflation"]).to_csv(out / "channels.csv", index=False)
    last_year = sum(top * (1 - np.exp(-ly / pace)) for ly, top, pace in CHANNELS.values())
    (out / "settings.json").write_text(json.dumps({
        "budget": float(sum(c[0] for c in CHANNELS.values())),
        "sales_target": float(round(NON_MEDIA + last_year, -5)), "non_media": float(NON_MEDIA)}, indent=2))
