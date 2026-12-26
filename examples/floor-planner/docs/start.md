# Nook in five minutes

Nook is a planner for homes on one floor. A *design* is a set of rooms with doors, windows and furniture, and a limit on how much floor the home may cover.

Every design has an id, such as `demo`. All actions take the id of the design they work on as `design_id`.

A usual order of work:

1. `new_design`, or `copy_design` to try something without touching the original.
2. `add_room` or `place_next_to` for the rooms. Two rooms that share a wall must touch exactly. A gap of any size means there is no shared wall.
3. `add_door` between rooms that touch, and one door to the outside.
4. `add_window` on outside walls.
5. `add_furniture`.
6. `validate_design`, which lists every rule that is broken.

A design may break rules while you work on it. Nothing stops you from saving it.

`get_design` shows the whole design as data. `export_image` draws it. North is up in every picture.
