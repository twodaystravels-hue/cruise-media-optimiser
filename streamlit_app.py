import hashlib
import io
import math
import re
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import optimiser as opt
import look as ui
from data_loader import load_bundled, load_workbook

APP = "Travel Media Optimiser"
NAVY, GREY = ui.BRAND["navy"], ui.OTHER
NAMES = {"bvod": "BVOD", "dm": "Direct mail", "ppc generic": "PPC generic", "ppc pmax": "PPC PMax", "svod": "SVOD", "tv": "TV"}

ui.setup_page(APP)


def pretty(channel):
    return NAMES.get(channel, channel[:1].upper() + channel[1:])


def m(x, dp=1):
    """£ in millions, or thousands when small."""
    if abs(x) < 0.5:
        return "£0"
    sign, a = "-" if x < 0 else "", abs(x)
    return f"{sign}£{a / 1e6:,.{dp}f}m" if a >= 1e6 else f"{sign}£{a / 1e3:,.0f}k"


def change(now, then):
    return now / then - 1 if then else None


def pounds_axis(top, low=0):
    """Tick settings in £m or £k, so axes read the same way as the headline figures."""
    raw = (top - low) / 6
    size = 10 ** math.floor(math.log10(raw))
    gap = min((k * size for k in (1, 2, 5, 10)), key=lambda g: abs(g - raw))
    ticks = [i * gap for i in range(int(top / gap) + 2)]
    div, unit = (1e6, "m") if top >= 1e6 else (1e3, "k")
    return dict(tickmode="array", tickvals=ticks, ticktext=[f"£{t / div:g}{unit}" if t else "£0" for t in ticks])


def named(model):
    """Swap the workbook's lower-case channel names for the ones people use."""
    model.curves.columns = [pretty(c) for c in model.curves.columns]
    model.channels.index = pd.Index([pretty(c) for c in model.channels.index], name="Channel")
    return model


@st.cache_data
def bundled():
    return {name: named(mo) for name, mo in load_bundled().items()}


@st.cache_data(ttl=3600, max_entries=5)
def from_upload(raw: bytes):
    return named(load_workbook(io.BytesIO(raw)))


ui.header(APP)
ui.hero("Where should the media budget go?",
        "Splits media spend across products and channels to bring in the most revenue, based on how each channel performed last year.",
        eyebrow="Travel marketing")


def product_name(filename, taken):
    """A product name from an uploaded file's name, kept unique."""
    base = re.sub(r"[_\-]+", " ", Path(filename).stem).strip()[:40] or "Product"
    name, i = base, 2
    while name in taken:
        name, i = f"{base} {i}", i + 1
    return name


def curve(x, y, points, height=400):
    """Line with labelled markers. points: (name, x, y, colour, text position)"""
    fig = go.Figure(go.Scatter(x=x, y=y, mode="lines", line=dict(color=NAVY, width=3),
                               hovertemplate="Spend £%{x:,.0f}<br>Media revenue £%{y:,.0f}<extra></extra>"))
    for name, px, py, colour, pos in points:
        fig.add_scatter(x=[px], y=[py], mode="markers+text", text=[name], textposition=pos, textfont=dict(color=ui.SUPPORT["ink"], size=14),
                        marker=dict(size=12, color=colour, line=dict(width=2, color="white")),
                        hovertemplate=name + "<br>Spend £%{x:,.0f}<br>Media revenue £%{y:,.0f}<extra></extra>")
    return ui.style(fig, height)


# ---------- Inputs ----------
uploads, bad_files, models = st.session_state.get("upload") or [], [], {}
for f in uploads:
    try:
        models[product_name(f.name, models)] = from_upload(f.getvalue())
    except opt.InputError as e:
        bad_files.append(f"{f.name}: {e}")
sample = not models
models = models or bundled()
data_key = hashlib.md5(b"".join(f.getvalue() for f in uploads)).hexdigest()[:8] if not sample else "sample"
if st.session_state.get("product") not in models:
    st.session_state.product = next(iter(models))
product = st.session_state.product
model = models[product]
data_id = f"{data_key}_{product}"  # saved scenarios belong to the data, so Reset inputs leaves them alone
resets = st.session_state.setdefault("resets", {})


def source(name):
    """Keys tie each input to its data and product, so switching product never mixes them up."""
    return f"{data_key}_{name}_{resets.get((data_key, name), 0)}"


src = source(product)
store = st.session_state.setdefault("store", {})  # inputs for every product, including those not on screen


def recall(name, default):
    """Streamlit forgets an input once it leaves the screen. Put back what this product last had."""
    key = f"{name}_{src}"
    if key not in st.session_state:
        st.session_state[key] = store.get(key, default)
    return key


def reset():
    """New keys give every input for this product, including the limits table, a clean start."""
    resets[(data_key, product)] = resets.get((data_key, product), 0) + 1


target, capped = None, True
with ui.search_panel():
    mode = ui.tab_choice("Optimise to", ["Spend a budget", "Hit a revenue target"], key=recall("mode", "Spend a budget"))
    by_target = mode == "Hit a revenue target"
    cols = st.columns([3, 3, 3, 2] if by_target else [3, 5, 2], vertical_alignment="bottom")
    cols[0].selectbox("Product", list(models), key="product")
    if by_target:
        target = cols[1].number_input("Total revenue target (£)", min_value=0.0, step=500_000.0, format="%.0f",
                                      key=recall("target", model.sales_target),
                                      help="Includes non-media revenue. Starts at roughly what last year brought in.")
    budget = cols[-2].number_input(f"Budget for {product} (£)", min_value=0.0, step=10_000.0, format="%.0f", key=recall("budget", model.budget))
    cols[-1].button("Reset inputs", type="primary", on_click=reset, **ui.full_width(st.button))
    if by_target:
        capped = st.checkbox("Don't spend more than the total budget", key=recall("cap", True),
                             help="Untick to see what the target would really cost.")
    with st.expander("Advanced settings (for analysts)"):
        a, b, c = st.columns(3, gap="large")
        non_media = a.number_input("Non-media revenue (£)", min_value=0.0, step=500_000.0, format="%.0f",
                                   key=recall("base", model.non_media),
                                   help="Revenue that would arrive without media. Held flat in every plan.")
        method = b.radio("Inflation method", [opt.COST, opt.WORKBOOK], key=recall("method", opt.COST),
                         captions=["Raises the cost of the same media", "Cuts revenue by the inflation rate, which is harsher"],
                         help="Makes no difference while inflation is 0%.")
        c.file_uploader("Load optimiser workbooks", type=["xlsm", "xlsx"], key="upload", accept_multiple_files=True,
                        help="One Excel optimiser per product. Each is named after its file. They replace the sample data for this session only. "
                             "Files are sent to the server running this app, so only load figures you are allowed to share.")
for name, value in [("mode", mode), ("budget", budget), ("base", non_media), ("method", method)] + (
        [("target", target), ("cap", capped)] if by_target else []):
    store[f"{name}_{src}"] = value
if sample:
    ui.notice("Sample data. These figures are invented and are only here to show how the app works.")
for text in bad_files:
    st.error(text)

with st.expander("New here? How to use this"):
    st.markdown("""
- Pick a **product** at the top. Every tab except Products then shows that product.
- **The plan** shows the best way to split its budget. Change the budget and it updates.
- **Products** compares every product, and shows how to split one budget across all of them.
- **Try a spend** answers "what would I get back for £X?", in total or for one channel.
- **Scenarios** lets you change the whole budget or one activity, such as TV, then save options and compare them.
- **Channel detail** has the full figures and an Excel download.
- **Limits** sets the least and most each channel can get. Changes only affect your own session.

Every figure is an estimate of revenue, not profit, based on how channels performed last year.
""")
messages = st.container()
tab_plan, tab_products, tab_try, tab_scen, tab_detail, tab_limits, tab_curves = st.tabs(
    ["The plan", "Products", "Try a spend", "Scenarios", "Channel detail", "Limits", "Curves"])

with tab_limits:
    ui.section(f"Channel limits: {product}", "limits", "Change any minimum, maximum or inflation rate and the plan updates straight away. "
                                           "A blank maximum lets the channel run to the end of its curve.")
    # The table keeps its own edits while on screen. On coming back to a product, start from what was last there.
    if st.session_state.get("limits_for") != src:
        st.session_state.limits_for = src
        st.session_state.limits_start = store.get(f"limits_{src}", model.channels.assign(
            last_year=model.channels["last_year"].round(), inflation=model.channels["inflation"] * 100))
        st.session_state.limits_visit = st.session_state.get("limits_visit", 0) + 1
    table = st.session_state.limits_start
    with ui.card("limits"):
        edited = st.data_editor(
            table, key=f"limits_{src}_{st.session_state.limits_visit}", height=(len(table) + 1) * 35 + 3, disabled=["Channel", "last_year"],
            column_config={
                "last_year": st.column_config.NumberColumn("Last year spend (£)", format="localized", step=1),
                "minimum": st.column_config.NumberColumn("Min spend (£)", format="localized", min_value=0, step=1),
                "maximum": st.column_config.NumberColumn("Max spend (£)", format="localized", min_value=0, step=1),
                "inflation": st.column_config.NumberColumn("Media inflation (%)", format="%.1f", min_value=-50.0, max_value=200.0, step=0.1),
            }, **ui.full_width(st.data_editor))

store[f"limits_{src}"] = edited.copy()

# ---------- Optimise ----------
last_year = model.channels["last_year"].fillna(0).astype(float)
try:
    curves = opt.apply_inflation(model.curves, edited["inflation"] / 100, method)
    lo, hi = opt.snap_limits(curves, edited["minimum"], edited["maximum"])
    result = opt.optimise(curves, lo, hi, budget=budget if capped else None,
                          media_target=None if target is None else target - non_media)
    frontier = opt.optimise(curves, lo, hi)
except opt.InputError as e:
    messages.error(f"{e} The other views will come back once this is fixed.")
    st.stop()

ly_rev = opt.revenue_at(curves, last_year)
ly_spend, spend, rev = last_year.sum(), result.spend.sum(), result.revenue.sum()
step = curves.index[1] - curves.index[0]
next_pound = opt.next_step_return(curves, result.spend)
plan = pd.DataFrame({
    "Last year spend": last_year, "Plan spend": result.spend, "Change": result.spend - last_year,
    "Share of spend": result.spend / spend if spend else 0.0, "Media revenue": result.revenue,
    "Return per £1": (result.revenue / result.spend).where(result.spend > 0, 0), "Return on next £1": next_pound,
})
plan["Limit"] = ["Fixed" if lo[c] == hi[c] else "At max" if result.spend[c] == hi[c]
                 else "At min" if result.spend[c] == lo[c] else "" for c in plan.index]
plan.index.name = "Channel"

# ---------- Results ----------
with messages:
    if result.target_met is True:
        st.success(f"Target reached with {m(spend, 2)} of media, {m(abs(spend - ly_spend), 2)} "
                   f"{'less' if spend < ly_spend else 'more'} than last year.")
    elif result.target_met is False:
        limit = "the budget" if capped and budget <= hi.sum() else "the channel maximums"
        st.warning(f"The target can't be reached within {limit}. {m(spend, 2)} of media gets to "
                   f"{m(rev + non_media)}, {m(target - rev - non_media)} short.")
    elif result.cap < budget:
        st.warning(f"The channel maximums only add up to {m(result.cap, 2)}, so {m(budget - result.cap, 2)} of the budget is unspent.")
    given_lo, given_hi = edited["minimum"].fillna(0), edited["maximum"].fillna(curves.index[-1]).clip(upper=curves.index[-1])
    if ((given_lo - lo).abs() > 0.5).any() or ((given_hi - hi).abs() > 0.5).any():
        st.info(f"The curves run in £{step:,.0f} steps, so minimums were rounded up and maximums down to fit.")
    bumpy = opt.non_concave(curves)
    if bumpy:
        st.warning(f"Returns rise with spend on part of the curve for {', '.join(bumpy)}. The step-by-step method may miss a better split.")

with tab_plan:
    ui.section(f"The plan: {product}", "plan", f"Set against last year's {m(ly_spend, 2)}. Both use the same estimate of what each channel brings in.")
    ui.kpi_row([
        dict(label="Media spend", value=m(spend, 2), change=change(spend, ly_spend), note="vs last year", good_when=None),
        dict(label="Revenue from media", value=m(rev), change=change(rev, ly_rev.sum()), note=f"vs {m(ly_rev.sum())} last year"),
        dict(label="Total revenue", value=m(rev + non_media), note=f"Includes {m(non_media)} non-media"),
        dict(label="Return per £1", value=f"£{rev / spend if spend else 0:.2f}", change=change(rev / spend if spend else 0, ly_rev.sum() / ly_spend if ly_spend else 0),
             note=f"vs £{ly_rev.sum() / ly_spend if ly_spend else 0:.2f} last year"),
    ])

    # A capped channel worth more than the best channel that still has room is costing revenue.
    at_max = result.spend >= hi
    room = next_pound[~at_max].max()
    held = next_pound[at_max & (next_pound > room)].sort_values(ascending=False) if pd.notna(room) else next_pound[:0]
    if len(held):
        top = held.index[0]
        others = "" if len(held) == 1 else f" The same goes for {' and '.join(held.index[1:])}."
        ui.insight(f"{top} is held back by its maximum",
                   f"The next £1 on {top} would return £{held.iloc[0]:.2f}, against £{room:.2f} for the best channel "
                   f"that still has room.{others} Raise a maximum in the Limits view to see the effect.")

    moves = result.spend - last_year
    up, down = moves.idxmax(), moves.idxmin()
    title = (f"{up} gains the most and {down} gives up the most" if moves[up] > 0 > moves[down]
             else "Plan against last year by channel")
    with ui.card("split"):
        ui.card_head(title, "Plan against last year's channel split")
        measure = ui.tab_choice("Show", ["Spend", "Media revenue", "Return per £1"], key="measure")
        ly_roi = (ly_rev / last_year).where(last_year > 0, 0)
        roi = (result.revenue / result.spend).where(result.spend > 0, 0)
        now, then, fmt = {"Spend": (result.spend, last_year, lambda v: m(v, 2)), "Media revenue": (result.revenue, ly_rev, m),
                          "Return per £1": (roi, ly_roi, lambda v: f"£{v:.2f}")}[measure]
        order = result.spend.sort_values().index  # same order for all three views
        fig = go.Figure()
        for name, vals, colour in [("Last year", then, GREY), ("Plan", now, NAVY)]:
            fig.add_bar(y=list(order), x=[vals[c] for c in order], orientation="h", name=name, marker_color=colour,
                        text=[fmt(vals[c]) for c in order], textposition="outside", cliponaxis=False,
                        textfont=dict(color=ui.SUPPORT["ink"], size=13),
                        hovertemplate="%{y}<br>" + name + ": %{text}<extra></extra>")
        ui.style(fig, 48 + 46 * len(order), legend=True)
        fig.update_layout(bargap=0.3, bargroupgap=0.08, margin=dict(r=64))
        fig.update_xaxes(visible=False)
        fig.update_yaxes(showgrid=False, ticksuffix="  ", tickfont=dict(color=ui.SUPPORT["ink"], size=14))
        st.plotly_chart(fig, key="chart_split", config={"displayModeBar": False}, **ui.full_width(st.plotly_chart))

with tab_detail:
    ui.section(f"Channel detail: {product}", "detail", "What each channel gets, what it brings back, and what the next £1 would earn.")
    with ui.card("plan"):
        st.dataframe(plan.style.format({
            "Last year spend": "£{:,.0f}", "Plan spend": "£{:,.0f}", "Change": lambda v: f"{'-' if v < 0 else '+'}£{abs(v):,.0f}",
            "Share of spend": "{:.1%}", "Media revenue": "£{:,.0f}", "Return per £1": "£{:.2f}", "Return on next £1": "£{:.2f}"}, na_rep="end of curve"),
            height=(len(plan) + 1) * 35 + 3, **ui.full_width(st.dataframe))
        st.caption("Return on next £1 ignores the channel's maximum.")
        inputs = pd.DataFrame([
            ("Product", product),
            ("Optimise to", mode), ("Total budget", budget), ("Budget cap applied", capped),
            ("Revenue target", target if target is not None else "n/a"), ("Non-media revenue", non_media),
            ("Inflation method", method)], columns=["Input", "Value"]).astype({"Value": object})
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as xl:
            plan.to_excel(xl, sheet_name="Plan")
            edited.rename(columns={"inflation": "inflation_pct"}).to_excel(xl, sheet_name="Channel limits")
            inputs.to_excel(xl, sheet_name="Inputs", index=False)
            result.steps.to_excel(xl, sheet_name="Steps", index=False)
        st.download_button("Download plan (Excel)", buf.getvalue(), f"media_plan_{product.lower().replace(' ', '_')}.xlsx", type="primary")

# ---------- Products ----------
def product_view(name):
    """One product's curves, limits and last year, using whatever has been set for it on the other tabs."""
    mo, key = models[name], source(name)
    table = store.get(f"limits_{key}", mo.channels.assign(inflation=mo.channels["inflation"] * 100))
    c = opt.apply_inflation(mo.curves, table["inflation"] / 100, store.get(f"method_{key}", opt.COST))
    low, high = opt.snap_limits(c, table["minimum"], table["maximum"])
    ly = mo.channels["last_year"].fillna(0).astype(float)
    return dict(curves=c, lo=low, hi=high, last_year=ly, ly_rev=opt.revenue_at(c, ly), non_media=store.get(f"base_{key}", mo.non_media))


with tab_products:
    views = {}
    for name in models:
        try:
            views[name] = product_view(name)
        except opt.InputError as e:
            st.warning(f"{name} is left out: {e}")
    ui.section("Products", "products", "How much of each product's revenue comes from media, and where the next £1 works hardest.")
    was = pd.DataFrame({n: dict(spend=v["last_year"].sum(), media=v["ly_rev"].sum(), base=v["non_media"]) for n, v in views.items()}).T
    was["share"] = was["media"] / (was["media"] + was["base"])
    order = (was["media"] + was["base"]).sort_values().index

    with ui.card("product_mix"):
        lead = was["share"].idxmax()
        ui.card_head(f"{lead} leans on media the most: {was['share'].max():.0%} of its revenue" if len(was) > 1
                     else f"Media brings in {was['share'].max():.0%} of {lead} revenue",
                     "Last year's revenue, split into what media brought in and what would have come anyway")
        fig = go.Figure()
        for label, col, colour, ink in [("From media", "media", NAVY, "#fff"), ("Without media", "base", ui.BRAND["aqua"], NAVY)]:
            fig.add_bar(y=list(order), x=[was.loc[n, col] for n in order], orientation="h", name=label, width=0.55,
                        marker=dict(color=colour, line=dict(color="#fff", width=2)), text=[m(was.loc[n, col]) for n in order],
                        textposition="auto", insidetextanchor="middle", insidetextfont=dict(color=ink, size=14),
                        outsidetextfont=dict(color=ui.SUPPORT["ink"], size=14), hovertemplate="%{y}<br>" + label + ": %{text}<extra></extra>")
        ui.style(fig, 60 + 54 * len(order), legend=True)
        fig.update_layout(barmode="stack", barcornerradius=0, legend_traceorder="normal")
        fig.update_xaxes(visible=False)
        fig.update_yaxes(showgrid=False, ticksuffix="  ", tickfont=dict(color=ui.SUPPORT["ink"], size=14))
        st.plotly_chart(fig, key="chart_mix", config={"displayModeBar": False}, **ui.full_width(st.plotly_chart))

    if len(views) < 2:
        st.info("Load a workbook for a second product to split one budget across them.")
    elif len({v["curves"].index[1] - v["curves"].index[0] for v in views.values()}) > 1:
        st.warning("These products use curves with different spend steps, so one budget can't be split across them.")
    else:
        # Treat every product and channel pair as its own channel, then use the same optimiser.
        joined = pd.concat({n: v["curves"] for n, v in views.items()}, axis=1).ffill()
        joined.columns = joined.columns.to_flat_index()

        def stack(part):
            out = pd.concat({n: v[part] for n, v in views.items()})
            out.index = out.index.to_flat_index()
            return out

        all_lo, all_hi, all_ly, all_rev = stack("lo"), stack("hi"), stack("last_year"), stack("ly_rev")
        ui.section("One budget, every product", "portfolio", "Splits a single budget across all products and channels, within the limits set for each.")
        with ui.card("portfolio"):
            a, b = st.columns([2, 3], vertical_alignment="bottom", gap="large")
            pot = a.number_input("Budget across all products (£)", min_value=0.0, value=float(round(all_ly.sum(), -4)), step=100_000.0,
                                 format="%.0f", key=f"pot_{data_key}")
            b.caption(f"The channel limits allow {m(all_lo.sum(), 2)} to {m(all_hi.sum(), 2)}. Last year was {m(all_ly.sum(), 2)}.")
            if not all_lo.sum() <= pot <= all_hi.sum():
                st.warning(f"The channel limits only allow {m(all_lo.sum(), 2)} to {m(all_hi.sum(), 2)} in total. Change the limits for a product to go further.")
            else:
                best_all = opt.optimise(joined, all_lo, all_hi, budget=pot)
                used, got = best_all.spend.sum(), best_all.revenue.sum()
                ui.kpi_row([
                    dict(label="Media spend", value=m(used, 2), change=change(used, all_ly.sum()), note=f"vs {m(all_ly.sum(), 2)} last year", good_when=None),
                    dict(label="Revenue from media", value=m(got), change=change(got, all_rev.sum()), note=f"vs {m(all_rev.sum())} last year"),
                    dict(label="Total revenue", value=m(got + was["base"].sum()), note=f"Includes {m(was['base'].sum())} non-media"),
                    dict(label="Return per £1", value=f"£{got / used if used else 0:.2f}", note="Average across the spend"),
                ])
                by = pd.DataFrame({"Last year spend": was["spend"],
                                   "Best spend": best_all.spend.groupby(lambda k: k[0]).sum(),
                                   "Last year revenue": was["media"],
                                   "Best revenue": best_all.revenue.groupby(lambda k: k[0]).sum()}).loc[list(views)]
                by["Change in spend"] = by["Best spend"] - by["Last year spend"]
                extra = opt.next_step_return(joined, best_all.spend).where(best_all.spend < all_hi)
                by["Return on next £1"] = extra.groupby(lambda k: k[0]).max()
                up, down = by["Change in spend"].idxmax(), by["Change in spend"].idxmin()
                ui.card_head(f"Move money towards {up} and away from {down}" if by["Change in spend"].max() > 5000 and by["Change in spend"].min() < -5000
                             else "Best split by product", "Media spend by product, last year against the best split")
                show = by["Best spend"].sort_values().index
                fig = go.Figure()
                for label, col, colour in [("Last year", "Last year spend", GREY), ("Best split", "Best spend", NAVY)]:
                    fig.add_bar(y=list(show), x=[by.loc[n, col] for n in show], orientation="h", name=label, marker_color=colour,
                                text=[m(by.loc[n, col], 2) for n in show], textposition="outside", cliponaxis=False,
                                textfont=dict(color=ui.SUPPORT["ink"], size=13), hovertemplate="%{y}<br>" + label + ": %{text}<extra></extra>")
                ui.style(fig, 60 + 56 * len(show), legend=True)
                fig.update_layout(bargap=0.3, bargroupgap=0.08, margin=dict(r=64))
                fig.update_xaxes(visible=False)
                fig.update_yaxes(showgrid=False, ticksuffix="  ", tickfont=dict(color=ui.SUPPORT["ink"], size=14))
                st.plotly_chart(fig, key="chart_portfolio", config={"displayModeBar": False}, **ui.full_width(st.plotly_chart))
                st.dataframe(by.rename_axis("Product").style.format({
                    "Last year spend": "£{:,.0f}", "Best spend": "£{:,.0f}", "Last year revenue": lambda v: m(v, 1), "Best revenue": lambda v: m(v, 1),
                    "Change in spend": lambda v: f"{'-' if v < 0 else '+'}£{abs(v):,.0f}", "Return on next £1": "£{:.2f}"}, na_rep="At max"),
                    column_config={"Product": st.column_config.TextColumn(width="medium")}, **ui.full_width(st.dataframe))
                grid = best_all.spend.copy()
                grid.index = pd.MultiIndex.from_tuples(grid.index)
                st.markdown("**Best spend by product and channel**")
                grid = grid.unstack(0).reindex(columns=list(views)).rename_axis("Channel")
                st.dataframe(grid.map(lambda v: "–" if pd.isna(v) else f"£{v:,.0f}"), height=(len(grid) + 1) * 35 + 3, **ui.full_width(st.dataframe))
                st.caption("Each product is treated on its own. Advertising for one product often lifts others too, especially TV, and that isn't counted here.")

# ---------- Try a spend ----------
TOTAL, ONE, OWN = "A total budget", "One channel", "My own split"


def against(now, then, name):
    return dict(change=change(now, then), note=f"vs {name}")


with tab_try:
    ui.section(f"Try a spend: {product}", "try", "Type in an amount and see the revenue you could expect back. Nothing here changes the plan.")
    with ui.card("try"):
        kind = ui.tab_choice("What to try", [TOTAL, ONE, OWN], key=f"kind_{src}")

        if kind == TOTAL:
            a, b = st.columns([2, 3], vertical_alignment="bottom", gap="large")
            amount = a.number_input("Total media spend (£)", min_value=0.0, max_value=float(curves.index[-1] * len(curves.columns)),
                                    value=min(model.budget, float(curves.index[-1] * len(curves.columns))), step=100_000.0, format="%.0f", key=f"try_total_{src}")
            keep = b.checkbox(f"Keep to the channel limits ({m(lo.sum(), 2)} to {m(hi.sum(), 2)} in total)", value=True, key=f"try_keep_{src}")
            if keep and not lo.sum() <= amount <= hi.sum():
                st.warning(f"The channel limits only allow {m(lo.sum(), 2)} to {m(hi.sum(), 2)}. Untick the box to try {m(amount, 2)} without them.")
            else:
                free = pd.Series(0.0, index=curves.columns)
                trial = opt.optimise(curves, lo if keep else free, hi if keep else free + curves.index[-1], budget=amount)
                got = trial.revenue.sum()
                used = trial.spend.sum()
                ui.kpi_row([
                    dict(label="You spend", value=m(used, 2), good_when=None, **against(used, ly_spend, f"{m(ly_spend, 2)} last year")),
                    dict(label="You get back", value=m(got), **against(got, ly_rev.sum(), f"{m(ly_rev.sum())} last year")),
                    dict(label="Return per £1", value=f"£{got / used if used else 0:.2f}", note="Average across the spend"),
                    dict(label="Total revenue", value=m(got + non_media), note=f"Includes {m(non_media)} non-media"),
                ])
                if amount - used > 0.5:
                    st.caption(f"The curves run in £{step:,.0f} steps, so £{amount - used:,.0f} is left over.")
                split = trial.spend[trial.spend > 0].sort_values(ascending=False)
                st.markdown("**Best split:** " + ", ".join(f"{c} {m(v, 2)}" for c, v in split.items()) + "." if len(split) else "")
                if not keep:
                    st.caption("Without the limits the split can move a long way from last year, where the curves are less certain.")

        elif kind == ONE:
            a, b = st.columns(2, gap="large")
            pick = a.selectbox("Channel", list(curves.columns), index=list(curves.columns).index(result.spend.idxmax()), key=f"try_channel_{src}")
            amount = b.number_input(f"Spend on {pick} (£)", min_value=0.0, max_value=float(curves.index[-1]), value=float(round(last_year[pick])),
                                    step=10_000.0, format="%.0f", key=f"try_one_{pick}_{src}",
                                    help="Starts at last year's spend. The curves stop at £" + f"{curves.index[-1]:,.0f}.")
            at = last_year.copy()
            at[pick] = amount
            got = opt.revenue_at(curves, at)[pick]
            extra = opt.next_step_return(curves, at)[pick]
            was, was_rev = last_year[pick], ly_rev[pick]
            ui.kpi_row([
                dict(label="You spend", value=m(amount, 2), good_when=None, **against(amount, was, f"{m(was, 2)} last year")),
                dict(label="You get back", value=m(got, 2), **against(got, was_rev, f"{m(was_rev, 2)} last year")),
                dict(label="Return per £1", value=f"£{got / amount if amount else 0:.2f}", note="Average across the spend"),
                dict(label="Return on the next £1", value="n/a" if pd.isna(extra) else f"£{extra:.2f}",
                     note="End of the curve" if pd.isna(extra) else "What a bit more would earn"),
            ])
            if abs(amount - was) >= 1:
                more, gain = amount - was, got - was_rev
                st.markdown(f"**{m(abs(more), 2)} {'more' if more > 0 else 'less'}** than last year brings in "
                            f"**{m(abs(gain), 2)} {'more' if gain > 0 else 'less'}**, or £{gain / more:.2f} for each £1 {'added' if more > 0 else 'cut'}.")
            if not lo[pick] <= amount <= hi[pick]:
                st.caption(f"This is outside the {m(lo[pick], 2)} to {m(hi[pick], 2)} limits set for {pick}. "
                           "The further from last year's spend, the less certain the curve.")

        else:
            begin = st.radio("Start from", ["Last year's spend", "The plan"], horizontal=True, key=f"begin_{src}")
            start = last_year.round() if begin == "Last year's spend" else result.spend
            left, right_col = st.columns([2, 3], gap="large")
            with left:
                mine = st.data_editor(
                    pd.DataFrame({"spend": start}).rename_axis("Channel"), key=f"own_{begin}_{src}", disabled=["Channel"],
                    height=(len(start) + 1) * 35 + 3,
                    column_config={"spend": st.column_config.NumberColumn("Your spend (£)", format="localized", min_value=0,
                                                                          max_value=float(curves.index[-1]), step=1)},
                    **ui.full_width(st.data_editor))["spend"].fillna(0)
            back = opt.revenue_at(curves, mine)
            total, got = mine.sum(), back.sum()
            with right_col:
                st.dataframe(pd.DataFrame({"You get back": back, "Return per £1": (back / mine).where(mine > 0, 0),
                                           "Against last year": back - ly_rev}).rename_axis("Channel").style.format({
                    "You get back": "£{:,.0f}", "Return per £1": "£{:.2f}",
                    "Against last year": lambda v: "£0" if abs(v) < 50 else f"{'-' if v < 0 else '+'}£{abs(v):,.0f}"}),
                    height=(len(start) + 1) * 35 + 3, **ui.full_width(st.dataframe))
            ui.kpi_row([
                dict(label="You spend", value=m(total, 2), good_when=None, **against(total, ly_spend, f"{m(ly_spend, 2)} last year")),
                dict(label="You get back", value=m(got), **against(got, ly_rev.sum(), f"{m(ly_rev.sum())} last year")),
                dict(label="Return per £1", value=f"£{got / total if total else 0:.2f}", note="Average across the spend"),
                dict(label="Total revenue", value=m(got + non_media), note=f"Includes {m(non_media)} non-media"),
            ])
            if lo.sum() <= total <= hi.sum():
                gap = opt.optimise(curves, lo, hi, budget=total).revenue.sum() - got
                if gap > 50_000:
                    st.markdown(f"The best split of the same {m(total, 2)} within the channel limits would bring in **{m(gap, 2)} more**.")
                elif gap < -50_000:
                    st.markdown(f"This beats the best split within the channel limits by **{m(-gap, 2)}**, because it goes outside them.")
                else:
                    st.markdown("This is about as good as the best split within the channel limits.")

# ---------- Scenarios ----------
BEST, SAME, TYPED = "Best split", "Same mix as last year", "I'll type it"
WHOLE, ACTIVITY = "The whole budget", "One activity"
HOLD, SHARE = "Keep them as they are", "Share the difference across them"


def move_activity(start, activity, pct, rest):
    """Spend by channel after moving one activity by pct. The others stay put, or absorb the difference in proportion."""
    out = start.copy()
    out[activity] = start[activity] * (1 + pct / 100)
    others = start.drop(activity)
    if rest == SHARE and others.sum() > 0:
        left = others.sum() - (out[activity] - start[activity])
        if left < 0:
            raise opt.InputError(f"There isn't enough in the other channels to fund {pct:+g}% on {activity}.")
        out[others.index] = others * left / others.sum()
    over = out[out > curves.index[-1]]
    if len(over):
        raise opt.InputError(f"That puts more than {m(curves.index[-1], 2)} into {over.index[0]}, which is as far as the estimates go.")
    return out


def swing_chart(labels, values, texts, colours, key):
    """Bars either side of zero, first label at the top."""
    fig = go.Figure(go.Bar(y=labels[::-1], x=values[::-1], orientation="h", width=0.58, marker_color=colours[::-1], text=texts[::-1],
                           textposition="outside", cliponaxis=False, textfont=dict(color=ui.SUPPORT["ink"], size=14),
                           hovertemplate="%{y}: %{text}<extra></extra>"))
    ui.style(fig, 36 + 40 * len(labels))
    low, high = min(min(values), 0), max(max(values), 0)
    pad = max(high - low, 1e-9) * 0.5
    fig.update_xaxes(visible=False, range=[low - (pad if low < 0 else 0), high + (pad if high > 0 else 0)])
    fig.update_yaxes(type="category", showgrid=False, ticksuffix="  ", tickfont=dict(color=ui.SUPPORT["ink"], size=14))
    fig.add_vline(x=0, line_color=ui.OTHER, line_width=1)
    st.plotly_chart(fig, key=key, config={"displayModeBar": False}, **ui.full_width(st.plotly_chart))


def activity_views(start, activity, pct, begin):
    """How far one activity can move, and the same move made on every activity in turn."""
    base = opt.revenue_at(curves, start)
    left, right_col = st.columns(2, gap="medium")
    with left, ui.card("scenario_ladder"):
        ui.card_head(f"{activity}, up and down", f"Change in revenue from {begin}, with the other channels left alone")
        steps = [p for p in (-50, -25, -10, 10, 25, 50) if start[activity] * (1 + p / 100) <= curves.index[-1]]
        gains = [opt.revenue_at(curves, move_activity(start, activity, p, HOLD))[activity] - base[activity] for p in steps]
        swing_chart([f"{p:+d}%" for p in steps], gains, [f"<b>{'+' if g > 0 else ''}{m(g, 2)}</b>" for g in gains], [NAVY] * len(steps), "chart_ladder")
        st.caption(f"{activity} starts at {m(start[activity], 2)}.")
    with right_col, ui.card("scenario_every"):
        rows = {}
        for ch in curves.columns:
            moved = start[ch] * pct / 100
            if abs(moved) >= 1 and start[ch] + moved <= curves.index[-1]:
                rows[ch] = (opt.revenue_at(curves, move_activity(start, ch, pct, HOLD))[ch] - base[ch]) / moved
        rate = pd.Series(rows, dtype=float).sort_values(ascending=False)
        if len(rate):
            most, least = rate.index[0], rate.index[-1]
            ui.card_head(f"{'Adding to' if pct > 0 else 'Cutting'} {most} {'earns' if pct > 0 else 'costs'} the most, {least} the least",
                         f"Revenue {'gained for each £1 added' if pct > 0 else 'lost for each £1 cut'} if each activity moved by {pct:+g}%")
            swing_chart(list(rate.index), list(rate), [f"<b>£{v:.2f}</b>" for v in rate],
                        [ui.BRAND["teal"] if ch == activity else NAVY for ch in rate.index], "chart_every")


def run_scenario(sc):
    """Spend and revenue by channel, worked out afresh so every scenario uses the current limits and settings."""
    c = curves
    if sc["prices"]:
        c = opt.apply_inflation(curves, pd.Series(sc["prices"] / 100, index=curves.columns), method)
    if sc["split"] == BEST:
        if sc["keep"] and sc["total"] < lo.sum():
            raise opt.InputError(f"{m(sc['total'], 2)} is below the {m(lo.sum(), 2)} the channel limits need.")
        if sc["keep"] and sc["total"] > hi.sum():
            raise opt.InputError(f"{m(sc['total'], 2)} is above the {m(hi.sum(), 2)} the channel limits allow.")
        none, full = lo * 0, hi * 0 + curves.index[-1]
        trial = opt.optimise(c, lo if sc["keep"] else none, hi if sc["keep"] else full, budget=sc["total"])
        return trial.spend, trial.revenue
    amounts = pd.Series(sc["spend"], dtype=float) if sc["split"] == TYPED else last_year * (sc["total"] / ly_spend if ly_spend else 0)
    if (amounts > curves.index[-1]).any():
        raise opt.InputError(f"That puts more than {m(curves.index[-1], 2)} into one channel, which is as far as the estimates go.")
    return amounts, opt.revenue_at(c, amounts)


with tab_scen:
    ui.section(f"Scenarios: {product}", "scenarios", "Build a few options, give each a name and compare what they bring back.")
    saved = st.session_state.setdefault(f"scenarios_{data_id}", [])
    turn = st.session_state.setdefault("scenario_turn", 0)  # new keys after each save, so the form clears
    add = examples = False
    with ui.card("scenario_form"):
        scope = ui.tab_choice("What to change", [WHOLE, ACTIVITY], key=f"sc_scope_{src}")
        if scope == WHOLE:
            a, b, c = st.columns([3, 2, 2], gap="medium")
            name = a.text_input("Scenario name", placeholder="For example: Cut TV, grow PMax", max_chars=40, key=f"sc_name_{src}_{turn}")
            split = b.selectbox("How to split the money", [BEST, SAME, TYPED], key="sc_split")
            prices = c.number_input("Media prices change by (%)", min_value=-50.0, max_value=100.0, value=0.0, step=1.0, format="%.1f",
                                    key=f"sc_prices_{src}_{turn}", help="5 means the same media costs 5% more than last year, in every channel.")
            new = dict(split=split, prices=prices, keep=True)
            if split == TYPED:
                typed = st.data_editor(pd.DataFrame({"spend": last_year.round()}).rename_axis("Channel").T, key=f"sc_typed_{src}_{turn}", hide_index=True,
                                       column_config={ch: st.column_config.NumberColumn(ch, format="localized", min_value=0,
                                                                                        max_value=float(curves.index[-1]), step=1) for ch in curves.columns},
                                       **ui.full_width(st.data_editor))
                new["spend"] = typed.loc["spend"].fillna(0).astype(float).to_dict()
                new["total"] = sum(new["spend"].values())
                st.caption(f"Starts at last year's spend. Your total: {m(new['total'], 2)}.")
            else:
                a, b = st.columns([3, 4], vertical_alignment="bottom", gap="medium")
                new["total"] = a.number_input("Total media spend (£)", min_value=0.0, max_value=float(curves.index[-1] * len(curves.columns)),
                                              value=min(model.budget, float(curves.index[-1] * len(curves.columns))), step=100_000.0, format="%.0f", key=f"sc_total_{src}_{turn}")
                if split == BEST:
                    new["keep"] = b.checkbox("Keep to the channel limits", value=True, key=f"sc_keep_{src}_{turn}",
                                             help=f"With the limits on, the total has to be between {m(lo.sum(), 2)} and {m(hi.sum(), 2)}.")
            a, b, _ = st.columns([2, 2, 3])
            add = a.button("Save scenario", type="primary", key="sc_add", **ui.full_width(st.button))
            examples = b.button("Add three examples", key="sc_examples", **ui.full_width(st.button))
        else:
            a, b, c = st.columns([3, 2, 2], gap="medium")
            activity = a.selectbox("Activity", list(curves.columns), index=list(curves.columns).index(last_year.idxmax()), key=f"sc_activity_{src}")
            pct = b.number_input("Change its spend by (%)", min_value=-100.0, max_value=300.0, value=-20.0, step=5.0, format="%.0f", key=f"sc_pct_{src}",
                                 help="-100 switches it off. 100 doubles it.")
            begin = c.selectbox("Starting from", ["Last year", "The plan"], key=f"sc_begin_{src}")
            a, b = st.columns([3, 4], gap="medium", vertical_alignment="bottom")
            name = a.text_input("Scenario name", placeholder=f"{activity} {pct:+g}%", max_chars=40, key=f"sc_act_name_{src}_{turn}")
            rest = b.radio("What happens to the other channels?", [HOLD, SHARE], horizontal=True, key=f"sc_rest_{src}",
                           help="Sharing the difference keeps the total the same: a cut is spread across the other channels, and an increase is taken from them.")
            start = last_year if begin == "Last year" else result.spend
            try:
                moved = move_activity(start, activity, pct, rest)
                was_back, now_back = opt.revenue_at(curves, start), opt.revenue_at(curves, moved)
                gap, extra = now_back.sum() - was_back.sum(), moved.sum() - start.sum()
                ui.kpi_row([
                    dict(label=f"{activity} spend", value=m(moved[activity], 2), change=change(moved[activity], start[activity]),
                         note=f"vs {m(start[activity], 2)}", good_when=None),
                    dict(label=f"{activity} revenue", value=m(now_back[activity], 2), change=change(now_back[activity], was_back[activity]),
                         note=f"vs {m(was_back[activity], 2)}"),
                    dict(label="All media spend", value=m(moved.sum(), 2), change=change(moved.sum(), start.sum()), note=f"vs {m(start.sum(), 2)}", good_when=None),
                    dict(label="All media revenue", value=m(now_back.sum(), 2), change=change(now_back.sum(), was_back.sum()), note=f"vs {m(was_back.sum(), 2)}"),
                ])
                if abs(extra) >= 1 and rest == HOLD:
                    st.markdown(f"This {'adds' if extra > 0 else 'saves'} **{m(abs(extra), 2)}** of spend and {'gains' if gap > 0 else 'loses'} "
                                f"**{m(abs(gap), 2)}** of revenue, or £{gap / extra:.2f} for each £1 {'added' if extra > 0 else 'saved'}.")
                elif rest == SHARE and abs(gap) >= 1:
                    st.markdown(f"For the same total spend, this {'gains' if gap > 0 else 'loses'} **{m(abs(gap), 2)}** of revenue.")
                a, _ = st.columns([2, 5])
                if a.button("Save scenario", type="primary", key="sc_add_activity", **ui.full_width(st.button)):
                    label = name.strip() or f"{activity} {pct:+g}%" + (", total held" if rest == SHARE else "") + (" from the plan" if begin == "The plan" else "")
                    if label in {x["name"] for x in saved} | {"Last year", "The plan"}:
                        st.error(f"There is already a scenario called {label}. Pick another name.")
                    else:
                        saved.append(dict(name=label, split=TYPED, prices=0.0, keep=False, total=float(moved.sum()), spend=moved.to_dict(),
                                          how=f"{activity} {pct:+g}% on {begin.lower()}" + (", others adjusted" if rest == SHARE else "")))
                        st.session_state.scenario_turn += 1
                        st.rerun()
            except opt.InputError as e:
                st.error(str(e))
    if scope == ACTIVITY and pct:
        activity_views(start, activity, pct, begin.lower())

    taken = {x["name"] for x in saved} | {"Last year", "The plan"}
    if add:
        new["name"] = name.strip() or next(f"Scenario {i}" for i in range(1, 999) if f"Scenario {i}" not in taken)
        try:
            if new["name"] in taken:
                raise opt.InputError(f"There is already a scenario called {new['name']}. Pick another name.")
            run_scenario(new)
            saved.append(new)
            st.session_state.scenario_turn += 1
            st.rerun()
        except opt.InputError as e:
            st.error(str(e))
    if examples:
        for label, total, move in [("Budget cut 10%", 0.9, 0.0), ("Budget up 10%", 1.1, 0.0), ("Prices up 5%", 1.0, 5.0)]:
            if label not in taken:
                saved.append(dict(name=label, split=BEST, prices=move, keep=True, total=round(ly_spend * total, -4)))
        st.rerun()

    runs, broken = {"Last year": (last_year, ly_rev), "The plan": (result.spend, result.revenue)}, []
    for x in saved:
        try:
            runs[x["name"]] = run_scenario(x)
        except opt.InputError as e:
            broken.append(f"{x['name']}: {e}")
    for text in broken:
        st.warning(f"{text} Left out of the comparison.")
    how = {"Last year": "Actual spend", "The plan": "Best split"} | {
        x["name"]: x.get("how") or x["split"].replace("I'll type it", "Typed in") + (f", prices {x['prices']:+g}%" if x["prices"] else "") for x in saved}
    compare = pd.DataFrame([{
        "Scenario": n, "How it is split": how[n], "Media spend": sp.sum(), "Spend change": sp.sum() - ly_spend,
        "Revenue from media": rv.sum(), "Revenue change": rv.sum() - ly_rev.sum(),
        "Return per £1": rv.sum() / sp.sum() if sp.sum() else 0.0} for n, (sp, rv) in runs.items()]).set_index("Scenario")

    def plus(v):
        return "£0" if abs(v) < 0.5 else ("+" if v > 0 else "") + m(v, 2)

    others = compare.drop("Last year")
    best = others["Revenue change"].idxmax()
    lead = others.loc[best, "Revenue change"]
    with ui.card("scenario_chart"):
        ui.card_head(f"{best} brings in the most: {m(lead)} more than last year" if lead > 0 else "No option here beats last year's revenue",
                     "Change in revenue from media against last year, with the change in spend beside it")
        shown = others.iloc[::-1]
        fig = go.Figure(go.Bar(
            y=list(shown.index), x=shown["Revenue change"], orientation="h", width=0.55,
            marker_color=[ui.BRAND["teal"] if n == "The plan" else NAVY for n in shown.index],
            text=[f"<b>{plus(v)}</b>  {'for the same spend' if abs(d) < 5000 else f"with {m(abs(d))} {'more' if d > 0 else 'less'} spend"}" for v, d in zip(shown["Revenue change"], shown["Spend change"])],
            textposition="outside", cliponaxis=False, textfont=dict(color=ui.SUPPORT["ink"], size=14),
            hovertemplate="%{y}: %{text}<extra></extra>"))
        ui.style(fig, 40 + 52 * len(shown))
        # Room on both sides for the labels, which sit outside the bars.
        low, high = min(shown["Revenue change"].min(), 0), max(shown["Revenue change"].max(), 0)
        room_for_text = max(high - low, 1) * 0.55
        fig.update_xaxes(visible=False, range=[low - (room_for_text if low < 0 else 0), high + room_for_text])
        fig.add_vline(x=0, line_color=ui.OTHER, line_width=1)
        fig.update_yaxes(showgrid=False, ticksuffix="  ", tickfont=dict(color=ui.SUPPORT["ink"], size=14))
        st.plotly_chart(fig, key="chart_scenarios", config={"displayModeBar": False}, **ui.full_width(st.plotly_chart))

    with ui.card("scenario_table"):
        ui.card_head("Side by side", "Totals first, then what each channel gets")
        st.dataframe(compare.style.format({"Media spend": lambda v: m(v, 2), "Spend change": plus, "Revenue from media": lambda v: m(v, 1),
                                           "Revenue change": plus, "Return per £1": "£{:.2f}"}),
                     column_config={"Scenario": st.column_config.TextColumn(width="medium"),
                                    "How it is split": st.column_config.TextColumn(width="medium")}, **ui.full_width(st.dataframe))
        by_channel = pd.DataFrame({n: sp for n, (sp, _) in runs.items()}).rename_axis("Channel")
        st.dataframe(by_channel.style.format("£{:,.0f}"), height=(len(by_channel) + 1) * 35 + 3, **ui.full_width(st.dataframe))
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as xl:
            compare.to_excel(xl, sheet_name="Compare")
            by_channel.to_excel(xl, sheet_name="Spend by channel")
            pd.DataFrame({n: rv for n, (_, rv) in runs.items()}).rename_axis("Channel").to_excel(xl, sheet_name="Revenue by channel")
        a, b, c = st.columns([2, 2, 1], vertical_alignment="bottom")
        a.download_button("Download comparison (Excel)", buf.getvalue(), f"media_scenarios_{product.lower().replace(' ', '_')}.xlsx", type="primary", **ui.full_width(st.download_button))
        if saved:
            gone = b.selectbox("Remove a scenario", [x["name"] for x in saved], key=f"sc_gone_{len(saved)}_{src}_{turn}")
            if c.button("Remove", key="sc_remove", **ui.full_width(st.button)):
                st.session_state[f"scenarios_{data_id}"] = [x for x in saved if x["name"] != gone]
                st.rerun()
        st.caption("Scenarios last until you close or refresh the page, so download the comparison to keep it.")

# ---------- Curves ----------
with tab_curves:
    ui.section(f"Curves: {product}", "curves", "Each extra £1 brings in a bit less than the one before. These show how quickly that happens.")
    left, right_col = st.columns(2, gap="medium")
    with left:
        x = [lo.sum(), *frontier.steps["total_spend"]]
        y = [frontier.revenue.sum() - frontier.steps["step_revenue"].sum(), *frontier.steps["media_revenue"]]
        fig = curve(x, y, [("Last year", ly_spend, ly_rev.sum(), GREY, "bottom right"), ("Plan", spend, rev, NAVY, "top left")])
        fig.update_xaxes(title="Total media spend", **pounds_axis(max(x[-1], x[0] + step), x[0]))
        fig.update_yaxes(**pounds_axis(max(y) * 1.02, min(y)))
        with ui.card("budget"):
            ui.card_head("Best revenue at each budget", "Media-driven revenue within your limits. The axis does not start at zero.")
            st.plotly_chart(fig, key="chart_budget", config={"displayModeBar": False}, **ui.full_width(st.plotly_chart))
    with right_col:
        with ui.card("channel"):
            head = st.container()
            ch = st.selectbox("Channel", list(curves.columns), index=list(curves.columns).index(result.spend.idxmax()),
                              label_visibility="collapsed")
            with head:
                ui.card_head(f"{ch} on its own", "Media-driven revenue. The shaded band is your allowed range.")
            end = max(min(max(hi[ch], last_year[ch]) * 1.6, curves.index[-1]), step)
            seen = curves.loc[:end, ch]
            fig = curve(seen.index, seen, [("Last year", last_year[ch], ly_rev[ch], GREY, "bottom right"),
                                           ("Plan", result.spend[ch], result.revenue[ch], NAVY, "top left")], 344)
            fig.add_vrect(x0=lo[ch], x1=hi[ch], fillcolor=ui.BRAND["aqua"], opacity=0.3, line_width=0, layer="below")
            fig.update_xaxes(title="Channel spend", range=[0, end], **pounds_axis(end))
            fig.update_yaxes(range=[0, seen.max() * 1.08], **pounds_axis(seen.max() * 1.08))
            st.plotly_chart(fig, key="chart_channel", config={"displayModeBar": False}, **ui.full_width(st.plotly_chart))

ui.footer(APP, [
    ("How the split is chosen", [
        f"Every channel starts at its minimum. The rest goes out £{step:,.0f} at a time to whichever channel returns most for it.",
        "Returns shrink as spend grows, so this finds the best split."]),
    ("Definitions", [
        "Last year's revenue is what the model gives for last year's spend, not booked revenue.",
        "Return per £1 is revenue from media divided by spend. It is revenue, not profit.",
        "Non-media revenue is held flat."]),
    ("For analysts", [
        "When working to a target, the plan also stops at the total budget unless you untick the cap.",
        "Inflation raises the cost of media by default. The other method in Advanced settings cuts revenue instead, which overstates the loss."]),
])
