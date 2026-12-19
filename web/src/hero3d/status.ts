/**
 * Building status from the logged `RunRecord.flooded_buildings` (IMPACTS §2 at
 * full precision). The BLF max layer is quantised to 5 cm, so reclassifying
 * from it disagrees with the recorded counts; never do that here.
 */

export const STATUS_NONE = 0;
export const STATUS_FLOODED = 1;
export const STATUS_PROTECTED = 2;

/**
 * Flooded; protected = flooded in the do-nothing reference but not in this
 * run; else none. Outbuildings (`units = 0`) never count as properties, so
 * they stay none.
 */
export function buildingStatuses(
  units: readonly number[],
  flooded: readonly number[],
  referenceFlooded: readonly number[] | null,
): Uint8Array {
  const out = new Uint8Array(units.length);
  const mark = (ids: readonly number[], status: number) => {
    for (const id of ids) {
      if (!Number.isInteger(id) || id < 0 || id >= units.length) {
        throw new Error(`flooded building ${id} is not in buildings.geojson`);
      }
      if (units[id]! > 0) out[id] = status;
    }
  };
  if (referenceFlooded !== null) mark(referenceFlooded, STATUS_PROTECTED);
  mark(flooded, STATUS_FLOODED);
  return out;
}
