#include <stddef.h>
#include <stdint.h>

#include "session.h"

/*
 * Entry point: the input is a list of 5-byte commands, an opcode followed by a
 * little-endian 32-bit session id.
 *   'A' add a session      'D' delete a session      'H' record a hit on a session
 */
int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
    struct session_list list;

    sessions_init(&list);
    for (size_t off = 0; off + 5 <= size; off += 5) {
        uint32_t id = (uint32_t)data[off + 1] | (uint32_t)data[off + 2] << 8 |
                      (uint32_t)data[off + 3] << 16 | (uint32_t)data[off + 4] << 24;
        switch (data[off]) {
        case 'A':
            session_add(&list, id);
            break;
        case 'D':
            session_remove(&list, id);
            break;
        case 'H': {
            struct session *s = session_find(&list, id);
            if (s != NULL)
                s->hits++;
            break;
        }
        default:
            break;
        }
    }
    sessions_clear(&list);
    return 0;
}
