# Silk Chasm

The OSRS web of everything.

## Running it

Needs Python 3. Run these from the repo root.

1. Download the wiki data (about 30 requests, under a minute; cached in `data/raw/all/`, so later runs are instant):

       py -m silkchasm.fetch_all

2. Build the graph into `data/all_graph.json`:

       py -m silkchasm.build_graph all

   For the smaller fish-only graph, run `py -m silkchasm.fetch_fish` and `py -m silkchasm.build_graph fish` instead.

3. Serve the repo and open the viewer at http://localhost:8000/viewer/. It loads the full graph if it exists, else the fish graph; `?data=../data/fish_graph.json` picks one.

       py -m http.server

In the viewer, search for an item. How it is obtained appears on the left and what it is used in on the right. Click a node for its details, double-click to expand it.

Data comes from the [Old School RuneScape Wiki](https://oldschool.runescape.wiki) under CC BY-NC-SA 3.0. See `docs/data-sources.md`.
