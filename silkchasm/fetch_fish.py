"""Fetch everything the wiki records about fish, as a small first scope.

Seeds from Category:Fish, then fetches for those names:
  - their item rows (infobox_item)
  - recipes that make them (recipe, by page name)
  - recipes they are used in (recipe, by material)
  - monsters and activities that drop them (dropsline)
  - shops that sell them (storeline)
Then, for every monster that drops a fish:
  - its details and image (infobox_monster)

Raw responses are cached under data/raw/. A summary of row counts is written
to data/raw/fish_summary.json.

Run from the repo root:  py -m silkchasm.fetch_fish
"""

import json

from silkchasm import wiki

BATCH_SIZE = 40

ITEM_FIELDS = ["page_name", "item_id", "item_name", "image", "examine"]
RECIPE_FIELDS = [
    "page_name", "uses_material", "uses_tool", "uses_facility", "uses_skill",
    "source_template", "production_json",
]
DROP_FIELDS = ["page_name", "item_name", "drop_json", "rare_drop_table"]
MONSTER_FIELDS = [
    "page_name", "name", "image", "default_version", "version_anchor", "combat_level",
]
STORE_FIELDS = [
    "page_name", "sold_by", "sold_item", "store_buy_price", "store_sell_price",
    "store_currency", "store_stock", "sold_item_json",
]

# (label, bucket, fields, field matched against the fish names)
QUERIES = [
    ("items", "infobox_item", ITEM_FIELDS, "item_name"),
    ("recipes_making", "recipe", RECIPE_FIELDS, "page_name"),
    ("recipes_using", "recipe", RECIPE_FIELDS, "uses_material"),
    ("drops", "dropsline", DROP_FIELDS, "item_name"),
    ("shops", "storeline", STORE_FIELDS, "sold_item"),
]


def batches(values: list[str], size: int):
    for start in range(0, len(values), size):
        yield values[start:start + size]


def main() -> None:
    names = sorted(set(wiki.category_members("Fish")))
    print(f"Category:Fish has {len(names)} pages")

    summary = {"seed_count": len(names), "seeds": names, "rows": {}}
    results: dict[str, list[dict]] = {}
    for label, bucket, fields, field in QUERIES:
        results[label] = []
        for batch in batches(names, BATCH_SIZE):
            results[label] += wiki.bucket_query(bucket, fields, field, batch)
        summary["rows"][label] = len(results[label])
        print(f"{label:16} {len(results[label]):6} rows")

    # Monster pages that drop a fish. 'Vorkath#Post-quest' is the Vorkath page.
    monster_pages = sorted({
        json.loads(row["drop_json"]).get("Dropped from", row["page_name"]).partition("#")[0]
        for row in results["drops"]
        if json.loads(row["drop_json"]).get("Drop type") == "combat"
    })
    monsters = []
    for batch in batches(monster_pages, BATCH_SIZE):
        monsters += wiki.bucket_query("infobox_monster", MONSTER_FIELDS, "page_name", batch)
    summary["rows"]["monsters"] = len(monsters)
    print(f"{'monsters':16} {len(monsters):6} rows, for {len(monster_pages)} monster pages")

    out = wiki.RAW_DIR / "fish_summary.json"
    out.write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(f"Summary written to {out}")


if __name__ == "__main__":
    main()
