# Rules

`validate_design` checks these rules. They are house rules of the planner, not a building code.

| Rule | Meaning |
|---|---|
| `ROOMS_OVERLAP` | Rooms may touch but not overlap |
| `ROOM_TOO_SMALL` | Each kind of room has a smallest area, see below |
| `ROOM_TOO_NARROW` | Each kind of room has a smallest width, see below |
| `BED_WITHOUT_WINDOW` | A bedroom needs a window |
| `OVER_LIMIT` | The rooms together may not cover more than the limit. Halls are not counted |
| `NO_ENTRANCE` | At least one door leads outside |
| `UNREACHABLE` | Every room can be reached from an entrance through doors |
| `DOOR_OFF_WALL` | A door lies completely on a shared wall, or on an outside wall when it leads to `out` |
| `DOOR_TOO_NARROW` | Every door is at least 80 cm wide, including the entrance |
| `WINDOW_OFF_WALL` | A window lies completely on an outside wall |
| `OPENINGS_CLASH` | Doors and windows do not overlap each other |
| `ITEM_OUTSIDE_ROOM` | Furniture stays inside its room |
| `ITEMS_OVERLAP` | Furniture does not overlap other furniture |
| `ITEM_BLOCKS_DOOR` | The floor on both sides of a door stays clear, 60 cm deep and as wide as the door |

| Kind | Smallest area | Smallest width |
|---|---|---|
| `bed` | 9 m² | 250 cm |
| `living` | 14 m² | 300 cm |
| `kitchen` | 6 m² | 180 cm |
| `bath` | 3 m² | 150 cm |
| `hall` | 2 m² | 100 cm |
| `study` | 6 m² | 200 cm |
| `store` | 1 m² | 80 cm |
