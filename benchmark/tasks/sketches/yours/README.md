# Your own sketches

Put photographs of hand-drawn floor plans here, as `.jpg` or `.png`, with a `.nook` file of the same name that holds the correct home. A sketch without its `.nook` file is ignored.

For a photograph that works well: draw one line per wall, write each room's name and its width x height in metres inside it, mark doors with a gap and a slanted line, mark windows with a double line, and photograph it from straight above.

Then run `node benchmark/tasks/from_sketches.mjs`. It writes one task for each pair, scored in the same way as the drawn sketches.
