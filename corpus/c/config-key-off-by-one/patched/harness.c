#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "config.h"

/* Entry point: the input is the text of a configuration file. */
int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
    struct config cfg;
    volatile size_t sink;

    config_defaults(&cfg);
    config_load(&cfg, (const char *)data, size);
    sink = strlen(cfg.name) + (size_t)cfg.port + (size_t)cfg.verbose;
    (void)sink;
    return 0;
}
