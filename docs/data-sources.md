# Data sources

Findings from live queries against the OSRS Wiki Bucket API, 22 December 2026. These replace the guesses in the original handover.

## OSRS Wiki Bucket API

    GET https://oldschool.runescape.wiki/api.php?action=bucket&format=json&query=<bucket query>

- Works with no key or login.
- Send a descriptive User-Agent. The wiki asks for a contact in it; choose one before running a full fetch.
- Content is CC BY-NC-SA 3.0: credit the wiki, non-commercial, share alike.

### Query syntax

- `select('*')` is **not** allowed (`Invalid field name: *`). Name every field.
- `page_name` can be selected and filtered on in every bucket, though it is not in the schemas.
- Paging: `.limit(n).offset(m)`. `limit(5000)` returned a full page; 500 and 1000 work too. Treat 5000 as the maximum until proven otherwise.
- Fields marked `repeated` come back as arrays, for example `"item_id":["377"]`.
- `*_json` fields are JSON strings and must be decoded a second time.
- A bucket's schema can be read at `https://oldschool.runescape.wiki/w/Bucket:<Name>?action=raw`.

### `infobox_item`

Fields used: `item_id` (array), `item_name`, `image` (array of `File:...png`), `examine`.

    {"item_name":"Raw lobster","image":["File:Raw lobster.png"],"item_id":["377"]}

### `recipe`

Schema: `uses_material`, `uses_tool`, `uses_facility`, `uses_skill` (all repeated page links), `is_members_only`, `is_boostable`, `source_template`, `production_json`.

`production_json` holds the recipe itself:

    {
      "ticks": "5",
      "materials": [{"quantity":"1","name":"Copper ore"}, {"quantity":"1","name":"Tin ore"}],
      "facilities": "Furnace",
      "skills": [{"experience":"6.2","level":"1","name":"Smithing","boostable":""}],
      "members": false,
      "output": {"quantity":"1","name":"Bronze bar","cost":80,"subtxt":"Normal furnace"}
    }

Traps:

- Some rows are not item recipes. `source_template` `skill info` rows (such as Agility courses) have empty `materials` and `output`. Skip rows with no output name.
- `tools` and `facilities` can be an empty string instead of a list.
- Numbers are strings (`"6.2"`, `"1"`), and XP can be `"Varies"`.
- Ornament kits appear as recipes (`Dragon defender` + kit → `Dragon defender (t)`), so revert loops will need handling.

### `dropsline`

Schema: `item_name`, `drop_json`, `rare_drop_table`. `page_name` is the monster's page.

    {
      "Dropped from": "Lizardman shaman", "Dropped item": "Dragon warhammer",
      "Rarity": "1/3,000", "Rolls": 1,
      "Quantity Low": 1, "Quantity High": 1, "Drop Quantity": "1",
      "Drop type": "combat", "Drop level": "150", "Drop Value": 72000
    }

Rarity is text (`1/3,000`, and likely words such as `Always`), so it needs parsing.

### `storeline` (name confirmed)

Fields: `sold_by`, `sold_item`, `sold_item_image`, `store_buy_price`, `store_sell_price`, `store_currency`, `store_delta`, `store_stock`, `store_buy_multiplier`, `store_sell_multiplier`, `restock_time`, `store_notes`, `sold_item_json`.

Prices can be `N/A`.

### `infobox_monster`

Includes `name`, `id` (array), `image`, `combat_level`, `hitpoints`, `slayer_level`, `attribute` and combat stats. A page can hold several versions, each a row with its own `version_anchor` (such as `Post-quest`); the default version's row is the one that includes the `default_version` field. Drop tables named `Vorkath#Post-quest` match the version anchor. `fetch_fish` fetches these rows for every monster that drops a fish, and `build_graph` adds `image` and `combat_level` to the monster sources (240 of 241; Grotesque Guardians has no monster infobox).

Images are served at full size from `/images/<File>.png` and as thumbnails from `/images/thumb/<File>.png/64px-<File>.png`, which also works for images smaller than 64 pixels. In December the wiki swaps in Christmas versions of some images.

There is no "is boss" field, so bosses will need a list from elsewhere, such as the wiki's boss category or oldschoolbot's boss index.

### Batched queries

`bucket.Or` matches several values in one request:

    .where(bucket.Or({'item_name','Raw lobster'},{'item_name','Lobster'}))

Batches of 40 names work. Repeated fields such as `uses_material` can be matched the same way.

### Gathering, chests and raids

There is no fishing bucket. `Mine` and `Logs` buckets exist for mining and woodcutting (not yet inspected).

`dropsline` covers more than monsters. Its `Dropped from` values for raw shark include:

- **fishing spots:** `Boat fishing spot (big net, harpoon)#Harpoon`
- **minigames and activities:** `Drift net fishing#Levels 90–99`, `Barbarian Assault/Gambles#High`
- **raids and chests:** `Chest (Tombs of Amascut)`, `Brimstone chest`
- **openables:** `Bowl of fish`, `Barracuda salvage`

The part after `#` names a sub-table on that page.

## Fish scope (first fetch)

`py -m silkchasm.fetch_fish` seeds from `Category:Fish` (146 pages) and fetched, on 22 December 2026:

| Query | Rows |
|---|---|
| Item rows | 154 |
| Recipes making a fish | 142 |
| Recipes using a fish | 195 |
| Drop rows | 859, from 405 distinct sources |
| Shop rows | 237 |

Six seeds have no item row. Four are not items (`Fish`, `Chambers of Xeric/Food`, and two starter-pack variants). `Goblin fish` and `Puffer Fish` need checking.

### Extraction

`py -m silkchasm.build_graph fish` reads the cache and writes `data/fish_graph.json`: 235 items (95 of them stubs outside the scope, such as feathers used as bait) and 710 sources (monster 241, recipe 186, gathering 145, reward 86, shop 36, thieving 10, hunter 3, sailing 3).

Known issues:

- **Fishing appears twice.** Once as `recipe` "skill info" rows (level, tool, spot) and once as `dropsline` fishing-spot tables (rates). They are not merged yet.
- **119 drop rates are words**, not fractions: Common, Varies, Rare, Very rare, Once, Uncommon. They keep the text and have no `rate`.
- **Variants are merged by name.** Shark (Last Man Standing) and the quest copy share the Shark item, with all three IDs.
- **No bosses are flagged yet.** Bosses appear as `monster` sources.
- **Recipes such as Enchanted lyre(i) appear several times**, once per input variant.

## Whole-bucket sizes

Counted on 22 December 2026 by paging through `page_name` only, 5,000 rows a request:

| Bucket | Rows | Requests |
|---|---|---|
| `dropsline` | 40,109 | 9 |
| `infobox_item` | 17,140 | 4 |
| `infobox_scenery` | 14,525 | 3 |
| `recipe` | 8,089 | 2 |
| `storeline` | 6,409 | 2 |
| `infobox_monster` | 3,377 | 1 |
| `drop_table_sources` | 778 | 1 |
| `infobox_shop` | 524 | 1 |

Downloading every bucket the graph needs takes about 25 requests.

### `Mine` and `Logs` are not gathering data

Both are empty or unrelated: `Mine` has 0 rows, and `Logs` is the wiki's Lua module error log. Mining and woodcutting are in `recipe` as `skill info` rows instead, like fishing.

### `skill info` rows are not all gathering

`recipe` rows per skill (`skill info` / `recipe`):

| Skill | skill info | recipe |
|---|---|---|
| Agility | 550 | 1 |
| Prayer | 460 | 32 |
| Thieving | 335 | 0 |
| Firemaking | 216 | 32 |
| Woodcutting | 123 | 27 |
| Hunter | 121 | 5 |
| Mining | 120 | 2 |
| Slayer | 22 | 13 |
| Farming | 21 | 138 |
| Runecraft | 16 | 196 |
| Construction | 10 | 961 |

`build_graph` currently treats every `skill info` row as producing its page's item. That holds for Fishing, Mining, Woodcutting and probably Hunter. It is wrong for skills that **use up** the item: a Prayer row on a bones page means burying the bones, and a Firemaking row on a logs page means burning them. Agility rows are courses, and Thieving rows are on NPC and stall pages (their loot is in `dropsline` as drop type `thieving`). The full build must decide the direction per skill.

### Shared drop tables

`drop_table_sources` (`table_name`, `quantity`, `rolls`, `rarity`, `drop_type`, ...) links monsters to shared tables such as the rare drop table and herb drop table. The tables' items are listed once, on the table's own page, so a monster's full loot needs both buckets.

## Full graph

`py -m silkchasm.fetch_all` downloads the buckets above whole, plus the shared drop table pages, into `data/raw/all/`. `py -m silkchasm.build_graph all` writes `data/all_graph.json` (13 MB, without indentation). Built 22 December 2026: 13,835 items (1,317 stubs) and 10,084 sources.

How the build reads the data:

- **Gathering is mostly in `dropsline`.** Rocks, trees, fishing spots and farming patches are drop sources with drop types `mining`, `woodcutting`, `fishing` and `farming` ("Yew tree" drops Yew logs, Always).
- **`skill info` rows**, by the first skill they list:
  - Fishing, Mining, Woodcutting, Hunter, on an item page: the action yields that item. If a drop source has the row's name (the Runite ore page's row is named "Runite rocks"), the row's level, tools and bait go onto that source; otherwise it becomes a `gathering` source of its own (most fishing).
  - Prayer, Firemaking, on an item page: a `training` source that uses the item up (burying bones, burning logs). The place goes in the name, since one item can be trained several ways.
  - Not on an item page (trees, rocks, NPCs): the level and tools go onto the drop source of that name, unless it is a combat source.
  - Anything else (Agility obstacles, quest objects) is skipped: 204 rows.
- **Drop sources are keyed by name and drop type**, since one NPC page can hold combat drops and pickpocket loot.
- **Shared drop tables** (Gem, Herb, Rare, Useful herb, Combat herb) are not in `dropsline`: their entries use `bucket=No`. Their contents come from the `{{DropsLine}}` templates on their pages. The three herb tables are redirects to sections of the `Drop table` page. Each becomes a `drop table` source whose `rolled_by` lists the monsters (from `drop_table_sources`) and tables that roll it.
- **Images**: monsters from `infobox_monster`, rocks, trees and chests from `infobox_scenery`. Shops have no image in the data.

The most-linked items: Coins (708 sources, 233 uses), Bones (519 sources), the uncut gems (about 500 sources each), and planks (156 uses for oak). The viewer shows at most 120 sources or uses per side.

## Still unknown

- Whether shops can be given images (`infobox_shop` has none).
- How to mark bosses (no field for it).

## Fallback: oldschoolbot

https://github.com/oldschoolgg/oldschoolbot (MIT). See the handover notes for file paths and traps. Use it to fill gaps, such as the boss list.

## Local tools

This machine has Python 3.14 (run as `py`, not `python`) and Node 24.
