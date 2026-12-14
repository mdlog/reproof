#include <stdlib.h>
#include <string.h>

#include "message.h"

static uint8_t checksum(const uint8_t *p, size_t n)
{
    uint8_t sum = 0;

    for (size_t i = 0; i < n; i++)
        sum = (uint8_t)(sum + p[i]);
    return sum;
}

/* Returns a copy of the text before the first ':' in body, or NULL if there is none or it is too long. */
static char *extract_topic(const uint8_t *body, size_t n)
{
    const uint8_t *colon = memchr(body, ':', n);

    if (colon == NULL || colon == body || (size_t)(colon - body) > MSG_TOPIC_MAX)
        return NULL;
    size_t tn = (size_t)(colon - body);
    char *topic = malloc(tn + 1);
    if (topic == NULL)
        return NULL;
    memcpy(topic, body, tn);
    topic[tn] = '\0';
    return topic;
}

void msg_free(struct message *m)
{
    if (m == NULL)
        return;
    free(m->body);
    free(m->topic);
    free(m);
}

struct message *msg_decode(const uint8_t *buf, size_t len)
{
    if (len < 5 || buf[0] != MSG_MAGIC)
        return NULL;

    struct message *m = calloc(1, sizeof *m);
    if (m == NULL)
        return NULL;
    m->flags = buf[1];
    m->body_len = (uint16_t)((buf[2] << 8) | buf[3]);
    if ((size_t)m->body_len + 5 > len)
        goto fail;

    m->body = malloc((size_t)m->body_len + 1);
    if (m->body == NULL)
        goto fail;
    memcpy(m->body, buf + 4, m->body_len);
    m->body[m->body_len] = '\0';

    if (checksum(m->body, m->body_len) != buf[4 + m->body_len]) {
        free(m->body);
        goto fail;
    }
    if (m->flags & MSG_HAS_TOPIC) {
        m->topic = extract_topic(m->body, m->body_len);
        if (m->topic == NULL)
            goto fail;
    }
    return m;

fail:
    msg_free(m);
    return NULL;
}
