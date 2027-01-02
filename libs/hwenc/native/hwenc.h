// The C interface between Blood and the encoder of a graphics card. Layouts match native.blood.
// A function that fails returns 0 or a negative number and leaves a sentence for bbh_error, per thread.
#pragma once
#include <stddef.h>
#include <stdint.h>

#define BBH_H264 0
#define BBH_H265 1

typedef struct {
    int32_t codec;
    int32_t width, height;  // even
    int32_t rate, per;      // frames per second as a fraction
    int32_t qp;             // used when bitrate is 0
    int32_t bitrate;        // bits per second, or 0
    int32_t gop;            // frames from key frame to key frame
    int32_t level;          // ten times the level of H.264; 30 times that of H.265
    // What the samples stand for (ISO/IEC 23091-2), and the shape of a pixel (0 for square).
    int32_t primaries, transfer, matrix, full_range;
    int32_t pixel_wide, pixel_high;
} BbhSettings;

typedef struct {
    int32_t min_width, min_height, max_width, max_height;
} BbhLimits;

size_t bbh_error(char *text, size_t size);
// 1 and the limits when this computer can encode the codec. `device` is a render node, or empty for the first that can.
int32_t bbh_probe(int32_t codec, const char *device, size_t device_length, BbhLimits *limits);
uint64_t bbh_open(const BbhSettings *settings, const char *device, size_t device_length);
// Hands one picture, planar 4:2:0, to the card.
int32_t bbh_send(uint64_t encoder, const uint8_t *picture, size_t size);
// Waits up to 10 ms. 1: the picture is done; 0: not yet.
int32_t bbh_wait(uint64_t encoder);
// The size of the finished picture in bytes.
int64_t bbh_size(uint64_t encoder);
// Copies it, with start codes, and makes room for the next picture.
int64_t bbh_take(uint64_t encoder, uint8_t *out, size_t size);
void bbh_close(uint64_t encoder);
