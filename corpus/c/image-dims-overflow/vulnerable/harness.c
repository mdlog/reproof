#include <stddef.h>
#include <stdint.h>

#include "image.h"

/* Entry point: the input is a PIX1 image. */
int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
    struct image *img = image_decode(data, size);
    volatile int sample = 0;

    if (img == NULL)
        return 0;
    sample = image_pixel_at(img, 0, 0, 0);
    sample = image_pixel_at(img, img->width - 1, img->height - 1, (uint8_t)(img->channels - 1));
    (void)sample;
    image_free(img);
    return 0;
}
