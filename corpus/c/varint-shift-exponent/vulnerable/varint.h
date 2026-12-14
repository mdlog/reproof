#ifndef VARINT_H
#define VARINT_H

#include <stddef.h>
#include <stdint.h>

/* Unsigned LEB128 varints, as in protobuf: 7 bits per byte, low group first, high bit = more bytes follow. */

/* Reads one varint at buf[*pos] and advances *pos. Returns 0 on success, -1 on truncated or invalid input. */
int varint_read(const uint8_t *buf, size_t len, size_t *pos, uint64_t *out);

/* Maps a zigzag-encoded value back to a signed one (0 -> 0, 1 -> -1, 2 -> 1, ...). */
int64_t zigzag_decode(uint64_t v);

/*
 * Reads a packed field: a varint count followed by that many zigzag varints.
 * Stores up to max values in out and returns how many were read, or -1 on error.
 */
int varint_read_packed(const uint8_t *buf, size_t len, int64_t *out, size_t max);

#endif
