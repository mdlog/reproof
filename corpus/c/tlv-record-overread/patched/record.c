#include <stdlib.h>
#include <string.h>

#include "record.h"

static uint16_t read_be16(const uint8_t *p)
{
    return (uint16_t)((p[0] << 8) | p[1]);
}

/* Parses the record at buf[off] into r. Returns the offset of the next record, or 0 on error. */
static size_t parse_record(const uint8_t *buf, size_t len, size_t off, struct record *r)
{
    if (len - off < RECORD_HEADER_LEN)
        return 0;
    r->type = buf[off];
    r->len = read_be16(buf + off + 1);
    if (r->len > len - off - RECORD_HEADER_LEN)
        return 0;
    r->data = malloc(r->len ? r->len : 1);
    if (r->data == NULL)
        return 0;
    memcpy(r->data, buf + off + RECORD_HEADER_LEN, r->len);
    return off + RECORD_HEADER_LEN + r->len;
}

int record_parse_all(const uint8_t *buf, size_t len, struct record_set *out)
{
    size_t off = 0;

    out->count = 0;
    while (off < len) {
        if (out->count == RECORD_MAX)
            return -1;
        struct record *r = &out->items[out->count];
        size_t next = parse_record(buf, len, off, r);
        if (next == 0)
            return -1;
        out->count++;
        off = next;
    }
    return (int)out->count;
}

uint32_t record_checksum(const struct record *r)
{
    uint32_t sum = 5381u + r->type;

    for (size_t i = 0; i < r->len; i++)
        sum = (sum << 5) + sum + r->data[i];
    return sum;
}

const struct record *record_find(const struct record_set *s, uint8_t type)
{
    for (size_t i = 0; i < s->count; i++)
        if (s->items[i].type == type)
            return &s->items[i];
    return NULL;
}

void record_set_free(struct record_set *s)
{
    for (size_t i = 0; i < s->count; i++) {
        free(s->items[i].data);
        s->items[i].data = NULL;
    }
    s->count = 0;
}
