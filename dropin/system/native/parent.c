// On macOS a worker can still be blocked reading stdin after the caller kills
// the CLI. Only the CLI holds the write end, so EOF means that it is gone.
// The separate cleanup process owns the temporary directories in that case.
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <unistd.h>

static void *wait_for_parent(void *arg) {
    const int fd = (int)(intptr_t)arg;
    char byte;
    while (read(fd, &byte, 1) < 0 && errno == EINTR) {}
    _exit(1);
}

void smear_watch_parent(int32_t fd) {
    pthread_t thread;
    if (pthread_create(&thread, NULL, wait_for_parent, (void *)(intptr_t)fd) != 0)
        _exit(1);
    pthread_detach(thread);
}
