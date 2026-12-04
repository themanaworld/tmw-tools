# Wiki game data exporter

`export-wiki-game-data.py` exports TMWA monster stats, item stats, and base
drop slots as a data-only Lua module for the wiki. It reads Git objects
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
Runtime drop modifiers, shops, and quest rewards are not included.

The wiki reads the generated file as
[Module:GameData/Snapshot](https://wiki.themanaworld.org/wiki/Module:GameData/Snapshot).
Publishing is a separate maintainer step and does not require changes to this
exporter.
