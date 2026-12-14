#include <stdlib.h>

#include "session.h"

void sessions_init(struct session_list *l)
{
    l->head = NULL;
    l->last = NULL;
    l->count = 0;
}

struct session *session_find(struct session_list *l, uint32_t id)
{
    if (l->last != NULL && l->last->id == id)
        return l->last;
    for (struct session *s = l->head; s != NULL; s = s->next) {
        if (s->id == id) {
            l->last = s;
            return s;
        }
    }
    return NULL;
}

int session_add(struct session_list *l, uint32_t id)
{
    if (l->count >= SESSION_MAX || session_find(l, id) != NULL)
        return -1;
    struct session *s = malloc(sizeof *s);
    if (s == NULL)
        return -1;
    s->id = id;
    s->hits = 0;
    s->next = l->head;
    l->head = s;
    l->count++;
    return 0;
}

int session_remove(struct session_list *l, uint32_t id)
{
    struct session **pp = &l->head;

    while (*pp != NULL && (*pp)->id != id)
        pp = &(*pp)->next;
    if (*pp == NULL)
        return -1;
    struct session *victim = *pp;
    *pp = victim->next;
    if (l->last == victim)
        l->last = NULL;
    free(victim);
    l->count--;
    return 0;
}

void sessions_clear(struct session_list *l)
{
    struct session *s = l->head;

    while (s != NULL) {
        struct session *next = s->next;
        free(s);
        s = next;
    }
    sessions_init(l);
}
