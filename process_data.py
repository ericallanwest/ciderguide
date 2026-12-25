import marimo

__generated_with = "0.23.9"
app = marimo.App(width="wide")


@app.cell
def _():
    import marimo as mo
    return (mo,)


@app.cell
def _(mo):
    mo.md(r"""
    # World Cider Map: Data Explorer

    Explores the released data in `data/producers.csv`, which is cut from the
    Google Sheet by `pipeline/cut.py`. This notebook only reads; it does not
    write the map's files.
    """)
    return


@app.cell
def _():
    from pathlib import Path

    import pandas as pd

    from pipeline.common import LINK_FIELDS, clean_url

    csv_path = Path(__file__).parent / "data" / "producers.csv"
    staging = pd.read_csv(csv_path, dtype={"ID": int, "Affiliation": "Int64"})
    return (LINK_FIELDS, clean_url, pd, staging)


@app.cell
def _(mo, staging):
    mo.hstack(
        [
            mo.stat(label="Total Records", value=f"{len(staging):,}"),
            mo.stat(label="Active", value=f"{(staging['Status'] == 'Active').sum():,}"),
            mo.stat(label="Countries", value=str(staging["Country"].nunique())),
            mo.stat(label="Producer Types", value=str(staging["Type"].nunique())),
        ],
        justify="start",
        gap=1,
    )


@app.cell
def _(mo, staging):
    active = staging[staging["Status"] == "Active"].copy()
    missing_coords = int(active["Latitude"].isna().sum())
    mo.callout(
        mo.md(
            f"**{len(active) - missing_coords:,}** active producers are mapped. "
            f"**{missing_coords}** have no coordinates yet. "
            f"**{int((active['Coord_Source'] == 'google').sum())}** still use Google's "
            "position, pending review."
        ),
        kind="warn" if missing_coords else "success",
    )
    return (active,)


@app.cell
def _(mo):
    mo.md("""
    ## URL Cleaning

    Several link columns contain fallback Google search URLs
    (`google.com/search?q=...`) for entries where a real link hasn't been
    confirmed yet. We strip these to ensure the public GeoJSON contains only
    verified links. Platform links are also validated against their expected
    domains.
    """)
    return


@app.cell
def _(LINK_FIELDS, active, clean_url, pd):
    link_quality = pd.DataFrame(
        [
            {
                "Platform": key,
                "All Links": int(active[field].notna().sum()),
                "Verified Links": int(
                    active[field].apply(lambda v: clean_url(v, domain) is not None).sum()
                ),
            }
            for key, field, domain in LINK_FIELDS
        ]
    )
    link_quality["Fallbacks Removed"] = link_quality["All Links"] - link_quality["Verified Links"]
    return (link_quality,)


@app.cell
def _(link_quality, mo):
    mo.ui.table(link_quality, selection=None)


@app.cell
def _(mo):
    mo.md("## Explore — click a bar to filter the table")
    return


@app.cell
def _(active, mo):
    import altair as alt

    type_counts = (
        active.rename(columns={"Type": "type"})
        .groupby("type")
        .size()
        .reset_index(name="count")
        .sort_values("count", ascending=False)
    )

    chart = (
        alt.Chart(type_counts)
        .mark_bar(cornerRadiusTopRight=4, cornerRadiusBottomRight=4)
        .encode(
            x=alt.X("count:Q", title="Producers"),
            y=alt.Y("type:N", sort="-x", title=None),
            color=alt.value("#e17b2c"),
            tooltip=[
                alt.Tooltip("type:N", title="Type"),
                alt.Tooltip("count:Q", title="Count"),
            ],
        )
        .properties(height=220, width=500)
    )

    type_chart = mo.ui.altair_chart(chart)
    type_chart
    return (alt, type_chart, type_counts)


@app.cell
def _(active, mo, type_chart):
    selected = type_chart.value
    if len(selected) > 0:
        preview_df = active[active["Type"].isin(selected["type"].tolist())]
        subtitle = f"(filtered to: {', '.join(selected['type'].unique())})"
    else:
        preview_df = active
        subtitle = "(select a bar above to filter)"

    mo.vstack([
        mo.md(f"**{len(preview_df):,} producers** {subtitle}"),
        mo.ui.table(
            preview_df[["Name", "Type", "Town_City", "Region", "Country"]].reset_index(drop=True),
            selection=None,
            page_size=10,
        ),
    ])


if __name__ == "__main__":
    app.run()
