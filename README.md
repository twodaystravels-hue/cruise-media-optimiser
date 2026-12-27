# Travel Media Optimiser

Splits a media budget across products and channels to bring in the most revenue, and lets a marketer test spends and compare scenarios.

**All the data in this repo is invented.** `make_sample_data.py` creates it.

## Run it

    pip install -r requirements.txt
    streamlit run streamlit_app.py

## How it works

Each channel has a curve showing how revenue grows with spend, with returns shrinking as spend rises. Every channel starts
at its minimum. The rest of the budget goes out £10k at a time to whichever channel returns most for it. Because returns
always shrink, that finds the best split, and the tests check it against an exhaustive search (`pip install pytest`, then `pytest`).

To use your own figures, load one Excel optimiser per product under Advanced settings.

| File | What it does |
|---|---|
| `streamlit_app.py` | The page |
| `optimiser.py` | The allocation logic, with no Streamlit in it |
| `data_loader.py` | Reads the sample data or an uploaded workbook |
| `look.py`, `style.css`, `figtree.woff2` | Colours, font, layout and chart style |
| `test_optimiser.py` | Checks on the allocation logic |
