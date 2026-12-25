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
| `process_data.py` | Marimo notebook for exploring the released data |
| `sheet/Code.gs` | Apps Script that runs inside the Google Sheet |

## Data

The dataset has been maintained since the early 2010s and tracks cider producers worldwide. Dated versions are on the [releases page](https://github.com/ericallanwest/ciderguide/releases).

**Producer types:** Cider · Wine · Beer · Mead · Fruit Wine · Spirits · Point of Interest

Columns that need explaining:

| Column | Meaning |
|---|---|
| `Status` | `Active`, `Inactive`, `Legacy` or `Duplicate` |
| `Affiliation` | `ID` of the parent producer |
| `Notes_Updated` | When `Notes` last changed. Blank means before 2024-08-27, exact date unknown |
| `Coord_Source` | `google` where the point still uses Google's position, pending review |

## How a release happens

1. Edits are made in the Google Sheet's `Staging` tab. Its `Release` tab exposes the public columns by formula and is the only tab published to the web.
2. Every Monday, or on demand from the Actions tab, the **Release data** workflow runs `pipeline/cut.py`.
3. The cut stops without publishing if it finds missing columns, duplicate IDs, Sheet errors, bad coordinates, unknown parent IDs, anything resembling an API key, or a drop of more than 5% in rows.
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

## Tech stack

- **[Leaflet.js](https://leafletjs.com/)** — interactive map
- **[Leaflet.markercluster](https://github.com/Leaflet/Leaflet.markercluster)** — marker clustering for 3k+ points
- **[CartoDB basemaps](https://carto.com/basemaps/)** — clean cartographic base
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
