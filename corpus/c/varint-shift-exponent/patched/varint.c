#include "varint.h"

int varint_read(const uint8_t *buf, size_t len, size_t *pos, uint64_t *out)
{
    uint64_t value = 0;
    unsigned shift = 0;

    while (*pos < len) {
        if (shift >= 64)
            return -1;
        uint8_t byte = buf[(*pos)++];
        value |= (uint64_t)(byte & 0x7f) << shift;
        if ((byte & 0x80) == 0) {
            *out = value;
            return 0;
        }
        shift += 7;
    }
    return -1;
}

int64_t zigzag_decode(uint64_t v)
{
    return (int64_t)(v >> 1) ^ -(int64_t)(v & 1);
}

int varint_read_packed(const uint8_t *buf, size_t len, int64_t *out, size_t max)
{
    size_t pos = 0;
    uint64_t count;

    if (varint_read(buf, len, &pos, &count) != 0 || count > max)
        return -1;
    for (uint64_t i = 0; i < count; i++) {
        uint64_t raw;
        if (varint_read(buf, len, &pos, &raw) != 0)
            return -1;
        out[i] = zigzag_decode(raw);
    }
    return (int)count;
}
