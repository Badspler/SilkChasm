"""Build the item graph from the cached wiki responses in data/raw/.

Reads only the cache: run a fetch script first. Two scopes:

  fish  the fish subset, from fetch_fish (data/raw/<bucket>/)
  all   every table in full, from fetch_all (data/raw/all/<bucket>/)

Writes data/<scope>_graph.json with two lists:

  items    one per item name: wiki item IDs, image, examine text
  sources  one per way of producing or using items, each with inputs and outputs:
           recipe      a skill recipe (cooking, smithing, ornament kits, ...)
           gathering   fishing, mining, woodcutting: a spot, rock or tree, or a
                       skill action that yields the item on its page
           training    a skill action that uses up an item, such as burying
                       bones or burning logs; it has inputs and no outputs
           monster     a combat drop
           drop table  a shared table (rare drop table, herb table) that
                       monsters roll; 'rolled_by' lists them and their rates
           reward      a chest, minigame, raid or openable
           thieving / hunter / farming / sailing / ...  other drop types
           shop        a store, with price and currency on each output

Run from the repo root:  py -m silkchasm.build_graph [fish|all]
"""

import html
import json
import re
import sys
from datetime import date
from pathlib import Path

from silkchasm import wiki

SCOPE_DIRS = {"fish": wiki.RAW_DIR, "all": wiki.RAW_DIR / "all"}

# The wiki's drop types, mapped to source kinds. Others keep their own name.
DROP_KINDS = {
    "combat": "monster",
    "fishing": "gathering",
    "mining": "gathering",
    "woodcutting": "gathering",
}

# "skill info" rows describe a skill action on the page they sit on. For these
# skills the action yields the page's item (a fish, an ore, a chinchompa).
GATHERING_SKILLS = {"Fishing", "Mining", "Woodcutting", "Hunter"}
# For these the action uses the page's item up (bones buried, logs burned).
TRAINING_SKILLS = {"Prayer", "Firemaking"}

# Sources that make any of these items are left out of the graph, along with
# items that only they mention. Add names here to remove clutter.
EXCLUDED_OUTPUTS = {
    "Enchanted lyre",     # Lyre + a raw fish (Fremennik)
    "Enchanted lyre(i)",  # the same, imbued
}


# --- Parsing helpers -------------------------------------------------------

def load_rows(raw_dir: Path, bucket: str) -> list[dict]:
    """Every cached row of a bucket, with exact duplicates removed."""
    seen = set()
    rows = []
    for path in sorted((raw_dir / bucket).glob("*.json")):
        response = json.loads(path.read_text(encoding="utf-8"))["response"]
        for row in response.get("bucket", []):
            key = json.dumps(row, sort_keys=True)
            if key not in seen:
                seen.add(key)
                rows.append(row)
    return rows


def clean(name) -> str:
    """Decode HTML entities in a name: 'Guthan&#39;s helm' -> "Guthan's helm"."""
    return html.unescape(name).strip() if isinstance(name, str) else ""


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


def parse_quantity(text: str):
    """'5' -> (5, 5); '1–3' or '1-3' -> (1, 3); '10 (noted)' -> (10, 10)."""
    values = [number(v) for v in re.findall(r"[\d,]+(?:\.\d+)?", text or "")]
    values = [v for v in values if v is not None]
    if not values:
        return None, None
    return min(values), max(values)


def plain_text(markup) -> str:
    """Strip wiki markup: '[[Harpoon|Harpoon]]' becomes 'Harpoon'."""
    if not isinstance(markup, str):
        return ""
    text = re.sub(r'<span class="plink-template">.*?</span>', "", markup)
    text = re.sub(r"<br\s*/?>", ", ", text)
    text = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text).strip(" ,")
    return "" if text.lower() in ("none", "n/a") else text


def split_lines(markup) -> list[str]:
    """Split markup on <br> line breaks, then strip each part. Commas are
    left alone, since names such as 'Fishing spot (big net, harpoon)' hold them."""
    if not isinstance(markup, str):
        return []
    parts = (plain_text(part) for part in re.split(r"<br\s*/?>", markup))
    return [part for part in parts if part]


def first_image(row: dict):
    images = row.get("image") or []
    return images[0].removeprefix("File:") if images else None


def pick_version(versions: list[dict], anchor=None) -> dict:
    """Of a page's rows (one per version), the one matching anchor, else the
    default version. The wiki marks the default by including the field."""
    return (
        next((r for r in versions if anchor and r.get("version_anchor") == anchor), None)
        or next((r for r in versions if "default_version" in r), None)
        or versions[0]
    )


def templates(wikitext: str, name: str) -> list[dict]:
    """Every {{name|key=value|...}} call in wikitext, as a dict of its
    named parameters. Handles templates and links nested inside values."""
    calls = []
    for match in re.finditer(r"\{\{\s*" + re.escape(name) + r"\s*\|", wikitext, re.IGNORECASE):
        depth, i, start = 0, match.start(), match.end()
        parts, part_start = [], start
        while i < len(wikitext):
            pair = wikitext[i:i + 2]
            if pair in ("{{", "[["):
                depth += 1
                i += 2
                continue
            if pair in ("}}", "]]"):
                depth -= 1
                if depth == 0:
                    parts.append(wikitext[part_start:i])
                    break
                i += 2
                continue
            if wikitext[i] == "|" and depth == 1:
                parts.append(wikitext[part_start:i])
                part_start = i + 1
            i += 1
        params = {}
        for part in parts:
            key, sep, value = part.partition("=")
            if sep:
                params[key.strip().lower()] = value.strip()
        calls.append(params)
    return calls


# --- Builders --------------------------------------------------------------

def build_items(rows: list[dict]) -> dict[str, dict]:
    """One item per name. Variants (LMS, quest copies) are merged into it."""
    items: dict[str, dict] = {}
    for row in rows:
        name = clean(row.get("item_name"))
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
            item["image"] = first_image(row)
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


def build_recipes(rows: list[dict], item_names: set[str]):
    """Turn recipe rows into sources.

    Returns (sources, skill_details, skipped). skill_details maps a page name
    to the skills and tools of 'skill info' rows that are not about an item,
    such as a tree or a fishing spot, so drop sources of that name can use them.
    """
    sources = []
    skill_details: dict[str, dict] = {}
    skipped = 0
    for row in rows:
        production = json.loads(row["production_json"])
        page = row["page_name"]
        skills = skills_of(production)
        details = {
            "skills": skills,
            "members": production.get("members"),
            "ticks": number(production.get("ticks")),
            "facilities": split_lines(production.get("facilities")),
            "tools": plain_text(production.get("tools")),
        }
        inputs = [
            {"item": clean(m["name"]), "quantity": number(m.get("quantity")) or 1}
            for m in production.get("materials") or []
            if m.get("name")
        ]

        if row.get("source_template") != "skill info":
            output = production.get("output")
            if not isinstance(output, dict) or not output.get("name"):
                skipped += 1
                continue
            out_name = clean(output["name"])
            out_qty = number(output.get("quantity")) or 1
            sources.append({
                "kind": "recipe", "name": plain_text(production.get("name")) or out_name,
                "page": page, **details, "inputs": inputs,
                "outputs": [{"item": out_name, "quantity_min": out_qty, "quantity_max": out_qty}],
            })
            continue

        # A 'skill info' row: an action on the page it sits on.
        skill = skills[0]["skill"] if skills else None
        name = plain_text(production.get("name"))
        item = page if page in item_names else name if name in item_names else None

        if item and skill in GATHERING_SKILLS:
            sources.append({
                "kind": "gathering", "name": name or item, "page": page, **details,
                "inputs": inputs,
                "outputs": [{"item": item, "quantity_min": 1, "quantity_max": 1}],
            })
        elif item and skill in TRAINING_SKILLS:
            uses = [{"item": item, "quantity": 1}] + [i for i in inputs if i["item"] != item]
            # One item can be trained several ways (bones: bury, altar,
            # Ectofuntus), so the place goes in the name.
            where = f" ({details['facilities'][0]})" if details["facilities"] else ""
            sources.append({
                "kind": "training", "name": f"{skill}: {name or item}{where}", "page": page,
                **details, "inputs": uses, "outputs": [],
            })
        elif not item and skills:
            # A tree, rock, spot or NPC: keep its details for the drop source.
            skill_details.setdefault(page, details)
        else:
            skipped += 1
    return sources, skill_details, skipped


def build_drop_sources(rows: list[dict]) -> list[dict]:
    """Group drop rows into one source per (source page, sub-table, drop type).

    The drop type is part of the key because one NPC can have combat drops
    and pickpocket loot on the same page.
    """
    sources: dict[tuple, dict] = {}
    for row in rows:
        drop = json.loads(row["drop_json"])
        dropped_from = drop.get("Dropped from") or row["page_name"]
        page, _, table = dropped_from.partition("#")
        drop_type = drop.get("Drop type") or "other"
        source = sources.setdefault((dropped_from, drop_type), {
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
            "item": clean(drop.get("Dropped item") or row["item_name"]),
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


def build_drop_tables(link_rows: list[dict], sources: list[dict]) -> list[dict]:
    """Shared drop tables, such as the rare drop table.

    Their contents are only on their own wiki pages (cached by fetch_all), so
    they are parsed from the {{DropsLine}} templates there. drop_table_sources
    says which monsters roll each table, and how often: that becomes the
    table's 'rolled_by' list. A table can be rolled by another table.
    """
    names = sorted({r["table_name"] for r in link_rows if r.get("table_name")})
    tables = {}
    for name in names:
        outputs = []
        for line in templates(wiki.section_wikitext(name), "DropsLine"):
            item = plain_text(line.get("name", ""))
            if not item or item.lower() == "nothing":
                continue
            low, high = parse_quantity(plain_text(line.get("quantity", "")))
            rarity = plain_text(line.get("rarity", ""))
            outputs.append({
                "item": item, "quantity_min": low, "quantity_max": high,
                "quantity_text": plain_text(line.get("quantity", "")),
                "noted": "noted" in line.get("quantity", "").lower(),
                "rate": parse_rate(rarity), "rarity": rarity,
            })
        tables[name] = {
            "kind": "drop table", "name": name, "page": name,
            "inputs": [], "outputs": outputs, "rolled_by": [],
        }

    # A table listed inside another (the gem table on the rare drop table) is
    # a roll of that table, not an item.
    for parent in tables.values():
        for output in [o for o in parent["outputs"] if o["item"] in tables]:
            parent["outputs"].remove(output)
            tables[output["item"]]["rolled_by"].append({
                "source": parent, "rarity": output["rarity"], "rate": output["rate"],
                "rolls": 1, "quantity": output["quantity_text"],
            })

    # Monsters that roll each table. A monster with no drops of its own in
    # dropsline gets an empty source, so the link has somewhere to go.
    monsters = {}
    for source in sources:
        if source["kind"] == "monster":
            monsters.setdefault(source["name"], source)
    extra = []
    for row in link_rows:
        table = tables.get(row.get("table_name"))
        if not table:
            continue
        monster = monsters.get(row["page_name"])
        if monster is None:
            monster = {
                "kind": DROP_KINDS.get(row.get("drop_type") or "", row.get("drop_type") or "other"),
                "name": row["page_name"], "table": None, "page": row["page_name"],
                "drop_type": row.get("drop_type"), "inputs": [], "outputs": [],
            }
            monsters[row["page_name"]] = monster
            extra.append(monster)
        rarity = row.get("rarity") or ""
        table["rolled_by"].append({
            "source": monster, "rarity": rarity, "rate": parse_rate(rarity),
            "rolls": row.get("rolls"), "quantity": row.get("quantity"),
        })
    return list(tables.values()) + extra


def add_monster_details(sources: list[dict], rows: list[dict]) -> None:
    """Give monster sources an image and combat level from infobox_monster.

    The drop table's name picks the monster's version when it matches
    (Vorkath#Post-quest); otherwise the page's default version is used.
    """
    by_page: dict[str, list[dict]] = {}
    for row in rows:
        by_page.setdefault(row["page_name"], []).append(row)
    for source in sources:
        if source["kind"] != "monster" or source["name"] not in by_page:
            continue
        row = pick_version(by_page[source["name"]], source.get("table"))
        source["image"] = first_image(row)
        source["combat_level"] = row.get("combat_level")


def add_scenery_images(sources: list[dict], rows: list[dict]) -> None:
    """Give rocks, trees, chests and other objects their image."""
    by_page: dict[str, list[dict]] = {}
    for row in rows:
        by_page.setdefault(row["page_name"], []).append(row)
    for source in sources:
        if source.get("image") or source["kind"] in ("monster", "shop", "recipe"):
            continue
        if source["name"] in by_page:
            source["image"] = first_image(pick_version(by_page[source["name"]]))


SKILL_DETAIL_KEYS = ("skills", "members", "ticks", "facilities", "tools")


def add_skill_details(sources: list[dict], skill_details: dict[str, dict]) -> None:
    """Give drop sources such as trees, rocks and pickpocketed NPCs their skill
    levels and tools, from the 'skill info' rows on their pages. Combat
    sources are left alone: a skill row on a monster's page is about
    something else, such as a Prayer offering."""
    for source in sources:
        details = skill_details.get(source["name"])
        if details and source["kind"] != "monster" and not source.get("skills"):
            for key in SKILL_DETAIL_KEYS:
                source.setdefault(key, details[key])


def merge_gathering(recipes: list[dict], drops: list[dict]) -> list[dict]:
    """Fold gathering actions into the drop source of the same name.

    The 'skill info' row on the Runite ore page is named 'Runite rocks', and
    dropsline already has a 'Runite rocks' source with the rates. The row's
    level, tools and bait go onto that source instead of making a second one.
    Actions with no such source (most fishing) stay as they are.
    """
    by_name: dict[str, list[dict]] = {}
    for drop in drops:
        if drop["kind"] != "monster":
            by_name.setdefault(drop["name"], []).append(drop)
    kept = []
    for recipe in recipes:
        targets = by_name.get(recipe["name"]) if recipe["kind"] == "gathering" else None
        if not targets:
            kept.append(recipe)
            continue
        for target in targets:
            if not target.get("skills"):
                for key in SKILL_DETAIL_KEYS:
                    target[key] = recipe[key]
            if not target["inputs"]:
                target["inputs"] = list(recipe["inputs"])
    return kept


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
            "item": clean(row["sold_item"]),
            "quantity_min": 1,
            "quantity_max": 1,
            "price": number(row.get("store_buy_price")),
            "currency": row.get("store_currency"),
            "stock": number(row.get("store_stock")),
        })
    return list(shops.values())


# --- Main ------------------------------------------------------------------

def build(scope: str) -> dict:
    raw = SCOPE_DIRS[scope]
    items = build_items(load_rows(raw, "infobox_item"))
    recipes, skill_details, skipped = build_recipes(load_rows(raw, "recipe"), set(items))
    drops = build_drop_sources(load_rows(raw, "dropsline"))
    recipes = merge_gathering(recipes, drops)
    sources = recipes + drops + build_shops(load_rows(raw, "storeline"))
    if scope == "all":
        sources += build_drop_tables(load_rows(raw, "drop_table_sources"), sources)
    sources = [
        s for s in sources
        if not any(o["item"] in EXCLUDED_OUTPUTS for o in s["outputs"])
    ]
    add_monster_details(sources, load_rows(raw, "infobox_monster"))
    add_scenery_images(sources, load_rows(raw, "infobox_scenery"))
    add_skill_details(sources, skill_details)

    # Give every source a stable, readable ID.
    used: dict[str, int] = {}
    for source in sources:
        base = f"{source['kind']}:{source['name']}"
        if source.get("table"):
            base += f"#{source['table']}"
        used[base] = used.get(base, 0) + 1
        source["id"] = base if used[base] == 1 else f"{base}~{used[base]}"
    # Now IDs exist, point drop table links at them.
    for source in sources:
        for link in source.get("rolled_by", []):
            link["source"] = link["source"]["id"]

    # Items mentioned by a source but not in the item data (such as feathers
    # used as bait in the fish scope) get a stub, so every link has an end.
    for source in sources:
        for link in source["inputs"] + source["outputs"]:
            if link["item"] not in items:
                items[link["item"]] = {"name": link["item"], "stub": True}

    return {
        "scope": scope,
        "built": date.today().isoformat(),
        "attribution": "Data from the Old School RuneScape Wiki "
                       "(https://oldschool.runescape.wiki), CC BY-NC-SA 3.0",
        "skipped_recipe_rows": skipped,
        "items": sorted(items.values(), key=lambda i: i["name"]),
        "sources": sorted(sources, key=lambda s: s["id"]),
    }


def main() -> None:
    scope = sys.argv[1] if len(sys.argv) > 1 else "fish"
    if scope not in SCOPE_DIRS:
        sys.exit(f"Unknown scope {scope!r}; use one of: {', '.join(SCOPE_DIRS)}")
    graph = build(scope)
    out = wiki.RAW_DIR.parent / f"{scope}_graph.json"
    # The full graph is large, so it is written without indentation.
    indent = 1 if scope == "fish" else None
    separators = None if indent else (",", ":")
    out.write_text(
        json.dumps(graph, ensure_ascii=False, indent=indent, separators=separators),
        encoding="utf-8",
    )

    kinds: dict[str, int] = {}
    for source in graph["sources"]:
        kinds[source["kind"]] = kinds.get(source["kind"], 0) + 1
    stubs = sum(1 for i in graph["items"] if i.get("stub"))
    print(f"{len(graph['items'])} items ({stubs} stubs with no item data)")
    print(f"{len(graph['sources'])} sources: " + ", ".join(
        f"{k} {v}" for k, v in sorted(kinds.items(), key=lambda kv: -kv[1])))
    print(f"{graph['skipped_recipe_rows']} recipe rows skipped (courses, NPCs, no output)")
    print(f"Written to {out} ({out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
