/*
 * Minimal stand-in for Mesa's util/macros.h, enough to build Mesa's
 * src/broadcom/qpu/{qpu_instr,qpu_pack,qpu_disasm}.c for the vector
 * generator (gen-qpu-vectors.c).
 *
 * Copyright (c) 2026 GBC CM4 AIO contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#ifndef MESA_SHIM_UTIL_MACROS_H
#define MESA_SHIM_UTIL_MACROS_H

#include <assert.h>
#include <stdint.h>
#include <stdlib.h>

#define ARRAY_SIZE(a) ((int)(sizeof(a) / sizeof((a)[0])))
#define STATIC_ASSERT(c) _Static_assert(c, #c)
#define UNREACHABLE(msg) abort()
#define ATTRIBUTE_CONST
#define ASSERTED
#define FALLTHROUGH __attribute__((fallthrough))
#define BITFIELD64_BIT(b) ((uint64_t)1 << (b))
#define BITFIELD64_MASK(b) \
    ((b) == 64 ? ~(uint64_t)0 : BITFIELD64_BIT(b) - 1)
#define BITFIELD64_RANGE(b, count) (BITFIELD64_MASK((b) + (count)) & \
                                    ~BITFIELD64_MASK(b))
#define MIN2(a, b) ((a) < (b) ? (a) : (b))
#define MAX2(a, b) ((a) > (b) ? (a) : (b))

#endif
