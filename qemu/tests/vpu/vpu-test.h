/*
 * VC4 VPU core tests: the harness
 *
 * Copyright (c) 2026 GBC CM4 AIO contributors
 * Derived from pimu (https://github.com/rusty-pi/pimu),
 * Copyright (c) 2026 Valtteri R, MIT License.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 *
 * A flat-RAM bus and the helpers pimu's tests/vpu_isa.rs is written
 * against (Machine::new, Vpu::new, load_code, step, fill, vrf.read/write).
 */

#ifndef VPU_TEST_H
#define VPU_TEST_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

#include "vc4-vpu.h"

#define CODE        0x00001000u
#define STACK_TOP   0x00008000u
/*
 * 1 MiB of RAM at 0, the four VC aliases (0x0, 0x40000000, 0x80000000,
 * 0xc0000000) folded onto it as pimu's Machine does; anything past it is a
 * bus error. Addresses in [MMIO_BASE, MMIO_BASE + MMIO_SIZE) are RAM that
 * host_ptr refuses, so they always take the slow path.
 */
#define RAM_SIZE    0x00100000u
#define MMIO_BASE   0x000f0000u
#define MMIO_SIZE   0x00010000u

#define NOP         0x0001
#define SLEEP       0x0002
#define RTI         0x000a

extern uint8_t *ram;
extern VC4VPUState *vpu;
/* false: the bus offers no host_ptr and every access is a callback */
extern bool fast_path;
extern unsigned bus_reads, bus_writes;

/* Zero RAM and the core; pc = CODE (pimu Machine::new + Vpu::new) */
void machine(void);
void load_code(uint32_t at, const uint16_t *parcels, size_t n);
void load_bytes(uint32_t at, const uint8_t *bytes, size_t n);
uint8_t m_load8(uint32_t addr);
uint16_t m_load16(uint32_t addr);
uint32_t m_load32(uint32_t addr);
void m_store8(uint32_t addr, uint8_t v);
void m_store16(uint32_t addr, uint16_t v);
void m_store32(uint32_t addr, uint32_t v);
/* byte i of [at, at + len) holds 0x40 + i (pimu tests' fill()) */
void fill(uint32_t at, uint32_t len);

void set_reg(unsigned n, uint32_t v);
uint32_t get_reg(unsigned n);
uint32_t vrf_read(unsigned row, unsigned e, unsigned w);
void vrf_write(unsigned row, unsigned e, unsigned w, uint32_t v);
uint8_t vrf_byte(unsigned row, unsigned col);
/* 64 bytes as 128 hex digits, the way the probe dumps print a row */
void vrf_row_hex(unsigned row, char out[129]);
void mem_row_hex(uint32_t addr, char out[129]);

/* Run one instruction; false (and a failure) when the core stopped */
bool step_ok(const char *file, int line);
const char *stop_name(VC4VPUStop stop);

extern int checks;
extern int failures;
extern const char *current_test;
void check_fail(const char *file, int line, const char *fmt, ...)
    __attribute__((format(printf, 3, 4)));

#define CHECK(cond, ...) \
    do { \
        checks++; \
        if (!(cond)) { \
            check_fail(__FILE__, __LINE__, __VA_ARGS__); \
        } \
    } while (0)

#define CHECK_EQ(got, want, what, ...) \
    do { \
        uint64_t got_ = (uint64_t)(got), want_ = (uint64_t)(want); \
        checks++; \
        if (got_ != want_) { \
            check_fail(__FILE__, __LINE__, what ": got 0x%llx want 0x%llx", \
                       ##__VA_ARGS__, (unsigned long long)got_, \
                       (unsigned long long)want_); \
        } \
    } while (0)

/* Step, and leave the test if the core stopped */
#define STEP() \
    do { \
        if (!step_ok(__FILE__, __LINE__)) { \
            return; \
        } \
    } while (0)

typedef struct TestCase {
    const char *name;
    void (*fn)(void);
} TestCase;

/*
 * A file of tests registers its array from a constructor, so that any
 * subset of test files links:
 *   static void __attribute__((constructor)) reg(void)
 *   { register_suite(tests, sizeof(tests) / sizeof(tests[0])); }
 */
void register_suite(const TestCase *tests, size_t n);

#endif
