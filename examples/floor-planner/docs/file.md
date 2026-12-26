# The .nook file

`save_design` gives a design as text and `restore_design` reads it back. The text holds everything, one object on each line. Lengths are in centimetres.

```
NOOK/2 "Small flat"
limit 60
room r1 hall "Hall" @ 0,0 150x400
room r2 bed "Bedroom" @ 150,0 300x400
door d1 r1:S|out +20 100
door d2 r1:E|r2 +160 80
window w1 r2:E +140 120
item i1 r2 double_bed 130,10 turn 0
next room=3 door=3 window=2 item=2
```

| Line | Parts |
|---|---|
| `NOOK/2` | The name of the design |
| `limit` | The limit in m² |
| `room` | Id, kind, name, position, width x height |
| `door` | Id, room and side, the room it leads to or `out`, offset, width |
| `window` | Id, room and side, offset, width |
| `item` | Id, room, kind, position, turn |
| `next` | The numbers the next new objects get. May be left out in a file written by hand |

Ids are a letter and a number: `r` for rooms, `d` for doors, `w` for windows and `i` for furniture. Lines that start with `#` are ignored. Offsets and positions work as described in [actions](actions.md).
