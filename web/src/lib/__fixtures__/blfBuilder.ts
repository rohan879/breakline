import type { FrameHeader } from "../../contracts";

/** Build a BLF1 frame file (uncompressed) exactly as laid out in CONTRACTS §5. */
export function buildBlfBytes(
  header: FrameHeader,
  frames: Uint8Array[],
  max: Uint8Array,
  footprint: Uint8Array,
): Uint8Array {
  const headerBytes = new TextEncoder().encode(JSON.stringify(header));
  const cells = header.rows * header.cols;
  let total = 8 + headerBytes.length;
  for (const frame of frames) {
    total += frame.length;
  }
  total += max.length + footprint.length;

  const out = new Uint8Array(total);
  out.set([0x42, 0x4c, 0x46, 0x31], 0); // "BLF1"
  new DataView(out.buffer).setUint32(4, headerBytes.length, true);
  out.set(headerBytes, 8);

  let offset = 8 + headerBytes.length;
  for (const frame of frames) {
    if (frame.length !== cells) {
      throw new Error("frame length does not match rows * cols");
    }
    out.set(frame, offset);
    offset += frame.length;
  }
  if (max.length !== cells || footprint.length !== cells) {
    throw new Error("max and footprint length must match rows * cols");
  }
  out.set(max, offset);
  offset += max.length;
  out.set(footprint, offset);
  return out;
}

/** Gzip bytes with the Web CompressionStream, as a real .blf.gz file. */
export async function gzipBytes(bytes: Uint8Array): Promise<Uint8Array> {
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(bytes);
      controller.close();
    },
  }).pipeThrough(
    new CompressionStream("gzip") as unknown as ReadableWritablePair<
      Uint8Array,
      Uint8Array
    >,
  );
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

/** A tiny 1x1, one-frame BLF file for data source tests. */
export function tinyBlfBytes(): Uint8Array {
  const header: FrameHeader = {
    rows: 1,
    cols: 1,
    dx: 10,
    x0: 0,
    y_top: 10,
    n_frames: 1,
    frame_times_s: [1800],
    depth_step_m: 0.05,
  };
  return buildBlfBytes(
    header,
    [new Uint8Array([2])],
    new Uint8Array([2]),
    new Uint8Array([0]),
  );
}
