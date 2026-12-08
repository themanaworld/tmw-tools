#!/usr/bin/env python3
"""Export the committed TMWA databases as a data-only Scribunto module."""

import argparse
from pathlib import PurePosixPath
import re
import subprocess
import sys
import xml.etree.ElementTree as ET


MAP = "world/map"
MONSTER_STATS = (
    "level hp sp exp job_exp range attack_min attack_max defense magic_defense "
    "critical_defense str agi vit int dex luk sight chase scale race element "
    "mode speed attack_delay attack_motion damage_motion"
).split()
ITEM_STATS = (
    "type buy sell weight attack defense range magic_bonus slots gender "
    "equip_mask weapon_level equip_level view mode"
).split()
assert len(MONSTER_STATS) == 27 and len(ITEM_STATS) == 15


def load_snapshot(read):
    files = {"item": [], "mob": []}
    for line in read(f"{MAP}/conf/tmwa-map.conf").splitlines():
        match = re.fullmatch(r"\s*(item|mob)_db:\s*(\S+)\s*", line.split("//", 1)[0])
        if match:
            kind, filename = match.groups()
            path = PurePosixPath(filename)
            if not path.is_relative_to("db") or ".." in path.parts:
                raise ValueError(f"Unexpected database path: {filename}")
            files[kind].append(f"{MAP}/{path}")

    snapshot = {"items": {}, "monsters": {}, "dropped_by": {}}
    for kind, target in (("item", "items"), ("mob", "monsters")):
        if not files[kind]:
            raise ValueError(f"No {kind} database files configured")
        for path in files[kind]:
            for number, line in enumerate(read(path).splitlines(), 1):
                if not line.strip() or line.lstrip().startswith("//"):
                    continue
                fields = [field.strip() for field in line.split(",", 17 if kind == "item" else -1)]
                try:
                    records = snapshot[target]
                    ident = int(fields[0])
                    if ident <= 0 or ident in records:
                        raise ValueError(f"Invalid or duplicate ID: {ident}")
                    if kind == "item":
                        # The remaining field contains both scripts, which can contain commas.
                        if len(fields) != 18 or not fields[17].startswith("{"):
                            raise ValueError("Unexpected item row format")
                        stats = dict(zip(ITEM_STATS, map(int, fields[2:17]), strict=True))
                        # TMWA computes default buy/sell values from the original row.
                        buy, sell = stats["buy"], stats["sell"]
                        stats.update(buy=buy or sell * 2, sell=sell or buy // 2)
                        records[ident] = {"name": fields[1], "stats": stats}
                    else:
                        if len(fields) != 62:
                            raise ValueError("Unexpected monster row format")
                        stats = dict(zip(MONSTER_STATS, map(int, fields[3:30]), strict=True))
                        stats.update(mutation_count=int(fields[60]), mutation_strength=int(fields[61]))
                        drops = []
                        for i in range(30, 50, 2):
                            item, rate = map(int, fields[i:i + 2])
                            if not item:
                                continue
                            if item not in snapshot["items"]:
                                raise ValueError(f"Unknown drop item: {item}")
                            # TMWA clamps each configured slot before applying runtime modifiers.
                            rate = min(10000, max(1, rate))
                            drops.append({"item": item, "rate": rate, "slot": (i - 30) // 2 + 1})
                            sources = snapshot["dropped_by"].setdefault(item, {})
                            sources.setdefault(ident, []).append(rate)
                        records[ident] = {
                            "name": fields[1], "display_name": fields[2],
                            "stats": stats, "drops": drops,
                        }
                except ValueError as error:
                    raise ValueError(f"{path}:{number}: {error}") from error
    return snapshot


def npc_sources(read, path, active=()):
    if path in active:
        raise ValueError(f"Circular NPC import: {' / '.join((*active, path))}")
    for number, line in enumerate(read(path).splitlines(), 1):
        match = re.fullmatch(r"\s*(import|npc):\s*(\S+)\s*", line.split("//", 1)[0])
        if not match:
            continue
        kind, filename = match.groups()
        source = PurePosixPath(filename)
        if not source.is_relative_to("npc") or ".." in source.parts:
            raise ValueError(f"{path}:{number}: Unexpected NPC path: {filename}")
        if kind == "import":
            yield from npc_sources(read, f"{MAP}/{source}", (*active, path))
        else:
            yield f"{MAP}/{source}"


def add_shops(snapshot, read, committed_paths):
    items = snapshot["items"]
    # TMWA's name lookup retains the last matching item in ID order.
    item_ids = {item["name"]: ident for ident, item in sorted(items.items())}
    shops, sold_by = {}, {}
    for path in dict.fromkeys(npc_sources(read, f"{MAP}/npc/scripts.conf")):
        if path not in committed_paths:
            print(f"Skipping uncommitted NPC source: {path}", file=sys.stderr)
            continue
        for number, raw in enumerate(read(path).splitlines(), 1):
            line = raw.split("//", 1)[0].strip()
            if not re.match(r"^[^|]+\|\s*shop\s*\|", line):
                continue
            try:
                location, _, name, stock = (part.strip() for part in line.split("|"))
                map_name, x, y, direction = location.split(",")
                if not name or name in shops:
                    raise ValueError(f"Missing or duplicate shop name: {name!r}")
                sprite, *offers = stock.split(",")
                if not offers:
                    raise ValueError("Shop has no inventory")
                inventory = []
                for offer in offers:
                    item, price = (part.strip() for part in offer.split(":"))
                    numeric_id = int(item) if re.fullmatch(r"[0-9]+", item) else 0
                    ident = numeric_id or item_ids.get(item)
                    if ident not in items:
                        raise ValueError(f"Unknown shop item: {item!r}")
                    if not re.fullmatch(r"[*-]?[0-9]+", price):
                        raise ValueError(f"Invalid shop price: {price!r}")
                    if price.startswith(("*", "-")):
                        buy_price = items[ident]["stats"]["buy"] * int(price[1:])
                    else:
                        buy_price = int(price)
                    inventory.append({"item": ident, "price": buy_price})
                    # The purchase handler uses the first offer for that item.
                    sold_by.setdefault(ident, {}).setdefault(name, buy_price)
                shops[name] = {
                    "name": name.split("#", 1)[0], "map": map_name.strip(),
                    "x": int(x), "y": int(y), "direction": int(direction), "sprite": int(sprite),
                    "source": path, "line": number, "items": inventory,
                }
            except ValueError as error:
                raise ValueError(f"{path}:{number}: {error}") from error
    snapshot.update(shops=shops, sold_by=sold_by)


def add_display_names(snapshot, read, read_client):
    source = read(f"{MAP}/db/mob_db.conf")
    server_names = {}
    for block in re.findall(r"^\{[ \t]*\n(.*?)^\}", source, re.M | re.S):
        ident = re.search(r"^\s*Id:\s*(\d+)", block, re.M)
        name = re.search(r'^\s*Name:\s*"([^"\n]+)"', block, re.M)
        if ident and name:
            server_names[int(ident[1])] = name[1]
    if not server_names:
        raise ValueError("No monster display names found in mob_db.conf")

    client_monsters = ET.fromstring(read_client("monsters.xml"))
    monster_names = {}
    for element in client_monsters.findall("monster"):
        if element.get("id") and element.get("name"):
            ident = int(element.attrib["id"])
            name = element.attrib["name"]
            if monster_names.setdefault(ident, name) != name:
                raise ValueError(f"Conflicting client names for monster {ident}")
    if not monster_names:
        raise ValueError("No monster display names found in client data")

    item_names = {}
    visited = set()

    def read_items(filename):
        path = PurePosixPath(filename)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError(f"Unexpected client item include: {filename}")
        if path in visited:
            return
        visited.add(path)
        for element in ET.fromstring(read_client(str(path))):
            if element.tag == "include":
                read_items(element.attrib["name"])
            elif element.tag == "item" and element.get("name"):
                ident = int(element.attrib["id"])
                name = element.attrib["name"]
                if item_names.setdefault(ident, name) != name:
                    raise ValueError(f"Conflicting client names for item {ident}")

    read_items("items.xml")
    if not item_names:
        raise ValueError("No item display names found in client data")

    for target, names in (("monsters", server_names | monster_names), ("items", item_names)):
        by_name = {}
        for ident, record in sorted(snapshot[target].items()):
            if ident in names:
                name = names[ident]
                record["display_name"] = name
                by_name.setdefault(name, []).append(ident)
            else:
                record.pop("display_name", None)
        snapshot[f"{target}_by_name"] = by_name

    # Keep existing server-name lookups even if a client reuses that name.
    server_index = {}
    for ident in sorted(snapshot["monsters"]):
        if ident in server_names:
            server_index.setdefault(server_names[ident], []).append(ident)
    snapshot["monsters_by_name"].update(server_index)


def lua(value):
    if isinstance(value, str):
        # Lua 5.1 uses three-digit decimal byte escapes, not JSON's Unicode escapes.
        return '"' + "".join(
            chr(byte) if 32 <= byte < 127 and byte not in (34, 92) else f"\\{byte:03d}"
            for byte in value.encode("utf-8")
        ) + '"'
    if isinstance(value, int):
        return str(value)
    if isinstance(value, dict):
        return "{" + ", ".join(f"[{lua(key)}] = {lua(value[key])}" for key in sorted(value)) + "}"
    if isinstance(value, list):
        return "{" + ", ".join(map(lua, value)) + "}"
    raise TypeError(type(value))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("serverdata", help="Path to a serverdata Git checkout")
    parser.add_argument("revision", help="Git revision deployed to the game server")
    parser.add_argument("--clientdata", help="Client Git checkout (defaults to serverdata/client-data)")
    args = parser.parse_args()

    def git(*command):
        return subprocess.check_output(["git", "-C", args.serverdata, *command]).decode("utf-8").rstrip("\n")

    revision = git("rev-parse", "--verify", "--end-of-options", f"{args.revision}^{{commit}}")
    mode, kind, client_revision, path = git("ls-tree", revision, "--", "client-data").split()
    if (mode, kind, path) != ("160000", "commit", "client-data"):
        raise ValueError("Expected a pinned client-data submodule")
    client_repo = args.clientdata or f"{args.serverdata}/client-data"

    def read_client(path):
        return subprocess.check_output(
            ["git", "-C", client_repo, "show", f"{client_revision}:{path}"], text=True, encoding="utf-8"
        )

    def read(path):
        return git("show", f"{revision}:{path}")

    snapshot = load_snapshot(read)
    add_display_names(snapshot, read, read_client)
    npc_paths = set(git("ls-tree", "-r", "--name-only", "-z", revision, "--", f"{MAP}/npc").split("\0"))
    add_shops(snapshot, read, npc_paths)
    print("-- Generated by export-wiki-game-data.py. Do not edit by hand.")
    print("return {")
    print(f"  revision = {lua(revision)},")
    print(f"  client_revision = {lua(client_revision)},")
    for section, records in snapshot.items():
        print(f"  {section} = {{")
        for ident, record in sorted(records.items()):
            print(f"    [{lua(ident)}] = {lua(record)},")
        print("  },")
    print("}")


if __name__ == "__main__":
    main()
