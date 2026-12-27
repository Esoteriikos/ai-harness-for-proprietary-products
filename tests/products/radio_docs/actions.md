# Radio programme

`add_slot` adds a slot. `start` is in minutes after the programme begins. Without a `length` the slot takes 45 minutes.

`move_slot` moves a slot later by `by` minutes, or earlier when `by` is negative. The slots after it move along.

`drop_slot` removes a slot. The gap stays.

At most 120 minutes can be planned.
