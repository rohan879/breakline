import type { FrameHeader } from "../contracts";

export interface DecodedFrames {
  header: FrameHeader;
  frames: Uint8Array[];
  max: Uint8Array;
  footprint: Uint8Array;
}

const GZIP_MAGIC_0 = 0x1f;
const GZIP_MAGIC_1 = 0x8b;
// "BLF1"
const BLF_MAGIC = [0x42, 0x4c, 0x46, 0x31] as const;
const PREFIX_LEN = 8;

function isGzip(bytes: Uint8Array): boolean {
  return (
    bytes.length >= 2 &&
    bytes[0] === GZIP_MAGIC_0 &&
    bytes[1] === GZIP_MAGIC_1
  );
}

function hasBlfMagic(bytes: Uint8Array): boolean {
  if (bytes.length < BLF_MAGIC.length) {
    return false;
  }
  return BLF_MAGIC.every((byte, index) => bytes[index] === byte);
}

async function gunzip(bytes: Uint8Array): Promise<Uint8Array> {
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(bytes);
      controller.close();
    },
  }).pipeThrough(
    new DecompressionStream("gzip") as unknown as ReadableWritablePair<
      Uint8Array,
      Uint8Array
    >,
  );
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

function positiveInt(value: unknown, name: string): number {
  if (typeof value !== "number" || !Number.isInteger(value) || value < 1) {
    throw new Error(`BLF header field ${name} must be a positive integer`);
  }
  return value;
}

function nonNegativeInt(value: unknown, name: string): number {
  if (typeof value !== "number" || !Number.isInteger(value) || value < 0) {
    throw new Error(`BLF header field ${name} must be a non-negative integer`);
  }
  return value;
}

/**
 * Decode a BLF frame file (gzip-compressed or already decompressed).
 * All returned arrays are views on one buffer.
 */
export async function decodeBlf(
  input: ArrayBuffer | Uint8Array,
): Promise<DecodedFrames> {
  let bytes = input instanceof Uint8Array ? input : new Uint8Array(input);
  if (isGzip(bytes)) {
    bytes = await gunzip(bytes);
  }
  if (bytes.length < PREFIX_LEN || !hasBlfMagic(bytes)) {
    throw new Error("not a BLF1 frame file");
  }

  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const headerLen = view.getUint32(4, true);
  const headerEnd = PREFIX_LEN + headerLen;
  if (headerEnd > bytes.length) {
    throw new Error("BLF header is truncated");
  }

  let header: FrameHeader;
  try {
    const headerJson = new TextDecoder("utf-8", { fatal: true }).decode(
      bytes.subarray(PREFIX_LEN, headerEnd),
    );
    header = JSON.parse(headerJson) as FrameHeader;
  } catch {
    throw new Error("BLF header is not valid UTF-8 JSON");
  }
  if (typeof header !== "object" || header === null) {
    throw new Error("BLF header must be a JSON object");
  }

  const rows = positiveInt(header.rows, "rows");
  const cols = positiveInt(header.cols, "cols");
  const nFrames = nonNegativeInt(header.n_frames, "n_frames");
  const cells = rows * cols;
  const framesLen = nFrames * cells;
  const expectedLen = headerEnd + framesLen + 2 * cells;
  if (bytes.length !== expectedLen) {
    throw new Error(
      `BLF length mismatch: expected ${expectedLen} bytes, got ${bytes.length}`,
    );
  }

  const frames: Uint8Array[] = [];
  for (let i = 0; i < nFrames; i++) {
    const start = headerEnd + i * cells;
    frames.push(bytes.subarray(start, start + cells));
  }
  const maxStart = headerEnd + framesLen;
  const max = bytes.subarray(maxStart, maxStart + cells);
  const footprint = bytes.subarray(maxStart + cells, maxStart + 2 * cells);

  return { header, frames, max, footprint };
}
