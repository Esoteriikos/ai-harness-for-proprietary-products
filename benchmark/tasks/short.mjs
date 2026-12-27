// Short names for the requirements that tasks use most.
export const count = (of, is) => ({ check: "count", of, is });
export const rooms = (n) => [...Object.entries(n).map(([k, is]) => count(k, is)), { check: "only", kinds: [...new Set([...Object.keys(n), "hall"])] }];
export const area = (of, min, max) => ({ check: "area", of, ...(min !== undefined && { min }), ...(max !== undefined && { max }) });
export const total = (max) => ({ check: "total", max });
export const faces = (of, side) => ({ check: "faces", of, side });
export const door = (a, b, more = {}) => ({ check: "door", a, b, ...more });
export const noDoor = (a, b) => ({ check: "no_door", a, b });
export const size = (of, w, h) => ({ check: "size", of, w, h });
export const at = (of, x, y) => ({ check: "at", of, x, y });
export const has = (kind, inside, min = 1) => ({ check: "items", kind, in: inside, min });
export const beyond = (a, side, b) => ({ check: "beyond", a, side, b });
export const HALLS = "You may add halls, but no other rooms.";
