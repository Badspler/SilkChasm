"""Build the item graph from the cached wiki responses in data/raw/.

Reads only the cache: run a fetch script first (such as fetch_fish). Writes
data/<scope>_graph.json with two lists:

  items    one per item name: wiki item IDs, image, examine text
  sources  one per way of producing items, each with its inputs and outputs:
           recipe     a skill recipe (cooking, burning, ornament kits, ...)
           gathering  a skilling action such as fishing, with its spot and tools
           monster    a combat drop
           reward     a chest, minigame, raid or openable
           thieving / hunter / sailing / ...  other drop types the wiki records
           shop       a store, with price and currency on each output

Run from the repo root:  py -m silkchasm.build_graph [scope]
"""

import json
import re
import sys
from datetime import date

from silkchasm import wiki

DROP_KINDS = {"combat": "monster", "fishing": "gathering"}

# Sources that make any of these items are left out of the graph, along with
# items that only they mention. Add names here to remove clutter.
EXCLUDED_OUTPUTS = {
    "Enchanted lyre",     # Lyre + a raw fish (Fremennik)
    "Enchanted lyre(i)",  # the same, imbued
}


# --- Parsing helpers -------------------------------------------------------

def load_rows(bucket: str) -> list[dict]:
    """Every cached row of a bucket, with exact duplicates removed."""
    seen = set()
    rows = []
    for path in sorted((wiki.RAW_DIR / bucket).glob("*.json")):
        response = json.loads(path.read_text(encoding="utf-8"))["response"]
        for row in response.get("bucket", []):
            key = json.dumps(row, sort_keys=True)
            if key not in seen:
                seen.add(key)
                rows.append(row)
    return rows


def number(value):
    """Parse '1,000' or '6.2' as a number. Returns None for text like 'Varies'."""
    if isinstance(value, (int, float)):
        return value
    if not isinstance(value, str):
        return None
    text = value.replace(",", "").strip()
    try:
        result = float(text)
    except ValueError:
        return None
    return int(result) if result.is_integer() else result


def parse_rate(rarity: str):
    """Turn a rarity such as '1/3,000' or 'Always' into a probability.

    Word rarities ('Common', 'Rare', 'Varies') have no number and give None;
    the original text is kept alongside.
    """
    if not rarity:
        return None
    if rarity.strip().lower() == "always":
        return 1.0
    match = re.fullmatch(r"\s*([\d.,]+)\s*/\s*([\d.,]+)\s*", rarity)
    if not match:
        return None
    top, bottom = number(match.group(1)), number(match.group(2))
    if top is None or not bottom:
        return None
    return top / bottom


def plain_text(markup) -> str:
    """Strip wiki markup: '[[Harpoon|Harpoon]]' becomes 'Harpoon'."""
    if not isinstance(markup, str):
        return ""
    text = re.sub(r'<span class="plink-template">.*?</span>', "", markup)
    text = re.sub(r"<br\s*/?>", ", ", text)
    text = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = text.strip(" ,")
    return "" if text.lower() == "none" else text


def split_lines(markup) -> list[str]:
    """Split markup on <br> line breaks, then strip each part. Commas are
    left alone, since names such as 'Fishing spot (big net, harpoon)' hold them."""
    if not isinstance(markup, str):
        return []
    parts = (plain_text(part) for part in re.split(r"<br\s*/?>", markup))
    return [part for part in parts if part]


# --- Builders --------------------------------------------------------------

def build_items(rows: list[dict]) -> dict[str, dict]:
    """One item per name. Variants (LMS, quest copies) are merged into it."""
    items: dict[str, dict] = {}
    for row in rows:
        name = row.get("item_name")
        if not name:
            continue
        item = items.setdefault(name, {
            "name": name, "item_ids": [], "image": None, "examine": None, "pages": [],
        })
        for item_id in row.get("item_id", []):
            # Most IDs are numbers; historical ones look like 'hist2512'.
            value = int(item_id) if item_id.isdigit() else item_id
            if item_id and value not in item["item_ids"]:
                item["item_ids"].append(value)
        item["pages"].append(row["page_name"])
        # Prefer the main page's image and text over a variant's.
        if item["image"] is None or row["page_name"] == name:
            images = row.get("image") or []
            item["image"] = images[0].removeprefix("File:") if images else None
            item["examine"] = row.get("examine")
    for item in items.values():
        item["item_ids"].sort(key=lambda v: (isinstance(v, str), str(v).zfill(10)))
    return items


def skills_of(production: dict) -> list[dict]:
    return [
        {
            "skill": s.get("name"),
            "level": number(s.get("level")),
            "xp": number(s.get("experience")),
            "xp_text": s.get("experience"),
        }
        for s in production.get("skills") or []
        if s.get("name")
    ]


def build_recipes(rows: list[dict]) -> list[dict]:
    sources = []
    for row in rows:
        production = json.loads(row["production_json"])
        output = production.get("output")
        if row.get("source_template") == "skill info":
            # A skilling action. Its output is the page's own item.
            kind = "gathering"
            out_name, out_qty = row["page_name"], 1
        else:
            kind = "recipe"
            if not isinstance(output, dict) or not output.get("name"):
                continue
            out_name, out_qty = output["name"], number(output.get("quantity")) or 1

        sources.append({
            "kind": kind,
            "name": production.get("name") or out_name,
            "page": row["page_name"],
            "skills": skills_of(production),
            "members": production.get("members"),
            "ticks": number(production.get("ticks")),
            "facilities": split_lines(production.get("facilities")),
            "tools": plain_text(production.get("tools")),
            "inputs": [
                {"item": m["name"], "quantity": number(m.get("quantity")) or 1}
                for m in production.get("materials") or []
                if m.get("name")
            ],
            "outputs": [{"item": out_name, "quantity_min": out_qty, "quantity_max": out_qty}],
        })
    return sources


def build_drop_sources(rows: list[dict]) -> list[dict]:
    """Group drop rows into one source per (source page, sub-table)."""
    sources: dict[str, dict] = {}
    for row in rows:
        drop = json.loads(row["drop_json"])
        dropped_from = drop.get("Dropped from") or row["page_name"]
        page, _, table = dropped_from.partition("#")
        drop_type = drop.get("Drop type") or "other"
        source = sources.setdefault(dropped_from, {
            "kind": DROP_KINDS.get(drop_type, drop_type),
            "name": page,
            "table": table or None,
            "page": row["page_name"],
            "drop_type": drop_type,
            "inputs": [],
            "outputs": [],
        })
        rarity = drop.get("Rarity") or ""
        source["outputs"].append({
            "item": drop.get("Dropped item") or row["item_name"],
            "quantity_min": drop.get("Quantity Low"),
            "quantity_max": drop.get("Quantity High"),
            "quantity_text": drop.get("Drop Quantity"),
            "noted": "(noted)" in (drop.get("Drop Quantity") or ""),
            "rate": parse_rate(rarity),
            "rarity": rarity,
            "rolls": drop.get("Rolls"),
            "rare_drop_table": bool(row.get("rare_drop_table")),
        })
    return list(sources.values())


def add_monster_details(sources: list[dict], rows: list[dict]) -> None:
    """Give monster sources an image and combat level from infobox_monster.

    A monster page can have several versions. The drop table's name picks the
    version when it matches (Vorkath#Post-quest); otherwise the page's default
    version is used.
    """
    by_page: dict[str, list[dict]] = {}
    for row in rows:
        by_page.setdefault(row["page_name"], []).append(row)

    for source in sources:
        if source["kind"] != "monster" or source["name"] not in by_page:
            continue
        versions = by_page[source["name"]]
        row = (
            next((r for r in versions if source.get("table") and r.get("version_anchor") == source["table"]), None)
            # The wiki marks the default version by including the field at all.
            or next((r for r in versions if "default_version" in r), None)
            or versions[0]
        )
        images = row.get("image") or []
        source["image"] = images[0].removeprefix("File:") if images else None
        source["combat_level"] = row.get("combat_level")


def build_shops(rows: list[dict]) -> list[dict]:
    """One source per shop. Currency stays on each listing, not as an input,
    so coins do not link to every shop item."""
    shops: dict[str, dict] = {}
    for row in rows:
        name = row.get("sold_by") or row["page_name"]
        shop = shops.setdefault(name, {
            "kind": "shop", "name": name, "page": row["page_name"],
            "inputs": [], "outputs": [],
        })
        shop["outputs"].append({
            "item": row["sold_item"],
            "quantity_min": 1,
            "quantity_max": 1,
            "price": number(row.get("store_buy_price")),
            "currency": row.get("store_currency"),
            "stock": number(row.get("store_stock")),
        })
    return list(shops.values())


# --- Main ------------------------------------------------------------------

def build(scope: str) -> dict:
    items = build_items(load_rows("infobox_item"))
    sources = (
        build_recipes(load_rows("recipe"))
        + build_drop_sources(load_rows("dropsline"))
        + build_shops(load_rows("storeline"))
    )
    sources = [
        s for s in sources
        if not any(o["item"] in EXCLUDED_OUTPUTS for o in s["outputs"])
    ]
    add_monster_details(sources, load_rows("infobox_monster"))

    # Give every source a stable, readable ID.
    used: dict[str, int] = {}
    for source in sources:
        base = f"{source['kind']}:{source['name']}"
        if source.get("table"):
            base += f"#{source['table']}"
        used[base] = used.get(base, 0) + 1
        source["id"] = base if used[base] == 1 else f"{base}~{used[base]}"

    # Items mentioned by a source but outside the fetched scope (such as
    # feathers used as bait) get a stub, so every link has an end.
    for source in sources:
        for link in source["inputs"] + source["outputs"]:
            if link["item"] not in items:
                items[link["item"]] = {"name": link["item"], "stub": True}

    return {
        "scope": scope,
        "built": date.today().isoformat(),
        "attribution": "Data from the Old School RuneScape Wiki "
                       "(https://oldschool.runescape.wiki), CC BY-NC-SA 3.0",
        "items": sorted(items.values(), key=lambda i: i["name"]),
        "sources": sorted(sources, key=lambda s: s["id"]),
    }


def main() -> None:
    scope = sys.argv[1] if len(sys.argv) > 1 else "fish"
    graph = build(scope)
    out = wiki.RAW_DIR.parent / f"{scope}_graph.json"
    out.write_text(json.dumps(graph, ensure_ascii=False, indent=1), encoding="utf-8")

    kinds: dict[str, int] = {}
    for source in graph["sources"]:
        kinds[source["kind"]] = kinds.get(source["kind"], 0) + 1
    stubs = sum(1 for i in graph["items"] if i.get("stub"))
    print(f"{len(graph['items'])} items ({stubs} stubs outside the fetched scope)")
    print(f"{len(graph['sources'])} sources: " + ", ".join(
        f"{k} {v}" for k, v in sorted(kinds.items(), key=lambda kv: -kv[1])))
    print(f"Written to {out}")


if __name__ == "__main__":
    main()
