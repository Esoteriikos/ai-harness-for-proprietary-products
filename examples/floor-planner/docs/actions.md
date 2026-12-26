# Actions

An action answers with the ids of everything it touched. When it cannot be done, it says why and changes nothing.

## Rooms

**`add_room`** `kind, x, y, width, height, name?`
Adds a room with its north-west corner at `x, y`. Width runs east, height runs south. All four are in metres. Without a name the room is called after its kind.

**`change_room`** `room, name?, kind?`
Changes the name or the kind.

**`move_room`** `room, x, y`
Moves a room. Its doors, windows and furniture move with it. A door to a neighbour is only valid while the two rooms still touch there.

**`resize_room`** `room, width?, height?`
Changes the size. The middle of the room stays where it is, so the room grows or shrinks on both sides.

**`move_wall`** `room, side, by, alone?`
Moves one wall of a room. A positive `by` moves it east or south, a negative one moves it west or north. Rooms on the other side of the wall follow, so that they still touch. With `alone: true` they stay as they are.

**`remove_room`** `room`
Removes the room and its furniture. Doors and windows that belonged to it stay in the design and have to be removed separately.

## Doors and windows

**`add_door`** `room, to, side?, offset?, width?`
Adds a door from `room` to another room, or to `out`. A door to `out` needs a `side`. Without an `offset` the door goes in the middle of the shared wall. Without a `width` it is 90 cm wide.

**`add_window`** `room, side, offset?, width?`
Adds a window in an outside wall. Without an `offset` it goes in the middle. Without a `width` it is 120 cm wide.

The `offset` of a door or window is the distance from the middle of the wall to the middle of the opening. It is negative towards the north or west.

**`change_door`** `door, offset?, width?` and **`change_window`** `window, offset?, width?`
Move or widen an opening.

**`remove_door`** `door` and **`remove_window`** `window`
Remove an opening.

## Furniture

**`add_furniture`** `room, kind, x, y, turn?`
Places a piece of furniture. `x, y` is its north-west corner, measured from the north-west corner of the design, the same as for rooms. `turn: 90` swaps its width and depth.

| Kind | Width × depth in cm |
|---|---|
| `double_bed` | 160 × 200 |
| `single_bed` | 90 × 200 |
| `wardrobe` | 120 × 60 |
| `sofa` | 200 × 90 |
| `table` | 140 × 80 |
| `desk` | 120 × 60 |
| `toilet` | 40 × 70 |
| `shower` | 90 × 90 |
| `bathtub` | 170 × 70 |
| `basin` | 60 × 50 |
| `stove` | 60 × 60 |
| `fridge` | 60 × 70 |
| `counter` | 120 × 60 |
| `washer` | 60 × 60 |

**`move_furniture`** `item, room?, x?, y?, turn?`
Moves a piece, also to another room.

**`remove_furniture`** `item`
Removes a piece.

## Help with positions

**`place_next_to`** `next_to, side, kind, width, height, line_up?, name?`
Adds a room that touches `next_to` on the given side. `line_up` is `start` (north or west end), `centre` or `end`. It is `start` when left out.

**`align`** `room, with, side`
Moves `room` so that its side is in line with the same side of `with`.

**`find_free_space`** `width, height, next_to?`
Lists up to eight places where a room of that size would touch the home without overlapping anything. The place with the longest shared wall comes first.
