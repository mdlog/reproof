#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "message.h"

/* Entry point: the input is one framed message. */
int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
    struct message *m = msg_decode(data, size);
    volatile size_t sink = 0;

    if (m == NULL)
        return 0;
    sink = m->body_len;
    if (m->topic != NULL)
        sink += strlen(m->topic);
    (void)sink;
    msg_free(m);
    return 0;
}
