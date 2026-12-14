#include <stddef.h>
#include <stdint.h>

#include "record.h"

/* Entry point: the input is a record stream. */
int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
    struct record_set set;
    volatile uint32_t acc = 0;

    if (record_parse_all(data, size, &set) > 0) {
        for (size_t i = 0; i < set.count; i++)
            acc ^= record_checksum(&set.items[i]);
        const struct record *name = record_find(&set, 0x01);
        if (name != NULL && name->len > 0)
            acc ^= name->data[name->len - 1];
    }
    record_set_free(&set);
    return 0;
}
