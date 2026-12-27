"""Creates the invented figures used by the app. Nothing here comes from a real business.

Each channel follows revenue = ceiling * (1 - exp(-spend / pace)), so returns shrink as spend grows.
Writes response_curves.csv, channels.csv and products.csv beside this file.
"""
from pathlib import Path

import numpy as np
import pandas as pd

# product: (non-media revenue, {channel: (last year's spend, revenue ceiling, pace)}), all made up
PRODUCTS = {
    "Ocean cruise": (60_000_000, {
        "bvod": (260_000, 5_200_000, 700_000), "digital audio": (60_000, 700_000, 250_000),
        "dm": (1_150_000, 17_000_000, 1_900_000), "inserts": (310_000, 2_100_000, 500_000),
        "meta": (420_000, 5_600_000, 650_000), "ppc generic": (640_000, 9_000_000, 800_000),
        "ppc pmax": (560_000, 9_800_000, 900_000), "press": (280_000, 1_900_000, 600_000),
        "radio": (120_000, 900_000, 350_000), "svod": (90_000, 1_700_000, 400_000), "tv": (1_310_000, 14_500_000, 2_100_000)}),
    "River cruise": (14_000_000, {
        "bvod": (110_000, 2_400_000, 380_000), "dm": (520_000, 8_800_000, 900_000), "inserts": (140_000, 1_100_000, 260_000),
        "meta": (180_000, 3_300_000, 380_000), "ppc generic": (230_000, 4_600_000, 420_000), "ppc pmax": (200_000, 4_300_000, 430_000),
        "press": (190_000, 1_700_000, 320_000), "tv": (330_000, 5_200_000, 900_000)}),
    "Escorted tours": (22_000_000, {
        "bvod": (90_000, 900_000, 300_000), "dm": (760_000, 5_600_000, 850_000), "inserts": (220_000, 900_000, 300_000),
        "meta": (240_000, 1_900_000, 400_000), "ppc generic": (380_000, 3_100_000, 480_000), "ppc pmax": (330_000, 2_900_000, 520_000),
        "press": (310_000, 1_300_000, 420_000), "radio": (70_000, 260_000, 200_000), "tv": (500_000, 2_700_000, 1_000_000)}),
    "Hotel stays": (9_000_000, {
        "dm": (210_000, 1_500_000, 330_000), "inserts": (90_000, 350_000, 170_000), "meta": (190_000, 1_700_000, 300_000),
        "ppc generic": (260_000, 2_300_000, 340_000), "ppc pmax": (170_000, 1_900_000, 310_000), "press": (80_000, 300_000, 180_000)}),
}
SPEND = np.arange(0, 3_000_001, 10_000, dtype=float)


def tens(x):
    return float(round(x, -4))


if __name__ == "__main__":
    out = Path(__file__).parent
    curves, channels, products = [], [], []
    for product, (non_media, media) in PRODUCTS.items():
        table = pd.DataFrame({c: top * (1 - np.exp(-SPEND / pace)) for c, (_, top, pace) in media.items()}).round(2)
        table.insert(0, "spend", SPEND)
        table.insert(0, "product", product)
        curves.append(table)
        channels += [(product, c, ly, tens(ly * 0.7), tens(ly * 1.3), 0.0) for c, (ly, _, _) in media.items()]
        back = sum(top * (1 - np.exp(-ly / pace)) for ly, top, pace in media.values())
        products.append((product, sum(c[0] for c in media.values()), round(non_media + back, -5), non_media))
    pd.concat(curves).to_csv(out / "response_curves.csv", index=False)
    pd.DataFrame(channels, columns=["product", "channel", "last_year", "minimum", "maximum", "inflation"]).to_csv(out / "channels.csv", index=False)
    pd.DataFrame(products, columns=["product", "budget", "sales_target", "non_media"]).to_csv(out / "products.csv", index=False)
