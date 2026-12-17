/*
 * Minimal stand-in for Mesa's util/ralloc.h: the three calls
 * qpu_disasm.c makes, on top of malloc.
 *
 * Copyright (c) 2026 GBC CM4 AIO contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#ifndef MESA_SHIM_UTIL_RALLOC_H
#define MESA_SHIM_UTIL_RALLOC_H

#include <stdarg.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static inline void *rzalloc_size(const void *ctx, size_t size)
{
    (void)ctx;
    return calloc(1, size);
}

static inline bool ralloc_vasprintf_rewrite_tail(char **str, size_t *start,
                                                 const char *fmt, va_list args)
{
    va_list copy;
    int n;

    va_copy(copy, args);
    n = vsnprintf(NULL, 0, fmt, copy);
    va_end(copy);
    *str = realloc(*str, *start + n + 1);
    vsnprintf(*str + *start, n + 1, fmt, args);
    *start += n;
    return true;
}

static inline void ralloc_free(void *p)
{
    free(p);
}

#endif
