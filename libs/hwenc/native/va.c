// VA-API. libva is loaded when it is first needed, so a computer without it starts the program and is told "none".
// One picture is on its way at a time: key pictures and pictures predicted from the one before.
#define _GNU_SOURCE
#include "hwenc.h"
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

static __thread char message[256];

static int32_t say(const char *format, ...) {
    va_list a;
    va_start(a, format);
    vsnprintf(message, sizeof message, format, a);
    va_end(a);
    return 0;
}

size_t bbh_error(char *text, size_t size) {
    size_t n = strlen(message);
    if (n > size) n = size;
    memcpy(text, message, n);
    return n;
}

#if !__has_include(<va/va.h>)

static int32_t no_headers(void) { return say("this program was built without the VA-API headers (libva)"); }
int32_t bbh_probe(int32_t c, const char *d, size_t n, BbhLimits *l) { (void)c, (void)d, (void)n, (void)l; return no_headers(); }
uint64_t bbh_open(const BbhSettings *s, const char *d, size_t n) { (void)s, (void)d, (void)n; return no_headers(); }
int32_t bbh_send(uint64_t e, const uint8_t *p, size_t n) { (void)e, (void)p, (void)n; return no_headers(); }
int32_t bbh_wait(uint64_t e) { (void)e; no_headers(); return -1; }
int64_t bbh_size(uint64_t e) { (void)e; no_headers(); return -1; }
int64_t bbh_take(uint64_t e, uint8_t *o, size_t n) { (void)e, (void)o, (void)n; no_headers(); return -1; }
void bbh_close(uint64_t e) { (void)e; }

#else

#include <va/va.h>
#include <va/va_drm.h>
#include <va/va_enc_h264.h>
#include <va/va_enc_hevc.h>
#include "headers.h"
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdlib.h>
#include <unistd.h>

#define CALLS(X) \
    X(vaInitialize) X(vaTerminate) X(vaErrorStr) X(vaSetErrorCallback) X(vaSetInfoCallback) X(vaMaxNumEntrypoints) \
    X(vaQueryConfigEntrypoints) X(vaGetConfigAttributes) X(vaCreateConfig) X(vaDestroyConfig) X(vaQuerySurfaceAttributes) \
    X(vaCreateSurfaces) X(vaDestroySurfaces) X(vaCreateContext) X(vaDestroyContext) X(vaCreateBuffer) X(vaDestroyBuffer) \
    X(vaMapBuffer) X(vaUnmapBuffer) X(vaCreateImage) X(vaDestroyImage) X(vaPutImage) X(vaBeginPicture) X(vaRenderPicture) \
    X(vaEndPicture) X(vaSyncSurface)

static struct {
#define FIELD(name) __typeof__(&name) name;
    CALLS(FIELD)
#undef FIELD
    __typeof__(&vaGetDisplayDRM) vaGetDisplayDRM;
    // Newer; without it a wait cannot be cut short.
    VAStatus (*sync_buffer)(VADisplay, VABufferID, uint64_t);
} va;

static pthread_once_t once = PTHREAD_ONCE_INIT;
static const char *missing;

static void load(void) {
    void *core = dlopen("libva.so.2", RTLD_NOW | RTLD_LOCAL);
    void *drm = dlopen("libva-drm.so.2", RTLD_NOW | RTLD_LOCAL);
    if (!core || !drm) {
        missing = "libva is not installed";
        return;
    }
#define LOAD(name) if (!(va.name = (__typeof__(va.name))dlsym(core, #name))) missing = "libva is too old";
    CALLS(LOAD)
#undef LOAD
    va.vaGetDisplayDRM = (__typeof__(va.vaGetDisplayDRM))dlsym(drm, "vaGetDisplayDRM");
    if (!va.vaGetDisplayDRM) missing = "libva is too old";
    va.sync_buffer = (VAStatus (*)(VADisplay, VABufferID, uint64_t))dlsym(core, "vaSyncBuffer");
}

typedef struct {
    int fd;
    VADisplay display;
} Device;

static void quiet(void *context, const char *text) { (void)context, (void)text; }

static void device_close(Device *d) {
    if (d->display) va.vaTerminate(d->display);
    if (d->fd >= 0) close(d->fd);
    d->display = NULL;
    d->fd = -1;
}

static int32_t device_open(Device *d, const char *path) {
    d->display = NULL;
    d->fd = open(path, O_RDWR | O_CLOEXEC);
    if (d->fd < 0) {
        if (errno == EACCES || errno == EPERM) return say("no permission to use %s (is the user in the group render or video?)", path);
        return say("cannot open %s: %s", path, strerror(errno));
    }
    d->display = va.vaGetDisplayDRM(d->fd);
    if (!d->display) {
        device_close(d);
        return say("%s is no graphics card that VA-API knows", path);
    }
    va.vaSetErrorCallback(d->display, quiet, NULL);
    va.vaSetInfoCallback(d->display, quiet, NULL);
    int major, minor;
    VAStatus s = va.vaInitialize(d->display, &major, &minor);
    if (s != VA_STATUS_SUCCESS) {
        say("the VA-API driver for %s did not start: %s", path, va.vaErrorStr(s));
        device_close(d);
        return 0;
    }
    return 1;
}

static VAProfile profile_of(int32_t codec) { return codec == BBH_H264 ? VAProfileH264High : VAProfileHEVCMain; }

static int32_t can_encode(Device *d, int32_t codec) {
    int most = va.vaMaxNumEntrypoints(d->display);
    if (most <= 0 || most > 64) return say("the graphics card driver answers nonsense");
    VAEntrypoint list[64];
    int n = 0;
    if (va.vaQueryConfigEntrypoints(d->display, profile_of(codec), list, &n) == VA_STATUS_SUCCESS)
        for (int i = 0; i < n && i < most; i++)
            if (list[i] == VAEntrypointEncSlice) return 1;
    return say("the graphics card cannot encode %s", codec == BBH_H264 ? "H.264" : "H.265");
}

// The first render node that can, or the one that was named.
static int32_t device_for(Device *d, int32_t codec, const char *name, size_t length) {
    pthread_once(&once, load);
    if (missing) return say("%s", missing);
    char path[200];
    if (length) {
        if (length >= sizeof path) return say("the name of the device is too long");
        memcpy(path, name, length);
        path[length] = 0;
        if (!device_open(d, path)) return 0;
        if (can_encode(d, codec)) return 1;
        device_close(d);
        return 0;
    }
    char why[sizeof message] = "there is no graphics card (no /dev/dri/renderD*)";
    for (int i = 128; i < 136; i++) {
        snprintf(path, sizeof path, "/dev/dri/renderD%d", i);
        if (access(path, F_OK)) continue;
        if (device_open(d, path)) {
            if (can_encode(d, codec)) return 1;
            device_close(d);
        }
        memcpy(why, message, sizeof why);
    }
    return say("%s", why);
}

static int32_t config_of(Device *d, int32_t codec, uint32_t control, VAConfigID *config) {
    VAConfigAttrib a[3] = {{.type = VAConfigAttribRTFormat}, {.type = VAConfigAttribRateControl}, {.type = VAConfigAttribEncPackedHeaders}};
    VAStatus s = va.vaGetConfigAttributes(d->display, profile_of(codec), VAEntrypointEncSlice, a, 3);
    if (s != VA_STATUS_SUCCESS) return say("the graphics card does not say what it can: %s", va.vaErrorStr(s));
    if (!(a[0].value & VA_RT_FORMAT_YUV420)) return say("the graphics card does not encode 4:2:0");
    if (control && !(a[1].value & control))
        return say("the graphics card cannot keep a %s", control == VA_RC_CQP ? "fixed quality" : "bit rate");
    a[0].value = VA_RT_FORMAT_YUV420;
    a[1].value = control;
    // Some drivers write no headers of their own: this one writes them all.
    uint32_t wanted = VA_ENC_PACKED_HEADER_SEQUENCE | VA_ENC_PACKED_HEADER_PICTURE | VA_ENC_PACKED_HEADER_SLICE;
    if (control && (a[2].value == VA_ATTRIB_NOT_SUPPORTED || (a[2].value & wanted) != wanted))
        return say("the driver does not take the stream's headers");
    a[2].value = wanted;
    s = va.vaCreateConfig(d->display, profile_of(codec), VAEntrypointEncSlice, a, control ? 3 : 1, config);
    if (s != VA_STATUS_SUCCESS) return say("the graphics card refused the format: %s", va.vaErrorStr(s));
    return 1;
}

static int32_t limits_of(Device *d, VAConfigID config, BbhLimits *l) {
    unsigned n = 0;
    VAStatus s = va.vaQuerySurfaceAttributes(d->display, config, NULL, &n);
    if (s != VA_STATUS_SUCCESS || n == 0 || n > 1024) return say("the graphics card does not say which sizes it can");
    VASurfaceAttrib *a = calloc(n, sizeof *a);
    if (!a) return say("out of memory");
    *l = (BbhLimits){.min_width = 16, .min_height = 16, .max_width = 0, .max_height = 0};
    if (va.vaQuerySurfaceAttributes(d->display, config, a, &n) == VA_STATUS_SUCCESS)
        for (unsigned i = 0; i < n; i++) {
            int32_t v = a[i].value.value.i;
            if (a[i].type == VASurfaceAttribMinWidth) l->min_width = v;
            if (a[i].type == VASurfaceAttribMinHeight) l->min_height = v;
            if (a[i].type == VASurfaceAttribMaxWidth) l->max_width = v;
            if (a[i].type == VASurfaceAttribMaxHeight) l->max_height = v;
        }
    free(a);
    if (l->max_width <= 0 || l->max_height <= 0) return say("the graphics card does not say which sizes it can");
    return 1;
}

int32_t bbh_probe(int32_t codec, const char *name, size_t length, BbhLimits *limits) {
    Device d;
    if (!device_for(&d, codec, name, length)) return 0;
    VAConfigID config;
    int32_t ok = config_of(&d, codec, 0, &config);
    if (ok) {
        ok = limits_of(&d, config, limits);
        va.vaDestroyConfig(d.display, config);
    }
    device_close(&d);
    return ok;
}

// The picture itself, and the two that are decoded from what came out: one to predict from, one being made.
#define SURFACES 3

typedef struct {
    Device device;
    BbhSettings s;
    VAConfigID config;
    VAContextID context;
    VASurfaceID surfaces[SURFACES];
    int has_config, has_context, has_surfaces, has_image;
    VAImage image;
    VABufferID coded;
    // The buffers of the picture on its way.
    VABufferID buffers[16];
    int buffer_count;
    int coded_wide, coded_high;  // in whole blocks
    uint64_t pictures;
    uint32_t since_key, idr;
    int busy, mapped, broken;
    int sao;  // sample offsets in H.265
} Encoder;

static int32_t failed(Encoder *e, const char *what, VAStatus s) {
    e->broken = 1;
    if (s == VA_STATUS_ERROR_HW_BUSY) return say("the graphics card is busy (%s)", what);
    return say("the graphics card failed at %s: %s", what, va.vaErrorStr(s));
}

static void buffers_free(Encoder *e) {
    for (int i = 0; i < e->buffer_count; i++) va.vaDestroyBuffer(e->device.display, e->buffers[i]);
    e->buffer_count = 0;
}

void bbh_close(uint64_t handle) {
    Encoder *e = (Encoder *)(uintptr_t)handle;
    if (!e) return;
    VADisplay d = e->device.display;
    // A picture that was given up: a card that hangs is not waited for where the system can cut the wait short.
    if (e->busy && (!va.sync_buffer || va.sync_buffer(d, e->coded, 200 * 1000 * 1000) == VA_STATUS_ERROR_UNIMPLEMENTED))
        va.vaSyncSurface(d, e->surfaces[0]);
    if (e->mapped) va.vaUnmapBuffer(d, e->coded);
    buffers_free(e);
    if (e->coded != VA_INVALID_ID) va.vaDestroyBuffer(d, e->coded);
    if (e->has_image) va.vaDestroyImage(d, e->image.image_id);
    if (e->has_context) va.vaDestroyContext(d, e->context);
    if (e->has_surfaces) va.vaDestroySurfaces(d, e->surfaces, SURFACES);
    if (e->has_config) va.vaDestroyConfig(d, e->config);
    device_close(&e->device);
    free(e);
}

static int32_t set_up(Encoder *e) {
    VADisplay d = e->device.display;
    const BbhSettings *s = &e->s;
    if (!config_of(&e->device, s->codec, s->bitrate ? VA_RC_VBR : VA_RC_CQP, &e->config)) return 0;
    e->has_config = 1;
#if VA_CHECK_VERSION(1, 13, 0)
    if (s->codec == BBH_H265) {
        VAConfigAttrib f = {.type = VAConfigAttribEncHEVCFeatures};
        if (va.vaGetConfigAttributes(d, VAProfileHEVCMain, VAEntrypointEncSlice, &f, 1) == VA_STATUS_SUCCESS && f.value != VA_ATTRIB_NOT_SUPPORTED) {
            VAConfigAttribValEncHEVCFeatures can = {.value = f.value};
            e->sao = can.bits.sao != 0;
        }
    }
#endif
    BbhLimits l;
    if (!limits_of(&e->device, e->config, &l)) return 0;
    if (s->width < l.min_width || s->height < l.min_height || s->width > l.max_width || s->height > l.max_height)
        return say("the graphics card encodes from %dx%d to %dx%d, not %dx%d", l.min_width, l.min_height, l.max_width, l.max_height, s->width, s->height);
    // The blocks of the cards: 16x16 for H.264, 64 across and 16 down for H.265. What is added is cut off again when decoding.
    int across = s->codec == BBH_H264 ? 16 : 64;
    e->coded_wide = (s->width + across - 1) / across * across;
    e->coded_high = (s->height + 15) / 16 * 16;
    VASurfaceAttrib format = {.type = VASurfaceAttribPixelFormat, .flags = VA_SURFACE_ATTRIB_SETTABLE,
                              .value = {.type = VAGenericValueTypeInteger, .value.i = VA_FOURCC_NV12}};
    VAStatus r = va.vaCreateSurfaces(d, VA_RT_FORMAT_YUV420, e->coded_wide, e->coded_high, e->surfaces, SURFACES, &format, 1);
    if (r != VA_STATUS_SUCCESS) return failed(e, "the pictures' memory", r);
    e->has_surfaces = 1;
    r = va.vaCreateContext(d, e->config, e->coded_wide, e->coded_high, VA_PROGRESSIVE, e->surfaces, SURFACES, &e->context);
    if (r != VA_STATUS_SUCCESS) return failed(e, "opening the encoder", r);
    e->has_context = 1;
    VAImageFormat nv12 = {.fourcc = VA_FOURCC_NV12, .byte_order = VA_LSB_FIRST, .bits_per_pixel = 12};
    r = va.vaCreateImage(d, &nv12, e->coded_wide, e->coded_high, &e->image);
    if (r != VA_STATUS_SUCCESS) return failed(e, "the memory for a picture", r);
    e->has_image = 1;
    // Twice the size of the picture: noise at a good quality gets larger than it was.
    unsigned room = (unsigned)e->coded_wide * e->coded_high * 3 + 65536;
    r = va.vaCreateBuffer(d, e->context, VAEncCodedBufferType, room, 1, NULL, &e->coded);
    if (r != VA_STATUS_SUCCESS) {
        e->coded = VA_INVALID_ID;
        return failed(e, "the memory for the video", r);
    }
    return 1;
}

uint64_t bbh_open(const BbhSettings *settings, const char *name, size_t length) {
    // Before anything is allocated. The card's own limits follow.
    if (settings->width < 16 || settings->height < 16 || settings->width > 16384 || settings->height > 16384 || settings->width % 2 || settings->height % 2 || settings->gop < 1)
        return say("the size %dx%d is not possible: both sides must be even, from 16 to 16384", settings->width, settings->height);
    Encoder *e = calloc(1, sizeof *e);
    if (!e) return say("out of memory");
    e->s = *settings;
    e->coded = VA_INVALID_ID;
    e->device.fd = -1;
    if (!device_for(&e->device, settings->codec, name, length) || !set_up(e)) {
        bbh_close((uint64_t)(uintptr_t)e);
        return 0;
    }
    return (uint64_t)(uintptr_t)e;
}

// Planar 4:2:0 into the card's NV12, with the edges repeated up to whole blocks.
static int32_t upload(Encoder *e, const uint8_t *picture) {
    VADisplay d = e->device.display;
    uint8_t *to;
    VAStatus r = va.vaMapBuffer(d, e->image.buf, (void **)&to);
    if (r != VA_STATUS_SUCCESS) return failed(e, "copying a picture", r);
    int w = e->s.width, h = e->s.height;
    for (int y = 0; y < e->coded_high; y++) {
        uint8_t *row = to + e->image.offsets[0] + (size_t)y * e->image.pitches[0];
        memcpy(row, picture + (size_t)(y < h ? y : h - 1) * w, w);
        memset(row + w, row[w - 1], e->coded_wide - w);
    }
    const uint8_t *u = picture + (size_t)w * h, *v = u + (size_t)(w / 2) * (h / 2);
    for (int y = 0; y < e->coded_high / 2; y++) {
        uint8_t *row = to + e->image.offsets[1] + (size_t)y * e->image.pitches[1];
        size_t from = (size_t)(y < h / 2 ? y : h / 2 - 1) * (w / 2);
        for (int x = 0; x < e->coded_wide / 2; x++) {
            int at = x < w / 2 ? x : w / 2 - 1;
            row[2 * x] = u[from + at];
            row[2 * x + 1] = v[from + at];
        }
    }
    va.vaUnmapBuffer(d, e->image.buf);
    r = va.vaPutImage(d, e->surfaces[0], e->image.image_id, 0, 0, e->coded_wide, e->coded_high, 0, 0, e->coded_wide, e->coded_high);
    if (r != VA_STATUS_SUCCESS) return failed(e, "copying a picture", r);
    return 1;
}

static int32_t add(Encoder *e, VABufferType type, unsigned size, void *data) {
    VABufferID id;
    if (e->buffer_count >= (int)(sizeof e->buffers / sizeof *e->buffers)) return say("a picture has too many parts");
    VAStatus r = va.vaCreateBuffer(e->device.display, e->context, type, size, 1, data, &id);
    if (r != VA_STATUS_SUCCESS) return failed(e, "preparing a picture", r);
    e->buffers[e->buffer_count++] = id;
    return 1;
}

// A parameter that is not about one picture: its kind, then the numbers.
static int32_t add_misc(Encoder *e, VAEncMiscParameterType type, const void *data, size_t size) {
    union {
        VAEncMiscParameterBuffer head;
        uint8_t bytes[sizeof(VAEncMiscParameterBuffer) + 128];
    } m;
    memset(&m, 0, sizeof m);
    m.head.type = type;
    memcpy(m.bytes + sizeof(VAEncMiscParameterBuffer), data, size);
    return add(e, VAEncMiscParameterBufferType, (unsigned)(sizeof(VAEncMiscParameterBuffer) + size), m.bytes);
}

// One unit of the stream that this program wrote.
static int32_t add_header(Encoder *e, uint32_t type, const Bits *b) {
    if (b->full) return say("a header does not fit");
    VAEncPackedHeaderParameterBuffer p = {.type = type, .bit_length = bits_length(b), .has_emulation_bytes = 1};
    return add(e, VAEncPackedHeaderParameterBufferType, sizeof p, &p) && add(e, VAEncPackedHeaderDataBufferType, (p.bit_length + 7) / 8, (void *)b->bytes);
}

static int32_t add_rate(Encoder *e) {
    if (!e->s.bitrate) return 1;
    VAEncMiscParameterRateControl rc = {.bits_per_second = (uint32_t)e->s.bitrate, .target_percentage = 90, .window_size = 1000, .min_qp = 1, .max_qp = 51};
    VAEncMiscParameterFrameRate fr = {.framerate = (uint32_t)(e->s.per << 16 | e->s.rate)};
    // The two halves of the word hold 16 bits each.
    if (e->s.rate > 65535 || e->s.per > 65535) fr.framerate = (uint32_t)((e->s.rate + e->s.per / 2) / e->s.per);
    return add_misc(e, VAEncMiscParameterTypeRateControl, &rc, sizeof rc) && add_misc(e, VAEncMiscParameterTypeFrameRate, &fr, sizeof fr);
}

static int32_t h264_picture(Encoder *e, int key) {
    const BbhSettings *s = &e->s;
    VASurfaceID made = e->surfaces[1 + e->pictures % 2], before = e->surfaces[1 + (e->pictures + 1) % 2];
    unsigned mbs_wide = e->coded_wide / 16, mbs_high = e->coded_high / 16;
    if (key) {
        VAEncSequenceParameterBufferH264 q = {
            .level_idc = s->level, .intra_period = s->gop, .intra_idr_period = s->gop, .ip_period = 1,
            .bits_per_second = s->bitrate, .max_num_ref_frames = 1,
            .picture_width_in_mbs = mbs_wide, .picture_height_in_mbs = mbs_high,
            .seq_fields.bits = {.chroma_format_idc = 1, .frame_mbs_only_flag = 1, .direct_8x8_inference_flag = 1,
                                .log2_max_frame_num_minus4 = 4, .pic_order_cnt_type = 0, .log2_max_pic_order_cnt_lsb_minus4 = 4},
            .frame_cropping_flag = e->coded_wide != s->width || e->coded_high != s->height,
            .frame_crop_right_offset = (e->coded_wide - s->width) / 2, .frame_crop_bottom_offset = (e->coded_high - s->height) / 2,
            .vui_parameters_present_flag = 1,
            .vui_fields.bits = {.timing_info_present_flag = 1, .fixed_frame_rate_flag = 1},
            .num_units_in_tick = s->per, .time_scale = 2 * (uint32_t)s->rate,
        };
        if (!add(e, VAEncSequenceParameterBufferType, sizeof q, &q)) return 0;
    }
    uint32_t frame = e->since_key % 256, order = 2 * e->since_key % 256;
    VAEncPictureParameterBufferH264 p = {
        .CurrPic = {.picture_id = made, .frame_idx = frame, .TopFieldOrderCnt = order, .BottomFieldOrderCnt = order},
        .coded_buf = e->coded, .frame_num = frame, .pic_init_qp = s->qp, .num_ref_idx_l0_active_minus1 = 0,
        .pic_fields.bits = {.idr_pic_flag = key, .reference_pic_flag = 1, .entropy_coding_mode_flag = 1,
                            .deblocking_filter_control_present_flag = 1},
    };
    for (int i = 0; i < 16; i++) p.ReferenceFrames[i] = (VAPictureH264){.picture_id = VA_INVALID_ID, .flags = VA_PICTURE_H264_INVALID};
    VAPictureH264 old = {.picture_id = before, .frame_idx = (e->since_key + 255) % 256, .flags = VA_PICTURE_H264_SHORT_TERM_REFERENCE,
                         .TopFieldOrderCnt = (order + 254) % 256, .BottomFieldOrderCnt = (order + 254) % 256};
    if (!key) p.ReferenceFrames[0] = old;
    if (!add(e, VAEncPictureParameterBufferType, sizeof p, &p) || !add_rate(e)) return 0;
    Bits b;
    if (key) {
        h264_sequence(&b, s, mbs_wide, mbs_high);
        if (!add_header(e, VAEncPackedHeaderSequence, &b)) return 0;
        h264_parameters(&b, s);
        if (!add_header(e, VAEncPackedHeaderPicture, &b)) return 0;
    }
    h264_slice(&b, key, frame, order, e->idr);
    if (!add_header(e, VAEncPackedHeaderSlice, &b)) return 0;
    VAEncSliceParameterBufferH264 l = {
        .num_macroblocks = mbs_wide * mbs_high, .macroblock_info = VA_INVALID_ID, .slice_type = key ? 2 : 0,
        .idr_pic_id = e->idr, .pic_order_cnt_lsb = order,
    };
    for (int i = 0; i < 32; i++) {
        l.RefPicList0[i] = (VAPictureH264){.picture_id = VA_INVALID_ID, .flags = VA_PICTURE_H264_INVALID};
        l.RefPicList1[i] = l.RefPicList0[i];
    }
    if (!key) l.RefPicList0[0] = old;
    return add(e, VAEncSliceParameterBufferType, sizeof l, &l);
}

static int32_t h265_picture(Encoder *e, int key) {
    const BbhSettings *s = &e->s;
    VASurfaceID made = e->surfaces[1 + e->pictures % 2], before = e->surfaces[1 + (e->pictures + 1) % 2];
    if (key) {
        VAEncSequenceParameterBufferHEVC q = {
            .general_profile_idc = 1, .general_level_idc = s->level, .intra_period = s->gop, .intra_idr_period = s->gop, .ip_period = 1,
            .bits_per_second = s->bitrate, .pic_width_in_luma_samples = e->coded_wide, .pic_height_in_luma_samples = e->coded_high,
            .seq_fields.bits = {.chroma_format_idc = 1, .amp_enabled_flag = 1, .sample_adaptive_offset_enabled_flag = e->sao},
            .log2_min_luma_coding_block_size_minus3 = 0, .log2_diff_max_min_luma_coding_block_size = 3,
            .log2_min_transform_block_size_minus2 = 0, .log2_diff_max_min_transform_block_size = 3,
            .vui_parameters_present_flag = 1,
            .vui_fields.bits = {.vui_timing_info_present_flag = 1},
            .vui_num_units_in_tick = s->per, .vui_time_scale = s->rate,
        };
        if (!add(e, VAEncSequenceParameterBufferType, sizeof q, &q)) return 0;
    }
    int order = (int)e->since_key;
    VAEncPictureParameterBufferHEVC p = {
        .decoded_curr_pic = {.picture_id = made, .pic_order_cnt = order},
        .coded_buf = e->coded, .collocated_ref_pic_index = 0xFF, .pic_init_qp = s->qp,
        .nal_unit_type = key ? 19 : 1,
        .pic_fields.bits = {.idr_pic_flag = key, .coding_type = key ? 1 : 2, .reference_pic_flag = 1,
                            // A bit rate is kept by changing the QP from block to block.
                            .cu_qp_delta_enabled_flag = s->bitrate != 0},
    };
    for (int i = 0; i < 15; i++) p.reference_frames[i] = (VAPictureHEVC){.picture_id = VA_INVALID_ID, .flags = VA_PICTURE_HEVC_INVALID};
    VAPictureHEVC old = {.picture_id = before, .pic_order_cnt = order - 1};
    if (!key) p.reference_frames[0] = old;
    p.pic_fields.bits.pps_loop_filter_across_slices_enabled_flag = 1;
    if (!add(e, VAEncPictureParameterBufferType, sizeof p, &p) || !add_rate(e)) return 0;
    Bits b;
    if (key) {
        h265_video(&b, s);
        if (!add_header(e, VAEncPackedHeaderSequence, &b)) return 0;
        h265_sequence(&b, s, e->coded_wide, e->coded_high, e->sao);
        if (!add_header(e, VAEncPackedHeaderSequence, &b)) return 0;
        h265_parameters(&b, s);
        if (!add_header(e, VAEncPackedHeaderPicture, &b)) return 0;
    }
    h265_slice(&b, key, order, e->sao);
    if (!add_header(e, VAEncPackedHeaderSlice, &b)) return 0;
    VAEncSliceParameterBufferHEVC l = {
        .num_ctu_in_slice = (uint32_t)((e->coded_wide + 63) / 64) * ((e->coded_high + 63) / 64),
        .slice_type = key ? 2 : 1, .max_num_merge_cand = 5,
        .slice_fields.bits = {.last_slice_of_pic_flag = 1, .slice_sao_luma_flag = e->sao, .slice_sao_chroma_flag = e->sao,
                              .slice_loop_filter_across_slices_enabled_flag = 1},
    };
    for (int i = 0; i < 15; i++) {
        l.ref_pic_list0[i] = (VAPictureHEVC){.picture_id = VA_INVALID_ID, .flags = VA_PICTURE_HEVC_INVALID};
        l.ref_pic_list1[i] = l.ref_pic_list0[i];
    }
    if (!key) l.ref_pic_list0[0] = old;
    return add(e, VAEncSliceParameterBufferType, sizeof l, &l);
}

int32_t bbh_send(uint64_t handle, const uint8_t *picture, size_t size) {
    Encoder *e = (Encoder *)(uintptr_t)handle;
    if (!e) return say("the encoder is not open");
    if (e->broken) return say("the encoder failed before");
    if (e->busy || e->mapped) return say("the picture before was not taken");
    if (size != (size_t)e->s.width * e->s.height * 3 / 2) return say("the picture has the wrong size");
    if (!upload(e, picture)) return 0;
    int key = e->pictures % e->s.gop == 0;
    if (key) {
        if (e->pictures) e->idr = (e->idr + 1) & 0xFFFF;
        e->since_key = 0;
    }
    if (!(e->s.codec == BBH_H264 ? h264_picture(e, key) : h265_picture(e, key))) return 0;
    VADisplay d = e->device.display;
    VAStatus r = va.vaBeginPicture(d, e->context, e->surfaces[0]);
    if (r != VA_STATUS_SUCCESS) return failed(e, "starting a picture", r);
    r = va.vaRenderPicture(d, e->context, e->buffers, e->buffer_count);
    // The picture is not ended: without all its parts, Mesa's driver crashes there. The encoder takes no more, and closing lets go of it.
    if (r != VA_STATUS_SUCCESS) return failed(e, "handing over a picture", r);
    r = va.vaEndPicture(d, e->context);
    if (r != VA_STATUS_SUCCESS) return failed(e, "encoding a picture", r);
    e->busy = 1;
    e->pictures++;
    e->since_key++;
    return 1;
}

int32_t bbh_wait(uint64_t handle) {
    Encoder *e = (Encoder *)(uintptr_t)handle;
    if (!e || !e->busy) {
        say("no picture is on its way");
        return -1;
    }
    VADisplay d = e->device.display;
    VAStatus r = VA_STATUS_ERROR_UNIMPLEMENTED;
    if (va.sync_buffer) r = va.sync_buffer(d, e->coded, 10 * 1000 * 1000);
    if (r == VA_STATUS_ERROR_TIMEDOUT) return 0;
    if (r == VA_STATUS_ERROR_UNIMPLEMENTED) r = va.vaSyncSurface(d, e->surfaces[0]);
    if (r != VA_STATUS_SUCCESS) {
        failed(e, "encoding a picture (was the card reset or removed?)", r);
        return -1;
    }
    e->busy = 0;
    buffers_free(e);
    return 1;
}

static VACodedBufferSegment *map_coded(Encoder *e) {
    VACodedBufferSegment *first = NULL;
    VAStatus r = va.vaMapBuffer(e->device.display, e->coded, (void **)&first);
    if (r != VA_STATUS_SUCCESS) {
        failed(e, "fetching a picture", r);
        return NULL;
    }
    e->mapped = 1;
    return first;
}

static void unmap_coded(Encoder *e) {
    va.vaUnmapBuffer(e->device.display, e->coded);
    e->mapped = 0;
}

int64_t bbh_size(uint64_t handle) {
    Encoder *e = (Encoder *)(uintptr_t)handle;
    if (!e || e->busy) {
        say("the picture is not done");
        return -1;
    }
    int64_t n = 0;
    VACodedBufferSegment *c = map_coded(e);
    if (!c) return -1;
    for (; c; c = c->next) {
        if (c->status & VA_CODED_BUF_STATUS_SLICE_OVERFLOW_MASK) {
            unmap_coded(e);
            say("a picture did not fit into its memory");
            return -1;
        }
        n += c->size;
    }
    unmap_coded(e);
    return n;
}

int64_t bbh_take(uint64_t handle, uint8_t *out, size_t size) {
    Encoder *e = (Encoder *)(uintptr_t)handle;
    if (!e || e->busy) {
        say("the picture is not done");
        return -1;
    }
    size_t n = 0;
    VACodedBufferSegment *c = map_coded(e);
    if (!c) return -1;
    for (; c; c = c->next) {
        if (c->size > size - n) {
            unmap_coded(e);
            say("the picture is larger than its room");
            return -1;
        }
        memcpy(out + n, c->buf, c->size);
        n += c->size;
    }
    unmap_coded(e);
    return (int64_t)n;
}

#endif
