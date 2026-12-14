#include <stdlib.h>
#include <string.h>

#include "config.h"

void config_defaults(struct config *cfg)
{
    strcpy(cfg->name, "default");
    cfg->port = 8080;
    cfg->verbose = 0;
    cfg->applied = 0;
}

/* Copies n bytes of s into out, which holds cap bytes, and terminates it. Returns n, or -1 if it does not fit. */
static int copy_token(char *out, size_t cap, const char *s, size_t n)
{
    if (n >= cap)
        return -1;
    memcpy(out, s, n);
    out[n] = '\0';
    return (int)n;
}

int config_apply_line(struct config *cfg, const char *line, size_t n)
{
    char key[CONFIG_KEY_MAX];
    char value[CONFIG_VALUE_MAX];
    const char *eq = memchr(line, '=', n);

    if (n == 0 || line[0] == '#' || eq == NULL)
        return 0;
    if (copy_token(key, sizeof key, line, (size_t)(eq - line)) < 0)
        return -1;
    if (copy_token(value, sizeof value, eq + 1, n - (size_t)(eq - line) - 1) < 0)
        return -1;

    if (strcmp(key, "name") == 0) {
        strcpy(cfg->name, value);
    } else if (strcmp(key, "port") == 0) {
        char *end;
        long port = strtol(value, &end, 10);
        if (*end != '\0' || port < 1 || port > 65535)
            return -1;
        cfg->port = port;
    } else if (strcmp(key, "verbose") == 0) {
        cfg->verbose = value[0] == '1';
    } else {
        return 0;
    }
    cfg->applied++;
    return 1;
}

int config_load(struct config *cfg, const char *text, size_t len)
{
    char line[CONFIG_LINE_MAX];
    size_t start = 0;
    int applied = 0;

    while (start < len) {
        const char *nl = memchr(text + start, '\n', len - start);
        size_t n = nl ? (size_t)(nl - (text + start)) : len - start;
        if (n < sizeof line) {
            memcpy(line, text + start, n);
            line[n] = '\0';
            if (config_apply_line(cfg, line, n) > 0)
                applied++;
        }
        start += n + 1;
    }
    return applied;
}
