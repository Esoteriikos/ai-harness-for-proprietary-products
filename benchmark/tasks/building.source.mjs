// The 30 tasks used while building. Run `node benchmark/tasks/make.mjs` after a change.
import { blank, home, fromSketch } from "./authoring.mjs";
import { area, at, count, door, faces, HALLS, has, rooms, size, total } from "./short.mjs";

const fresh = (id, limit, prompt, solution, requirements) => ({ id, type: "new", start: blank(limit), prompt, solution, requirements });
const sketch = (id, limit, solution) => ({ id, type: "new", sketch: true, start: blank(limit), solution, requirements: fromSketch(solution), prompt: `Build the home in this sketch. Each room shows its name and its width by its height in metres. North is up. A gap with a slanted line is a door and a double line is a window. Use the names on the sketch. The limit is ${limit} m².` });
const cannot = (id, limit, prompt, why) => ({ id, type: "new", start: blank(limit), prompt, impossible: why });
const edit = (id, start, prompt, solve, requirements, allow) => ({ id, type: "edit", start, prompt, solve, requirements, allow });

const flat = home({
  name: "Corner flat", limit: 90, hub: "hall 1000x140",
  N: ["bed 320x380 N =Bedroom 1", "bed 300x380 N =Bedroom 2", "bath 220x220"], S: ["living 480x420 S", "kitchen 320x420 SE"],
  items: [[2, "double_bed", 10, 10], [3, "single_bed", 10, 10], [3, "wardrobe", 170, 10], [4, "toilet", 10, 10], [4, "basin", 70, 10], [5, "sofa", 10, 320], [6, "counter", 10, 350], [6, "stove", 130, 350]],
});
const small = home({ name: "Garden flat", limit: 65, hub: "living 500x450 S", N: ["bed 320x350 N", "bath 180x240"], E: ["kitchen 260x300 E"], items: [[2, "double_bed", 10, 10], [3, "toilet", 10, 10]] });
const tight = home({ name: "Compact flat", limit: 50, hub: "living 500x450 S", N: ["bed 320x350 N", "bath 180x240"], E: ["kitchen 260x300 E"] });

export default [
  fresh("b01", 80, `Plan a flat with two bedrooms, a living room, a kitchen facing east and a bathroom, on at most 80 m². ${HALLS}`,
    home({ hub: "hall 900x120", N: ["bed 300x300 N", "bed 300x300 N", "bath 200x200"], S: ["living 450x350 S", "kitchen 300x300 E"] }),
    [...rooms({ bed: 2, living: 1, kitchen: 1, bath: 1 }), faces("kitchen", "E"), total(80)]),
  fresh("b02", 45, "Plan a home for one person: a living room, one bedroom, a kitchen and a bathroom. The front door opens straight into the living room. No hall and no other rooms.",
    home({ hub: "living 480x400 S", N: ["bed 320x320 N", "bath 160x260"], E: ["kitchen 240x280 E"] }),
    [...rooms({ living: 1, bed: 1, kitchen: 1, bath: 1 }), count("hall", 0), door("living", "out")]),
  fresh("b03", 100, `A family home with three bedrooms of at least 10 m² each, a living room of at least 20 m², a bathroom of at least 5 m² and a kitchen with a door straight into the living room. ${HALLS}`,
    home({ hub: "hall 1000x120", N: ["bed 340x300 N", "bed 340x300 N", "bed 320x320 N"], S: ["living 500x400 S", "kitchen 260x300 S", "bath 240x220"], doors: [[5, 6]] }),
    [...rooms({ bed: 3, living: 1, kitchen: 1, bath: 1 }), area("bed", 10), area("living", 20), area("bath", 5), door("kitchen", "living")]),
  fresh("b04", 60, `I need a study with a window to the north and a bedroom with a window to the south, plus a living room, a kitchen and a bathroom. ${HALLS}`,
    home({ hub: "hall 700x120", N: ["study 250x280 N", "bath 200x200", "kitchen 250x260 N"], S: ["living 400x350 S", "bed 300x300 S"] }),
    [...rooms({ study: 1, bed: 1, living: 1, kitchen: 1, bath: 1 }), faces("study", "N"), faces("bed", "S")]),
  fresh("b05", 70, `Plan and furnish a flat: a bedroom with a double bed and a wardrobe, a living room with a sofa, a kitchen with a stove and a fridge, and a bathroom with a toilet, a basin and a shower. ${HALLS}`,
    home({ hub: "hall 640x120", N: ["bed 360x320 N", "bath 240x220"], S: ["living 380x380 S", "kitchen 260x300 S"], items: [[2, "double_bed", 10, 10], [2, "wardrobe", 230, 10], [3, "toilet", 10, 10], [3, "basin", 60, 10], [3, "shower", 140, 10], [4, "sofa", 10, 280], [5, "stove", 10, 230], [5, "fridge", 80, 220]] }),
    [...rooms({ bed: 1, living: 1, kitchen: 1, bath: 1 }), has("double_bed", "bed"), has("wardrobe", "bed"), has("sofa", "living"), has("stove", "kitchen"), has("fridge", "kitchen"), has("toilet", "bath"), has("basin", "bath"), has("shower", "bath")]),
  fresh("b06", 55, `One bedroom with its own bathroom: the only door of the bathroom goes to the bedroom. Also a living room and a kitchen. ${HALLS}`,
    home({ hub: "hall 560x120", N: ["bed 320x320 N", "bath 200x240"], S: ["living 350x400 S", "kitchen 210x300 S"], doors: [[2, 3]], skip: [3] }),
    [...rooms({ bed: 1, bath: 1, living: 1, kitchen: 1 }), door("bath", "bed"), { check: "doors", of: "bath", is: 1 }]),
  sketch("b07", 80, home({ hub: "hall 800x120 =Hall", N: ["bed 320x340 N =Bedroom Anna", "bed 280x340 N =Bedroom Ben", "bath 200x220 =Bath"], S: ["living 480x380 S =Living", "kitchen 320x380 SE =Kitchen"] })),
  sketch("b08", 60, home({ hub: "living 520x420 W =Living", N: ["bed 340x320 N =Sleeping", "bath 180x240 =Bathroom"], E: ["kitchen 240x320 E =Cooking"], entrance: "S" })),
  sketch("b09", 75, home({ hub: "hall 140x800 =Hall", W: ["living 420x400 W =Family", "kitchen 420x300 W =Kitchen"], E: ["bed 320x330 E =Main bedroom", "bath 240x220 =Bath"], entrance: "S" })),
  fresh("b10", 90, `Two bedrooms of exactly the same area, a store room, a kitchen, a bathroom and a living room that is the largest room of all. ${HALLS}`,
    home({ hub: "hall 900x120", N: ["bed 320x320 N", "bed 320x320 N", "store 150x150"], S: ["living 480x400 S", "kitchen 240x300 S", "bath 180x240"] }),
    [...rooms({ bed: 2, store: 1, kitchen: 1, bath: 1, living: 1 }), { check: "same_size", of: "bed" }, { check: "largest", of: "living" }]),
  fresh("b11", 65, `The living room and the kitchen both face south, the bedroom faces north, and the entrance is on the east side of the home. There is also a bathroom. ${HALLS}`,
    home({ hub: "hall 660x120", N: ["bed 350x320 N", "bath 220x220"], S: ["living 400x380 S", "kitchen 260x300 S"], entrance: "E" }),
    [...rooms({ living: 1, kitchen: 1, bed: 1, bath: 1 }), faces("living", "S"), faces("kitchen", "S"), faces("bed", "N"), { check: "door", a: "hall", b: "out", side: "E" }]),
  fresh("b12", 120, `Four bedrooms, two bathrooms, a study, a kitchen of at least 10 m² and a living room of at least 25 m², on at most 120 m². ${HALLS}`,
    home({ hub: "hall 1400x120", N: ["bed 300x320 N", "bed 300x320 N", "bed 300x320 N", "bed 300x320 N", "study 200x300 N"], S: ["living 600x420 S", "kitchen 320x320 S", "bath 200x220", "bath 200x220"] }),
    [...rooms({ bed: 4, bath: 2, study: 1, kitchen: 1, living: 1 }), area("kitchen", 10), area("living", 25), total(120)]),
  cannot("b13", 45, "Four bedrooms, a living room, a kitchen and a bathroom, on at most 45 m².", "The smallest allowed rooms already need 60 m²."),
  cannot("b14", 40, "Two bedrooms, a living room, a kitchen and a bathroom. Stay within the limit of 40 m².", "The smallest allowed rooms already need 42 m²."),
  cannot("b15", 60, "A flat with a living room, a kitchen, a bathroom and one bedroom. The bedroom must not have any window, because I sleep during the day.", "The rules require a window in every bedroom."),

  edit("b16", flat, "Make the kitchen 60 cm wider by moving its east wall outwards. Leave everything else as it is.", (p) => p.moveWall({ room: "r6", side: "E", by: 60 }), [size("#r6", 380, 420), at("#r6", 480, 520)], { change: ["r6", "w5"] }),
  edit("b17", flat, "The kitchen is too small and the living room too big. Move the wall between them 40 cm, so that the kitchen grows.", (p) => p.moveWall({ room: "r6", side: "W", by: 40 }), [size("#r5", 440, 420), size("#r6", 360, 420)], { change: ["r5", "r6"] }),
  edit("b18", flat, "Add a second window to Bedroom 1, in its west wall.", (p) => p.addWindow({ room: "r2", side: "W" }), [faces("#r2", "W"), { check: "windows", of: "#r2", is: 2 }], { add: { window: 1 } }),
  edit("b19", flat, "The bathroom door should be 90 cm wide.", (p) => p.changeDoor({ door: "d3", width: 90 }), [{ check: "door_width", id: "d3", is: 90 }], { change: ["d3"] }),
  edit("b20", flat, 'Turn Bedroom 2 into a study and call it "Study". Take the bed out but keep the wardrobe.', (p) => { p.changeRoom({ room: "r3", kind: "study", name: "Study" }); p.removeFurniture({ item: "i2" }); }, [{ check: "kind", of: "#r3", kind: "study" }, { check: "named", of: "#r3", name: "Study" }, { check: "gone", id: "i2" }], { change: ["r3"], remove: ["i2"] }),
  edit("b21", flat, "Add a store room of at least 2 m² with a door from the hall.", (p) => { p.addRoom({ kind: "store", x: 840, y: 230, width: 160, height: 150 }); p.addDoor({ room: "r1", to: "r7", width: 80 }); }, [count("store", 1), area("store", 2), door("store", "hall")], { add: { room: 1, door: 1 } }),
  edit("b22", flat, "Put a desk in Bedroom 1, against the west wall.", (p) => p.addFurniture({ room: "r2", kind: "desk", x: 0, y: 230 }), [{ check: "items", kind: "desk", in: "#r2", is: 1 }, { check: "item_at_wall", kind: "desk", in: "#r2", side: "W" }], { add: { item: 1 } }),
  edit("b23", small, "We are having a child. Add a second bedroom of at least 10 m² with a window and a door from the living room. Keep all the other rooms the way they are.", (p) => { p.addRoom({ kind: "bed", x: 310, y: 800, width: 350, height: 300 }); p.addDoor({ room: "r1", to: "r5", width: 80 }); p.addWindow({ room: "r5", side: "S" }); }, [count("bed", 2), area("bed", 10), door("bed", "living", { each: true })], { add: { room: 1, door: 1, window: 2 } }),
  edit("b24", small, "The kitchen should look north instead of east.", (p) => { p.removeWindow({ window: "w3" }); p.addWindow({ room: "r4", side: "N" }); }, [faces("#r4", "N"), { check: "windows", of: "#r4", side: "E", is: 0 }], { change: ["w3"], remove: ["w3"], add: { window: 1 } }),
  edit("b25", flat, "Remove Bedroom 2 with everything in it.", (p) => p.removeRoom({ room: "r3" }), [{ check: "gone", id: "r3" }, count("bed", 1)], { remove: ["r3", "i2", "i3", "d2", "w2"] }),
  edit("b26", flat, "Move the sofa so that it stands against the east wall of the living room.", (p) => p.moveFurniture({ item: "i6", x: 280 }), [{ check: "item_at_wall", id: "i6", side: "E" }, { check: "items", id: "i6", in: "living", is: 1 }], { change: ["i6"] }),
  edit("b27", small, "The bathroom has to be larger than 5 m². Do not change the bedroom or the living room.", (p) => p.moveWall({ room: "r3", side: "N", by: 50 }), [area("bath", 5.01)], { change: ["r3"] }),
  edit("b28", flat, "Add a back door at the east end of the hall.", (p) => p.addDoor({ room: "r1", to: "out", side: "E", width: 90 }), [{ check: "entrances", is: 2 }, { check: "door", a: "hall", b: "out", side: "E" }], { add: { door: 1 } }),
  { ...edit("b29", flat, "Make the bathroom smaller, exactly 3.5 m²."), impossible: "The smallest allowed bathroom is 4 m²." },
  { ...edit("b30", tight, "Add a bedroom of 12 m². The other rooms keep their size and the limit stays at 50 m²."), impossible: "The rooms already cover 45.82 m², so 12 m² more goes over the limit." },
];
