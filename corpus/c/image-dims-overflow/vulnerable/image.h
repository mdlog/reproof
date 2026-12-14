#ifndef IMAGE_H
#define IMAGE_H

#include <stddef.h>
#include <stdint.h>

/*
 * PIX1: a scanline-fill image format.
 *   "PIX1" | width:u32le | height:u32le | channels:u8 | one fill byte per scanline...
 * Scanlines without a fill byte repeat the previous one.
 */

#define IMAGE_HEADER_LEN 13
#define IMAGE_MAX_BYTES (16u * 1024u * 1024u)

struct image {
    uint32_t width;
    uint32_t height;
    uint8_t channels;
    uint8_t *pixels;
};

struct image *image_decode(const uint8_t *buf, size_t len);

/* Returns the sample at (x, y, c), or -1 when the coordinates are outside the image. */
int image_pixel_at(const struct image *img, uint32_t x, uint32_t y, uint8_t c);

void image_free(struct image *img);

#endif
