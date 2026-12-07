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
// pthread.h for a host that has none: upstream comms.c names its threads,
// mutexes and condition variables this way, here they are Win32 ones.
// The client harness includes it ahead of the system headers when it is
// built for Windows without pthreads, elsewhere the system header is taken.

#ifndef PM3_SHIM_PTHREAD_H
#define PM3_SHIM_PTHREAD_H

#include <errno.h>
#include <process.h>
#include <stdlib.h>
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0600 // condition variables
#endif
// winsock2.h has to come ahead of windows.h wherever both are included,
// and this header is the first place the client's sources meet either
#include <winsock2.h>
#include <windows.h>

typedef uintptr_t pthread_t;
typedef SRWLOCK pthread_mutex_t;
#define PTHREAD_MUTEX_INITIALIZER SRWLOCK_INIT
typedef CONDITION_VARIABLE pthread_cond_t;
#define PTHREAD_COND_INITIALIZER CONDITION_VARIABLE_INIT
typedef struct {
    int unused;
} pthread_attr_t;

static inline int pthread_mutex_lock(pthread_mutex_t *mutex) {
    AcquireSRWLockExclusive(mutex);
    return 0;
}

static inline int pthread_mutex_unlock(pthread_mutex_t *mutex) {
    ReleaseSRWLockExclusive(mutex);
    return 0;
}

// The mutexes are only ever taken exclusively by the users of this shim
static inline int pthread_cond_wait(pthread_cond_t *cond, pthread_mutex_t *mutex) {
    if (!SleepConditionVariableSRW(cond, mutex, INFINITE, 0)) {
        return EINVAL;
    }
    return 0;
}

static inline int pthread_cond_signal(pthread_cond_t *cond) {
    WakeConditionVariable(cond);
    return 0;
}

typedef struct {
    void *(*start)(void *);
    void *arg;
} pm3_thread_start_t;

static inline unsigned __stdcall pm3_thread_entry(void *context) {
    pm3_thread_start_t start = *(pm3_thread_start_t *)context;

    free(context);
    start.start(start.arg);
    return 0;
}

// No attributes, the callers pass NULL
static inline int pthread_create(pthread_t *thread, const pthread_attr_t *attr, void *(*start)(void *), void *arg) {
    (void)attr;

    pm3_thread_start_t *context = malloc(sizeof(*context));
    if (context == NULL) {
        return EAGAIN;
    }
    context->start = start;
    context->arg = arg;

    uintptr_t handle = _beginthreadex(NULL, 0, pm3_thread_entry, context, 0, NULL);
    if (handle == 0) {
        free(context);
        return EAGAIN;
    }
    *thread = handle;
    return 0;
}

static inline int pthread_join(pthread_t thread, void **value) {
    WaitForSingleObject((HANDLE)thread, INFINITE);
    CloseHandle((HANDLE)thread);
    if (value != NULL) {
        *value = NULL;
    }
    return 0;
}

// comms.c ends its thread with this, its frame must not continue afterwards
#define pthread_exit(value) ExitThread(0)

#endif // PM3_SHIM_PTHREAD_H
