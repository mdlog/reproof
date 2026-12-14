#ifndef SESSION_H
#define SESSION_H

#include <stddef.h>
#include <stdint.h>

#define SESSION_MAX 64

struct session {
    uint32_t id;
    uint32_t hits;
    struct session *next;
};

/* A singly linked session table. `last` caches the most recent lookup. */
struct session_list {
    struct session *head;
    struct session *last;
    size_t count;
};

void sessions_init(struct session_list *l);
int session_add(struct session_list *l, uint32_t id);
struct session *session_find(struct session_list *l, uint32_t id);
int session_remove(struct session_list *l, uint32_t id);
void sessions_clear(struct session_list *l);

#endif
