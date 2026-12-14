#include <stddef.h>
#include <stdint.h>

#include "varint.h"

#define MAX_VALUES 64

/* Entry point: the input is one packed field of zigzag varints. */
int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
    int64_t values[MAX_VALUES];
    volatile uint64_t digest = 0;
    int n = varint_read_packed(data, size, values, MAX_VALUES);

    for (int i = 0; i < n; i++)
        digest = digest * 31u + (uint64_t)values[i];
    (void)digest;
    return 0;
}
