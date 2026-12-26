# World Cider Map

An interactive web map of cider producers worldwide, rebuilt as a portfolio project showcasing modern data and cartography skills.

**Live map →** [ericallanwest.github.io/ciderguide](https://ericallanwest.github.io/ciderguide)

## What's here

| File | Purpose |
|---|---|
| `index.html` | The web map |
| `data/producers.csv` | Every record, all statuses |
| `data/producers.geojson` | Active producers only, used by the map |
| `pipeline/cut.py` | Cuts both files from the Google Sheet and checks them |
| `pipeline/places_check.py` | Compares producers with Google Places |
| `pipeline/site_check.py` | Checks that each website still exists |
| `pipeline/shopciders_check.py` | Checks ShopCiders links and finds producers the map lacks |
| `process_data.py` | Marimo notebook for exploring the released data |
| `sheet/Code.gs` | Apps Script that runs inside the Google Sheet |
| `LICENSE-DATA.txt` | License for the data |

## Data

The dataset has been maintained since the early 2010s and tracks cider producers worldwide. Dated versions are on the [releases page](https://github.com/ericallanwest/ciderguide/releases).

**Producer types:** Cider · Wine · Beer · Mead · Fruit Wine · Spirits · Point of Interest

Columns that need explaining:

| Column | Meaning |
|---|---|
| `Status` | `Active`, `Inactive`, `Legacy` or `Duplicate` |
| `ID` | Permanent. Never deleted or given to another producer, because other sites link by it |
| `Affiliation` | `ID` of the parent producer. For a `Duplicate`, the `ID` of the record kept |
| `Notes_Updated` | When `Notes` last changed. Blank means before 2024-08-27, exact date unknown |
| `Coord_Source` | `google` where the point still uses Google's position, pending review |

### License

The data (`data/producers.csv`, `data/producers.geojson` and the same files in each release) is licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). You may share and adapt it, commercially too, as long as you give credit, link the license and say if you made changes. Suggested credit:

> World Cider Map by Eric West, https://github.com/ericallanwest/ciderguide, CC BY 4.0

Coordinates marked `google` in `Coord_Source` come from Google and are not covered by this license. Neither are the basemaps.

### Competition results

Popups link to a producer's medals on [Cider Competitions](https://ericallanwest.github.io/cider-competitions/), a separate repo. This repo owns who a producer is; that one owns their results. They share only the `ID`:

- cider-competitions reads `producers.csv` from a dated release here.
- The map reads its [`producers_by_id.json`](https://ericallanwest.github.io/cider-competitions/data/producers_by_id.json) to see who has results, and links to `cider-competitions/producer/<ID>/`.

The `GLINTCAP` column holds old ciderguide.com addresses, which no longer work. The map ignores it.

## How a release happens

1. Edits are made in the Google Sheet's `Staging` tab. Its `Release` tab exposes the public columns by formula and is the only tab published to the web.
2. Every Monday, or on demand from the Actions tab, the **Release data** workflow runs `pipeline/cut.py`.
3. The cut stops without publishing if it finds missing columns, duplicate, deleted or reused IDs, Sheet errors, bad coordinates, unknown parent IDs, anything resembling an API key, or a drop of more than 5% in rows.
4. If the data changed, the workflow commits both files, publishes a dated release listing what changed, and redeploys the map.

GitHub pauses scheduled workflows after 60 days without repository activity. Re-enable it from the Actions tab if that happens.

To run the cut locally (Python 3.10+, nothing to install):

```bash
python -m pipeline.cut --check   # validate only
python -m pipeline.cut           # write data/
python -m unittest               # tests
```

To open the notebook:

```bash
pip install marimo pandas altair
marimo edit process_data.py
```

## Checking the data

The checks run locally, only list what may have changed, and never edit the Sheet themselves. They need Python 3.10+ and nothing else.

```bash
python -m pipeline.places_check            # show the plan and cost
python -m pipeline.places_check --run      # compare with Google Places
python -m pipeline.site_check              # check every website
python -m pipeline.places_check --websites --run   # Google's link for dead or missing sites
python -m pipeline.shopciders_check        # ShopCiders links and listings
```

- **Places** looks for closed, moved or renamed businesses and points over 250 m from Google's. It needs `GOOGLE_PLACES_API_KEY` in a `.env` file. Only fields within Google's free monthly allowance are requested, and hard caps stop it before each limit. Hours, ratings and reviews cost more and are left out.
- **Websites** must fail twice, 20 hours or more apart, before being reported as down. Sites that refuse automated visits, or may be doing so (errors 502, 503 and 520), are counted but never reported.
- **ShopCiders** links are reported when the page is gone, belongs to another producer, or is missing here. Its producers with no match go to `work/shopciders_new_*.csv`, to add to the Sheet by hand.

### Reviewing the findings

Each check writes a `work/review_*.csv`. That folder is gitignored because it holds Google text, which may be kept for 30 days at most.

1. In the Sheet, import the CSV into a tab named `Review` (File > Import, insert as a new sheet, or append to the existing tab).
2. **Cider Map > 1. Prepare Review tab** adds the dropdown and drops anything rejected before.
3. Choose `accept` or `reject`. `Proposed` can be edited first.
4. **Cider Map > 2. Apply approved changes** writes accepted rows to `Staging` and clears them from the tab. A row is skipped if its cell was edited after the check ran.

The next data release picks the changes up. To install the menu, open Extensions > Apps Script from the Sheet, add `sheet/Code.gs` as a new script file, save and reload the Sheet. If another file in that project already has an `onOpen` or `onEdit` function, merge them, because only one of each will run.

## Tech stack

- **[MapLibre GL JS](https://maplibre.org/)** — interactive map, every producer drawn as its own point
- **Esri Terrain with Labels** — default basemap, as on the original ArcGIS Online map; [CARTO](https://carto.com/basemaps/) light and dark as options
- **[Marimo](https://marimo.io/)** — reactive Python notebook for exploring the data
- **[Altair](https://altair-viz.github.io/)** — declarative charts in the notebook
- **GitHub Actions and Pages** — scheduled data releases and static hosting

## History

This map has lived in various homes over the years, including ArcGIS Online and Felt. This version rebuilds it as open, self-hosted, and reproducible.

---

## Prior work (ArcGIS Online & Tableau)

### ArcGIS Online
- [World Cider Map](https://arcg.is/8vnbm1)
- [Great Lakes International Cider & Perry Competition (GLINTCAP)](https://arcg.is/1S1SHq1)
- [Northwest Cider Cup](https://arcg.is/jKCTy1)
- [Cidercraft Awards](https://arcg.is/1v8SO91)
- [Good Food Awards](https://arcg.is/jHuLP0)
- [Royal Bath & West Show – British Cider Championships](https://arcg.is/ieX9r0)
- [International Cider Awards](https://arcg.is/1OSuCb2)
- [International Cider Challenge](https://arcg.is/15q9Hm1)
- [Australian Cider Awards](https://arcg.is/zTX0X)
- [CiderWorld Awards](https://arcg.is/0frD48)
- [Concours Général Agricole](https://arcg.is/1OzbjW2)
- [Concours des Cidres de Normandie](https://arcg.is/G85Ly1)
- [Concours Régional Cidricole de Bretagne](https://arcg.is/0aWnWb0)
- [Sagardo Forum International Cider Competition](https://arcg.is/1yDneX2)
- [Salón Internacional de les Sidres de Gala Awards (SISGA)](https://arcg.is/1mjH9D1)
- [Japan Cider Cup](https://arcg.is/9qKuC0)

### Tableau
- [Worldwide Cider Competitions](https://public.tableau.com/views/CiderCompetitionsDraft20240926/MedalistsMap)
- [GLINTCAP Commercial Medalists](https://public.tableau.com/views/GLINTCAPCommercialMedalists2005-2024/MedalistsMap)
- [Cidercraft Awards](https://public.tableau.com/views/CidercraftAwards/MedalistsMap)
- [The Cider Insider by Susanna Forbes](https://public.tableau.com/views/TheCiderInsider/TheCiderInsiderbySusannaForbes)
