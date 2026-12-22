# Carried-object images (`carryImages.cs`)

Any mod that adds **movable object types** (objects a player can pick up and carry, such as building
pieces, carts or ladders) should ship a generated `carryImages.cs`. Without it, a few such mods on one
server crash every client while joining.

## The limit

The client gives every movable object type an image datablock, `Mounted_typeID_<id>_datablock`, which it
mounts when a player carries the object. For a type with no image declared in script, the client
generates one and numbers it from a counter that:

- starts at **800**,
- counts up once per generated image, and
- never skips an id that is already taken.

Vanilla's own movable types use 800–975, and vanilla declares sound datablocks with the fixed ids
1016–1019, 1022 and 1023 (the first is `revoke_ritual`). So **every mod on a server shares 40 ids,
976–1015**. The 41st generated image lands on 1016 and the client stops with:

```
SimObject::setId() - trying to register SimObject with the same mId [0] two times!
Previous obj: SFXProfile(revoke_ritual).
```

The `[0]` is the new image's old id. Nothing wraps around; the counter just runs into `revoke_ritual`.

The client log shows how much of the range a mod set uses. Look for the highest generated id:

```
ShapeBaseImageData id=1015 objectTypeID=2520
```

## The fix: declare the images without an id

A `ShapeBaseImageData` declared in script **without** an `id` gets its id from the engine's general
object range (1092 and up), like hundreds of vanilla datablocks do. When an image for a type already
exists, the client skips generating one, so the counter doesn't move.

These images are client-only. The client finds them by object type id and never sends their datablock
id over the network, so the server needs no change.

## Generating the file

`tools/gen_carry_images.py` (Python 3, no dependencies) writes the declarations from the mod's own
data:

```
python3 tools/gen_carry_images.py \
    --mod-dir path/to/YourMod \
    --out     path/to/YourMod/yolauncher/modpack/mods/YourMod/carryImages.cs
```

It reads:

- the object type registrations in the mod's server scripts (blocks with `id`, `ParentID` and
  `IsMovableObject`, as passed to `LiFx::registerObjectsTypes`), and
- every `*cm_objects*.xml` in the mod, for each type's `Complete` state.

It declares one image for each type the client would otherwise generate, using the client's own rule
and fields:

| The client generates an image when | Fields it sets |
|---|---|
| `IsMovableObject = 1` | `Object_typeID` = the type id |
| `ParentID` is not 1457 (Starting Island Decorations) | `shapeFile` = first shape of the first `Complete` state |
| the type has a `Complete` state | `mountPoint = 2` |

Types that already have an image declared in one of the mod's client scripts (`Object_typeID = N`)
are skipped.

Re-run the tool whenever you add, remove or re-model a movable type. In CI, `--check` fails when the
committed file is stale.

## Loading it

Load the file from your client mod's `cmod.cs` on `onDatablockLoad`, which runs before the client
generates images:

```torquescript
function YourMod::setup()
{
    LiFx::registerCallback($LiFx::hooks::onDatablockLoad, RegisterCarryImages, YourMod);
}

function YourMod::RegisterCarryImages()
{
    LiFx::loadRecursivelyInFolder("yolauncher/modpack/mods/YourMod", "carryImages.cs");
}
```

Point it at your mod's own folder, so it can't pick up another mod's file.
