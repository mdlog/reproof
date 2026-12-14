#ifndef RECORD_H
#define RECORD_H

#include <stddef.h>
#include <stdint.h>

/* A stream of length-prefixed records: [type:1][length:2, big endian][payload:length]. */

#define RECORD_MAX 32
#define RECORD_HEADER_LEN 3

struct record {
    uint8_t type;
    uint16_t len;
    uint8_t *data;
};

struct record_set {
    struct record items[RECORD_MAX];
    size_t count;
};

/* Parses every record in buf. Returns the number of records, or -1 on malformed input. */
int record_parse_all(const uint8_t *buf, size_t len, struct record_set *out);

/* djb2-style checksum over a record's type and payload. */
uint32_t record_checksum(const struct record *r);

/* Returns the first record of the given type, or NULL. */
const struct record *record_find(const struct record_set *s, uint8_t type);

void record_set_free(struct record_set *s);

#endif
