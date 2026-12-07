//-----------------------------------------------------------------------------
// Copyright (C) Proxmark3 contributors. See AUTHORS.md for details.
//
// This program is free software: you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// This program is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
// GNU General Public License for more details.
//
// You should have received a copy of the GNU General Public License
// along with this program.  If not, see <https://www.gnu.org/licenses/>.
//-----------------------------------------------------------------------------
// What upstream comms.c and the uart backend need from the rest of the
// client. The lines the device prints go to stdout and into a log the
// harness can search, the rest is the smallest working answer.

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include <time.h>

// ui.h brings the pthreads of the host, on Windows those of shim/pthread.h,
// and with them windows.h: it has to stay ahead of the system headers below
#include "ui.h"
#include "util.h"
#include "comms.h"
#include "client_stubs.h"

#ifdef _WIN32
#include <windows.h>
#endif

session_arg_t g_session;
bool g_pendingPrompt = false;

#define LOG_BYTES (256 * 1024)

static pthread_mutex_t g_log_mutex = PTHREAD_MUTEX_INITIALIZER;
static char g_log[LOG_BYTES];
static size_t g_log_len;
// A tool with output of its own: only warnings and errors go to stdout
static bool g_quiet;

// The text without its colour codes, the escape sequences of ansi.h
static void plain(const char *in, size_t len, char *out, size_t size) {
    size_t w = 0;

    for (size_t i = 0; i < len && w + 1 < size; i++) {
        if (in[i] == 0x1b) { // ESC, parameters below 0x40, then a letter
            size_t j = i + 1;
            while (j < len && (unsigned char)in[j] < 0x40) {
                j++;
            }
            i = j; // the letter goes too
            continue;
        }
        out[w++] = in[i];
    }
    out[w] = '\0';
}

void PrintAndLogEx(logLevel_t level, const char *fmt, ...) {
    char line[1024], shown[1024];
    va_list args;

    va_start(args, fmt);
    vsnprintf(line, sizeof(line), fmt, args);
    va_end(args);

    pthread_mutex_lock(&g_log_mutex);
    size_t len = strlen(line);
    if (g_log_len + len + 1 < sizeof(g_log)) {
        memcpy(g_log + g_log_len, line, len);
        g_log_len += len;
        g_log[g_log_len++] = '\n';
    }
    pthread_mutex_unlock(&g_log_mutex);

    if (g_quiet) {
        if (level != FAILED && level != WARNING && level != ERR) {
            return;
        }
        plain(line, len, shown, sizeof(shown));
        snprintf(line, sizeof(line), "client: %s", shown);
    }
    fputs(line, stdout);
    fputc('\n', stdout);
    fflush(stdout);
}

bool stub_log_contains(const char *text) {
    pthread_mutex_lock(&g_log_mutex);
    g_log[g_log_len] = '\0';
    bool found = strstr(g_log, text) != NULL;
    pthread_mutex_unlock(&g_log_mutex);
    return found;
}

void stub_log_clear(void) {
    pthread_mutex_lock(&g_log_mutex);
    g_log_len = 0;
    pthread_mutex_unlock(&g_log_mutex);
}

bool stub_log_last_number(const char *text, long *number) {
    pthread_mutex_lock(&g_log_mutex);
    g_log[g_log_len] = '\0';
    const char *last = NULL;
    for (const char *found = g_log; (found = strstr(found, text)) != NULL; found++) {
        last = found;
    }
    bool ok = last != NULL && sscanf(last + strlen(text), "%ld", number) == 1;
    pthread_mutex_unlock(&g_log_mutex);
    return ok;
}

void stub_log_quiet(bool quiet) {
    g_quiet = quiet;
}

bool stub_log_line(const char *text, char *out, size_t size) {
    pthread_mutex_lock(&g_log_mutex);
    g_log[g_log_len] = '\0';
    const char *last = NULL;
    for (const char *found = g_log; (found = strstr(found, text)) != NULL; found++) {
        last = found;
    }
    bool ok = false;
    if (last != NULL) {
        const char *start = last;
        while (start > g_log && start[-1] != '\n') {
            start--;
        }
        const char *end = memchr(last, '\n', (size_t)(g_log + g_log_len - last));
        plain(start, (size_t)((end != NULL ? end : g_log + g_log_len) - start), out, size);
        // The debug channel of the device puts "[#] " in front of its lines
        const char *text_start = out;
        if (out[0] == '[' && strstr(out, "] ") != NULL) {
            text_start = strstr(out, "] ") + 2;
        }
        while (*text_start == ' ') {
            text_start++;
        }
        memmove(out, text_start, strlen(text_start) + 1);
        ok = true;
    }
    pthread_mutex_unlock(&g_log_mutex);
    return ok;
}

size_t stub_log_text(char *out, size_t size) {
    size_t used = 0;

    pthread_mutex_lock(&g_log_mutex);
    g_log[g_log_len] = '\0';
    const char *at = g_log, *end = g_log + g_log_len;
    while (at < end && used + 1 < size) {
        const char *eol = memchr(at, '\n', (size_t)(end - at));
        const char *stop = eol != NULL ? eol : end;
        if (stop > at) {
            char shown[1024];
            plain(at, (size_t)(stop - at), shown, sizeof(shown));
            const char *text = shown;
            if (text[0] == '[' && strstr(text, "] ") != NULL) {
                text = strstr(text, "] ") + 2;
            }
            size_t len = strlen(text);
            if (len > size - used - 2) {
                len = size - used - 2;
            }
            memcpy(out + used, text, len);
            used += len;
            out[used++] = '\n';
        }
        at = eol != NULL ? eol + 1 : end;
    }
    out[used] = '\0';
    pthread_mutex_unlock(&g_log_mutex);
    return used;
}

uint64_t msclock(void) {
#ifdef _WIN32
    return GetTickCount64();
#else
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000 + (uint64_t)ts.tv_nsec / 1000000;
#endif
}

// No console is watched in the harness
int kbd_enter_pressed(void) {
    return 0;
}

void str_lower(char *s) {
    for (; *s != '\0'; s++) {
        *s = (char)tolower((unsigned char)*s);
    }
}

char *str_dup(const char *src) {
    size_t len = strlen(src) + 1;
    char *copy = malloc(len);

    if (copy != NULL) {
        memcpy(copy, src, len);
    }
    return copy;
}
