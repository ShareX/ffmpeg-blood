// The parameter sets and slice headers of the streams (ITU-T H.264 and H.265, 7.3). They have to say what the card does:
// one reference, no 8x8 transform in H.264; in H.265 blocks of 8 to 64 and no deeper transforms.
#pragma once
#include "hwenc.h"

typedef struct {
    uint8_t bytes[256];
    size_t length;
    uint32_t word;
    int used, zeros, full;
} Bits;

static void byte_out(Bits *b, uint8_t x) {
    if (b->length >= sizeof b->bytes) {
        b->full = 1;
        return;
    }
    b->bytes[b->length++] = x;
}

static void put(Bits *b, int count, uint32_t value) {
    for (int i = count - 1; i >= 0; i--) {
        b->word = b->word << 1 | (value >> i & 1);
        if (++b->used < 8) continue;
        uint8_t x = (uint8_t)b->word;
        // Bytes that keep start codes out of the unit.
        if (b->zeros >= 2 && x <= 3) {
            byte_out(b, 3);
            b->zeros = 0;
        }
        byte_out(b, x);
        b->zeros = x ? 0 : b->zeros + 1;
        b->word = 0;
        b->used = 0;
    }
}

static void ue(Bits *b, uint32_t value) {
    uint32_t x = value + 1;
    int n = 0;
    while (x >> n) n++;
    put(b, n - 1, 0);
    put(b, n, x);
}

static void se(Bits *b, int32_t value) { ue(b, value > 0 ? 2 * (uint32_t)value - 1 : 2 * (uint32_t)-value); }

// A start code and the unit's header of one or two bytes.
static void begin(Bits *b, int size, uint32_t header) {
    *b = (Bits){0};
    byte_out(b, 0), byte_out(b, 0), byte_out(b, 0), byte_out(b, 1);
    put(b, 8 * size, header);
    b->zeros = 0;
}

// The bits that are there; the last byte is filled up with zeros.
static uint32_t bits_length(const Bits *b) { return (uint32_t)b->length * 8; }

// A one and zeros up to the byte.
static void end(Bits *b) {
    put(b, 1, 1);
    if (b->used) put(b, 8 - b->used, 0);
}

// The part of the video usability information that the two have in common.
static void looks(Bits *b, const BbhSettings *s) {
    put(b, 1, s->pixel_wide > 0 && s->pixel_high > 0);
    if (s->pixel_wide > 0 && s->pixel_high > 0) {
        put(b, 8, 255);
        put(b, 16, s->pixel_wide);
        put(b, 16, s->pixel_high);
    }
    put(b, 1, 0);  // overscan
    put(b, 1, 1);  // video signal type
    put(b, 3, 5);
    put(b, 1, s->full_range != 0);
    put(b, 1, 1);
    put(b, 8, s->primaries);
    put(b, 8, s->transfer);
    put(b, 8, s->matrix);
    put(b, 1, 0);  // where chroma sits
}

static void h264_sequence(Bits *b, const BbhSettings *s, int mbs_wide, int mbs_high) {
    begin(b, 1, 0x67);
    put(b, 8, 100);  // High
    put(b, 8, 0);
    put(b, 8, s->level);
    ue(b, 0);
    ue(b, 1);  // 4:2:0
    ue(b, 0), ue(b, 0);
    put(b, 2, 0);
    ue(b, 4);  // frame_num of 8 bits
    ue(b, 0);
    ue(b, 4);  // order count of 8 bits
    ue(b, 1);  // one reference
    put(b, 1, 0);
    ue(b, mbs_wide - 1);
    ue(b, mbs_high - 1);
    put(b, 1, 1);  // frames only
    put(b, 1, 1);
    int right = (mbs_wide * 16 - s->width) / 2, bottom = (mbs_high * 16 - s->height) / 2;
    put(b, 1, right || bottom);
    if (right || bottom) ue(b, 0), ue(b, right), ue(b, 0), ue(b, bottom);
    put(b, 1, 1);
    looks(b, s);
    put(b, 1, 1);  // timing
    put(b, 32, s->per);
    put(b, 32, 2 * (uint32_t)s->rate);
    put(b, 1, 1);
    put(b, 3, 0);  // no buffer models, no picture structure
    put(b, 1, 1);  // what a decoder has to keep: nothing waits to be shown
    put(b, 1, 1);
    ue(b, 0), ue(b, 0), ue(b, 15), ue(b, 15);
    ue(b, 0);
    ue(b, 1);
    end(b);
}

static void h264_parameters(Bits *b, const BbhSettings *s) {
    begin(b, 1, 0x68);
    ue(b, 0), ue(b, 0);
    put(b, 1, 1);  // CABAC
    put(b, 1, 0);
    ue(b, 0), ue(b, 0), ue(b, 0);
    put(b, 3, 0);
    se(b, s->qp - 26);
    se(b, 0), se(b, 0);
    put(b, 1, 1);  // slices say how to deblock
    put(b, 2, 0);
    end(b);
}

static void h264_slice(Bits *b, int key, uint32_t frame, uint32_t order, uint32_t idr) {
    begin(b, 1, key ? 0x65 : 0x41);
    ue(b, 0);
    ue(b, key ? 2 : 0);
    ue(b, 0);
    put(b, 8, frame);
    if (key) ue(b, idr);
    put(b, 8, order);
    if (!key) put(b, 2, 0);  // one reference, in its usual order
    put(b, key ? 2 : 1, 0);  // how references are marked
    if (!key) ue(b, 0);      // CABAC tables
    se(b, 0);
    ue(b, 0), se(b, 0), se(b, 0);
    // With CABAC, ones fill the byte in front of the blocks (7.3.4); some drivers put the blocks right behind these bits.
    while (b->used) put(b, 1, 1);
}

static void profile_tier_level(Bits *b, const BbhSettings *s) {
    put(b, 8, 1);            // Main
    put(b, 32, 0x60000000);  // also fits Main 10
    put(b, 4, 0xB);          // progressive frames
    put(b, 22, 0), put(b, 22, 0);
    put(b, 8, s->level);
}

static void h265_video(Bits *b, const BbhSettings *s) {
    begin(b, 2, 0x4001);
    put(b, 4, 0);
    put(b, 2, 3);
    put(b, 6, 0), put(b, 3, 0);
    put(b, 1, 1);
    put(b, 16, 0xFFFF);
    profile_tier_level(b, s);
    put(b, 1, 0);
    ue(b, 1), ue(b, 0), ue(b, 0);
    put(b, 6, 0);
    ue(b, 0);
    put(b, 2, 0);
    end(b);
}

static void h265_sequence(Bits *b, const BbhSettings *s, int wide, int high, int sao) {
    begin(b, 2, 0x4201);
    put(b, 4, 0), put(b, 3, 0), put(b, 1, 1);
    profile_tier_level(b, s);
    ue(b, 0);
    ue(b, 1);
    ue(b, wide), ue(b, high);
    int right = (wide - s->width) / 2, bottom = (high - s->height) / 2;
    put(b, 1, right || bottom);
    if (right || bottom) ue(b, 0), ue(b, right), ue(b, 0), ue(b, bottom);
    ue(b, 0), ue(b, 0);  // 8 bits
    ue(b, 4);            // order count of 8 bits
    put(b, 1, 0);
    ue(b, 1), ue(b, 0), ue(b, 0);
    ue(b, 0), ue(b, 3);  // coding blocks from 8 to 64
    ue(b, 0), ue(b, 3);  // transforms from 4 to 32
    ue(b, 0), ue(b, 0);
    put(b, 1, 0);  // scaling lists
    put(b, 1, 1);  // asymmetric splits
    put(b, 1, sao);  // sample offsets
    put(b, 1, 0);    // raw samples
    ue(b, 0);      // slices say their references themselves
    put(b, 3, 0);  // long-term references, motion from the picture before, strong smoothing
    put(b, 1, 1);
    looks(b, s);
    put(b, 3, 0);
    put(b, 1, 0);  // display window
    put(b, 1, 1);  // timing
    put(b, 32, s->per);
    put(b, 32, s->rate);
    put(b, 2, 0);
    put(b, 1, 0);
    put(b, 1, 0);
    end(b);
}

static void h265_parameters(Bits *b, const BbhSettings *s) {
    begin(b, 2, 0x4401);
    ue(b, 0), ue(b, 0);
    put(b, 7, 0);
    ue(b, 0), ue(b, 0);
    se(b, s->qp - 26);
    put(b, 2, 0);
    // A bit rate is kept by changing the quantiser from block to block.
    put(b, 1, s->bitrate != 0);
    if (s->bitrate) ue(b, 0);
    se(b, 0), se(b, 0);
    put(b, 6, 0);
    put(b, 1, 1);  // loop filters cross slices
    put(b, 3, 0);
    ue(b, 0);
    put(b, 2, 0);
    end(b);
}

static void h265_slice(Bits *b, int key, uint32_t order, int sao) {
    begin(b, 2, key ? 0x2601 : 0x0201);
    put(b, 1, 1);
    if (key) put(b, 1, 0);
    ue(b, 0);
    ue(b, key ? 2 : 1);
    if (!key) {
        put(b, 8, order & 255);
        put(b, 1, 0);
        ue(b, 1), ue(b, 0);  // one picture before this one
        ue(b, 0);
        put(b, 1, 1);
    }
    if (sao) put(b, 2, 3);  // offsets for luma and chroma
    if (!key) {
        put(b, 1, 0);
        ue(b, 0);  // five motion candidates
    }
    se(b, 0);
    put(b, 1, 1);
    end(b);
}
