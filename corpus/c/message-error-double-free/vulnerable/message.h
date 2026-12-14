#ifndef MESSAGE_H
#define MESSAGE_H

#include <stddef.h>
#include <stdint.h>

/*
 * Wire format:
 *   0xA5 | flags:u8 | body_len:u16be | body[body_len] | checksum:u8 (sum of body bytes mod 256)
 * With MSG_HAS_TOPIC set, the body starts with "topic:".
 */

#define MSG_MAGIC 0xA5
#define MSG_HAS_TOPIC 0x01
#define MSG_TOPIC_MAX 32

struct message {
    uint8_t flags;
    uint16_t body_len;
    uint8_t *body;
    char *topic;
};

struct message *msg_decode(const uint8_t *buf, size_t len);
void msg_free(struct message *m);

#endif
