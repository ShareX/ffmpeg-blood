// Where there is no encoder yet: everything says so.
#include "hwenc.h"
#include <string.h>

static const char NONE[] = "encoding on the graphics card is not supported on this system yet";

size_t bbh_error(char *text, size_t size) {
    size_t n = sizeof NONE - 1 < size ? sizeof NONE - 1 : size;
    memcpy(text, NONE, n);
    return n;
}
int32_t bbh_probe(int32_t c, const char *d, size_t n, BbhLimits *l) { (void)c, (void)d, (void)n, (void)l; return 0; }
uint64_t bbh_open(const BbhSettings *s, const char *d, size_t n) { (void)s, (void)d, (void)n; return 0; }
int32_t bbh_send(uint64_t e, const uint8_t *p, size_t n) { (void)e, (void)p, (void)n; return 0; }
int32_t bbh_wait(uint64_t e) { (void)e; return -1; }
int64_t bbh_size(uint64_t e) { (void)e; return -1; }
int64_t bbh_take(uint64_t e, uint8_t *o, size_t n) { (void)e, (void)o, (void)n; return -1; }
void bbh_close(uint64_t e) { (void)e; }
