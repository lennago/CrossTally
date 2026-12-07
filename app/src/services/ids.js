/**
 * Random ids the device gives itself: the key of a weighing, the id of a
 * question, the mark of a storage.
 *
 * Outside the sync so the modules under 'sync/' and the storage take it
 * from one place, without importing one another for it.
 */

/**
 * 'randomUUID' only exists in a secure context. Without it the id is built
 * by hand, in the same shape: the server accepts nothing but a UUID as the
 * key of a weighing and would reject every one.
 */
export function uuid() {
    if (globalThis.crypto?.randomUUID) return crypto.randomUUID();
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    const hex = [...bytes].map((byte) => byte.toString(16).padStart(2, "0")).join("");
    return [
        hex.slice(0, 8),
        hex.slice(8, 12),
        hex.slice(12, 16),
        hex.slice(16, 20),
        hex.slice(20),
    ].join("-");
}
