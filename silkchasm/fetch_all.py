"""Download every row of the wiki tables the graph is built from.

Each table is fetched whole, 5,000 rows a request (about 25 requests in all),
and cached under data/raw/all/<bucket>/. Rerunning reads from the cache; delete
data/raw/all/ to download fresh data.

A summary of row counts is written to data/raw/all/summary.json.

Run from the repo root:  py -m silkchasm.fetch_all
"""

import json
from datetime import date

from silkchasm import wiki
from silkchasm.fetch_fish import (
    DROP_FIELDS, ITEM_FIELDS, MONSTER_FIELDS, RECIPE_FIELDS, STORE_FIELDS,
)

BUCKETS = {
    "infobox_item": ITEM_FIELDS,
    "recipe": RECIPE_FIELDS,
    "dropsline": DROP_FIELDS,
    "storeline": STORE_FIELDS,
    "infobox_monster": MONSTER_FIELDS,
    # Monsters that roll a shared table, such as the rare drop table.
    "drop_table_sources": [
        "page_name", "table_name", "quantity", "rolls", "rarity", "approx",
        "drop_level", "drop_type",
    ],
    # Shop owners and locations. This table has no images.
    "infobox_shop": [
        "page_name", "shop_name", "owner", "location", "specialty",
        "is_members_only", "shop_version",
    ],
    # Objects such as chests, rocks and trees, with their images.
    "infobox_scenery": [
        "page_name", "image", "default_version", "examine", "object_id",
        "is_members_only",
    ],
}


def main() -> None:
    summary = {"fetched": date.today().isoformat(), "rows": {}, "drop_tables": []}
    for bucket, fields in BUCKETS.items():
        rows = wiki.bucket_all(bucket, fields)
        summary["rows"][bucket] = len(rows)
        print(f"{bucket:20} {len(rows):7} rows", flush=True)

        # Shared drop tables list their contents only on their own pages, not
        # in dropsline, so fetch those pages' wikitext.
        if bucket == "drop_table_sources":
            tables = sorted({r["table_name"] for r in rows if r.get("table_name")})
            for table in tables:
                wiki.section_wikitext(table)  # follows redirects to sections
            summary["drop_tables"] = tables
            print(f"{'table pages':20} {len(tables):7} pages", flush=True)

    out = wiki.RAW_DIR / "all" / "summary.json"
    out.write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(f"Summary written to {out}")


if __name__ == "__main__":
    main()
