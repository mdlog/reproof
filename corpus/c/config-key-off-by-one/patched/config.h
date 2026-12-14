#ifndef CONFIG_H
#define CONFIG_H

#include <stddef.h>

/* Line-based "key=value" configuration. Unknown keys are ignored. */

#define CONFIG_KEY_MAX 16
#define CONFIG_VALUE_MAX 64
#define CONFIG_LINE_MAX 128

struct config {
    char name[CONFIG_VALUE_MAX];
    long port;
    int verbose;
    unsigned applied;
};

void config_defaults(struct config *cfg);

/* Applies one line (without its newline). Returns 1 if a key was applied, 0 if ignored, -1 on error. */
int config_apply_line(struct config *cfg, const char *line, size_t n);

/* Applies every line of text. Returns the number of keys applied. */
int config_load(struct config *cfg, const char *text, size_t len);

#endif
