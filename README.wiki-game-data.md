# Wiki game data exporter

`export-wiki-game-data.py` exports TMWA monster stats, item stats, base
drop slots, and static NPC shops as a data-only Lua module for the wiki. It reads Git objects
without changing either checkout or contacting the game server or wiki.

From the tools checkout, with Python 3.10 or newer and Git:

```sh
revision=af0587ea76c8ab6002bacc746d4c121f567d9601
python3 export-wiki-game-data.py ../serverdata "$revision" \
    --clientdata ../clientdata > /tmp/tmw-snapshot.lua
```

Set `revision` to the commit to export. Use the revision
running on the production map server when preparing an update for the public
wiki. The client checkout must contain the commit pinned by `serverdata`.
If `../serverdata/client-data` is initialized, omit `--clientdata` to use it.

The output records both commits. Records use numeric IDs and display names
from the pinned client's `monsters.xml` and item XML. Monsters missing from
the client XML fall back to their server names. Exact server-name lookups
retain priority for compatibility; when a client-only name matches several
monsters, use an ID instead.

`shops[shop_id]` contains the shop's display name, map coordinates, sprite,
source location, and ordered `items` list. Each entry has an `item` ID and
its `price` in GP. The shop ID is the full server name, including any `#`
suffix that distinguishes NPCs with the same visible name.
`sold_by[item_id][shop_id]` gives the same price for use on item pages.
For example, `sold_by[3006]["Neko"]` is `50` GP for Tonori Delight.

Shop prices come from committed `shop` declarations loaded through
`npc/scripts.conf`. Fixed prices are used as written; `*N` (or legacy `-N`)
multiplies the item's database buy price by `N`. Uncommitted NPC files are
skipped with a warning. Hidden or script-opened shops are included, but the
snapshot does not determine access requirements, availability, or prices
for purchases implemented entirely in scripts. Runtime drop modifiers and
quest rewards are not included.

The wiki reads the generated file as
[Module:GameData/Snapshot](https://wiki.themanaworld.org/wiki/Module:GameData/Snapshot).
Publishing is a separate maintainer step and does not require changes to this
exporter.
