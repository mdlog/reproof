#include <stdlib.h>
#include <string.h>

#include "image.h"

static uint32_t read_le32(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

struct image *image_decode(const uint8_t *buf, size_t len)
{
    if (len < IMAGE_HEADER_LEN || memcmp(buf, "PIX1", 4) != 0)
        return NULL;

    uint32_t width = read_le32(buf + 4);
    uint32_t height = read_le32(buf + 8);
    uint8_t channels = buf[12];
    if (width == 0 || height == 0 || channels == 0 || channels > 4)
        return NULL;

    if (width > IMAGE_MAX_BYTES / channels)
        return NULL;
    uint32_t stride = width * channels;
    if (height > IMAGE_MAX_BYTES / stride)
        return NULL;
    uint32_t total = stride * height;

    struct image *img = calloc(1, sizeof *img);
    if (img == NULL)
        return NULL;
    img->pixels = malloc(total);
    if (img->pixels == NULL) {
        free(img);
        return NULL;
    }
    img->width = width;
    img->height = height;
    img->channels = channels;

    const uint8_t *fill = buf + IMAGE_HEADER_LEN;
    size_t nfill = len - IMAGE_HEADER_LEN;
    uint8_t value = 0;
    for (uint32_t y = 0; y < height; y++) {
        if (y < nfill)
            value = fill[y];
        memset(img->pixels + (size_t)y * stride, value, stride);
    }
    return img;
}

int image_pixel_at(const struct image *img, uint32_t x, uint32_t y, uint8_t c)
{
    if (x >= img->width || y >= img->height || c >= img->channels)
        return -1;
    size_t at = ((size_t)y * img->width + x) * img->channels + c;
    return img->pixels[at];
}

void image_free(struct image *img)
{
    if (img == NULL)
        return;
    free(img->pixels);
    free(img);
}
