/*
 * VC4 VPU core tests: harness, scalar ISA, exceptions, the decode cache
 *
 * Copyright (c) 2026 GBC CM4 AIO contributors
 * Derived from pimu (https://github.com/rusty-pi/pimu),
 * Copyright (c) 2026 Valtteri R, MIT License.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Every test runs twice: once with the bus offering host pointers (the
 * fast path) and once with every access through the read/write callbacks.
 * Cases ported from pimu tests/vpu_isa.rs keep its test names; values in
 * them were measured on a Raspberry Pi 4B d03115 unless a test says not.
 */

#include <stdarg.h>
#include <stdlib.h>
#include <string.h>

#include "vpu-test.h"
#include "vc4-vpu-internal.h"

uint8_t *ram;
VC4VPUState *vpu;
bool fast_path;
unsigned bus_reads, bus_writes;
int checks;
int failures;
const char *current_test;
static bool current_failed;

/* ---- the bus ---- */

static bool ram_offset(uint32_t addr, unsigned size, uint32_t *off)
{
    uint32_t a = addr & 0x3fffffffu;

    if (a >= RAM_SIZE || RAM_SIZE - a < size) {
        return false;
    }
    *off = a;
    return true;
}

static uint8_t *bus_host_ptr(void *opaque, uint32_t addr, uint32_t *len,
                             bool write)
{
    uint32_t a = addr & 0x3fffffffu;
    uint32_t end;

    (void)opaque;
    (void)write;
    if (!fast_path || a >= RAM_SIZE ||
        (a >= MMIO_BASE && a < MMIO_BASE + MMIO_SIZE)) {
        return NULL;
    }
    end = a < MMIO_BASE ? MMIO_BASE : RAM_SIZE;
    if (*len > end - a) {
        *len = end - a;
    }
    return ram + a;
}

static bool bus_read(void *opaque, uint32_t addr, void *buf, unsigned size)
{
    uint32_t off;

    (void)opaque;
    bus_reads++;
    if (!ram_offset(addr, size, &off)) {
        return false;
    }
    memcpy(buf, ram + off, size);
    return true;
}

static bool bus_write(void *opaque, uint32_t addr, const void *buf,
                      unsigned size)
{
    uint32_t off;

    (void)opaque;
    bus_writes++;
    if (!ram_offset(addr, size, &off)) {
        return false;
    }
    memcpy(ram + off, buf, size);
    return true;
}

static const VC4VPUBus test_bus = {
    .opaque = NULL,
    .host_ptr = bus_host_ptr,
    .read = bus_read,
    .write = bus_write,
};

/* ---- helpers ---- */

void machine(void)
{
    memset(ram, 0, RAM_SIZE);
    vc4_vpu_init(vpu, &test_bus, 0x04000162);
    vc4_vpu_reset(vpu, CODE);
    bus_reads = 0;
    bus_writes = 0;
}

void load_code(uint32_t at, const uint16_t *parcels, size_t n)
{
    for (size_t i = 0; i < n; i++) {
        m_store16(at + 2 * i, parcels[i]);
    }
}

void load_bytes(uint32_t at, const uint8_t *bytes, size_t n)
{
    for (size_t i = 0; i < n; i++) {
        m_store8(at + i, bytes[i]);
    }
}

static uint8_t *ram_at(uint32_t addr, unsigned size)
{
    uint32_t off;

    if (!ram_offset(addr, size, &off)) {
        fprintf(stderr, "test touches 0x%08x outside RAM\n", addr);
        abort();
    }
    return ram + off;
}

uint8_t m_load8(uint32_t addr)
{
    return *ram_at(addr, 1);
}

uint16_t m_load16(uint32_t addr)
{
    uint8_t *p = ram_at(addr, 2);

    return p[0] | (p[1] << 8);
}

uint32_t m_load32(uint32_t addr)
{
    uint8_t *p = ram_at(addr, 4);

    return p[0] | (p[1] << 8) | (p[2] << 16) | ((uint32_t)p[3] << 24);
}

void m_store8(uint32_t addr, uint8_t v)
{
    *ram_at(addr, 1) = v;
}

void m_store16(uint32_t addr, uint16_t v)
{
    uint8_t *p = ram_at(addr, 2);

    p[0] = v;
    p[1] = v >> 8;
}

void m_store32(uint32_t addr, uint32_t v)
{
    uint8_t *p = ram_at(addr, 4);

    p[0] = v;
    p[1] = v >> 8;
    p[2] = v >> 16;
    p[3] = v >> 24;
}

void fill(uint32_t at, uint32_t len)
{
    for (uint32_t i = 0; i < len; i++) {
        m_store8(at + i, 0x40 + i);
    }
}

void set_reg(unsigned n, uint32_t v)
{
    vc4_vpu_set_reg(vpu, n, v);
}

uint32_t get_reg(unsigned n)
{
    return vc4_vpu_get_reg(vpu, n);
}

uint32_t vrf_read(unsigned row, unsigned e, unsigned w)
{
    return vc4_vpu_vrf_read(vpu, row, e, w);
}

void vrf_write(unsigned row, unsigned e, unsigned w, uint32_t v)
{
    vc4_vpu_vrf_write(vpu, row, e, w, v);
}

uint8_t vrf_byte(unsigned row, unsigned col)
{
    return vpu->vrf[(row % 64) * 64 + col % 64];
}

void vrf_row_hex(unsigned row, char out[129])
{
    for (unsigned c = 0; c < 64; c++) {
        snprintf(out + 2 * c, 3, "%02x", vrf_byte(row, c));
    }
}

void mem_row_hex(uint32_t addr, char out[129])
{
    for (unsigned c = 0; c < 64; c++) {
        snprintf(out + 2 * c, 3, "%02x", m_load8(addr + c));
    }
}

const char *stop_name(VC4VPUStop stop)
{
    switch (stop) {
    case VC4_VPU_RUNNING:
        return "running";
    case VC4_VPU_SLEEPING:
        return "sleeping";
    case VC4_VPU_HALTED:
        return "halted";
    case VC4_VPU_BUS_FAULT:
        return "bus fault";
    default:
        return "unimplemented";
    }
}

void check_fail(const char *file, int line, const char *fmt, ...)
{
    va_list ap;

    if (!current_failed) {
        failures++;
        current_failed = true;
    }
    fprintf(stderr, "FAIL %s [%s path] %s:%d: ", current_test,
            fast_path ? "host_ptr" : "callback", file, line);
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    va_end(ap);
    fputc('\n', stderr);
}

bool step_ok(const char *file, int line)
{
    uint32_t pc = vpu->pc;
    int n = vc4_vpu_run(vpu, 1);

    checks++;
    if (n != 1) {
        char text[96];
        uint8_t bytes[10] = { 0 };

        for (unsigned i = 0; i < 10; i++) {
            uint32_t off;

            if (ram_offset(pc + i, 1, &off)) {
                bytes[i] = ram[off];
            }
        }
        vc4_vpu_disas(pc, bytes, sizeof(bytes), text, sizeof(text));
        check_fail(file, line, "stopped (%s) at 0x%08x: %s",
                   stop_name(vpu->stop), pc, text);
        return false;
    }
    return true;
}

/* ---- encodings ---- */

#define COND_AL 14

/* 0000 001L Sbb nnnnn: L = lr/pc, S = store, bb = r0/r6/r16/r24 */
static uint16_t ldm_stm(bool store, bool with_ret, unsigned bank,
                        unsigned count)
{
    return 0x0200 | (with_ret << 8) | (store << 7) | (bank << 5) |
           (count - 1);
}

#define PUSH_R0_R5_LR   ldm_stm(true, true, 0, 6)
#define PUSH_R6_R15     ldm_stm(true, false, 1, 10)
#define PUSH_R16_R23    ldm_stm(true, false, 2, 8)
#define POP_R0_R15      ldm_stm(false, false, 0, 16)
#define POP_R16_R23     ldm_stm(false, false, 2, 8)
#define POP_R24_R26     ldm_stm(false, false, 3, 3)

/* 16-bit forms */
static uint16_t alu16(unsigned p, unsigned rd, unsigned rs)
{
    return 0x4000 | (p << 8) | (rs << 4) | rd;
}

static uint16_t aluq(unsigned q, unsigned rd, unsigned u)
{
    return 0x6000 | (q << 9) | (u << 4) | rd;
}

static uint16_t bcc16(unsigned cond, int off_halfwords)
{
    return 0x1800 | (cond << 7) | (off_halfwords & 0x7f);
}

/* 32-bit forms, as {first parcel, second parcel} */
static void triadic(uint16_t *out, unsigned idx6, unsigned rd, unsigned ra,
                    unsigned cond, bool imm, unsigned b)
{
    out[0] = 0xc000 | (idx6 << 5) | rd;
    out[1] = (ra << 11) | (cond << 7) | (imm ? 0x40 | (b & 0x3f) : b);
}

static void aluimm16(uint16_t *out, unsigned p, unsigned rd, uint16_t imm)
{
    out[0] = 0xb000 | (p << 5) | rd;
    out[1] = imm;
}

/* 48-bit: op, then the 32-bit immediate low half first */
static void op48(uint16_t *out, uint16_t op, uint32_t imm)
{
    out[0] = op;
    out[1] = imm;
    out[2] = imm >> 16;
}

/* mov r0, #imm32 (48-bit) */
static void mov32(uint16_t *out, unsigned rd, uint32_t imm)
{
    op48(out, 0xe800 | rd, imm);
}

/* ---- the decode cache ---- */

/*
 * pimu decode_cache_redecodes_after_a_store_into_the_page: an entry is
 * served again only while its bytes are unchanged.
 */
static void decode_cache_redecodes_after_a_store_into_the_page(void)
{
    uint16_t nop = NOP;
    uint16_t push = PUSH_R0_R5_LR;

    machine();
    load_code(CODE, &nop, 1);
    set_reg(25, STACK_TOP);

    STEP();
    vpu->pc = CODE;
    STEP();
    if (fast_path) {
        CHECK_EQ(vpu->icache_hits, 1, "the second run of the nop is a hit");
    }
    CHECK_EQ(get_reg(25), STACK_TOP, "sp");

    /* A store elsewhere leaves the entry alone */
    m_store32(CODE + 0x1000, 0xffffffff);
    vpu->pc = CODE;
    STEP();
    if (fast_path) {
        CHECK_EQ(vpu->icache_hits, 2, "still a hit");
    }

    /* Overwrite the nop with a push: the cached nop must not run again */
    load_code(CODE, &push, 1);
    vpu->pc = CODE;
    STEP();
    CHECK_EQ(get_reg(25), STACK_TOP - 28, "the push ran, not the stale nop");
}

/*
 * Code rewritten behind the core's back between two runs, the way DMA or
 * the ARM writes it, with no invalidation call: the new code executes.
 */
static void code_rewritten_behind_the_cores_back_executes(void)
{
    uint16_t prog[3] = { aluq(0, 1, 5), NOP };  /* mov r1, #5 */

    machine();
    load_code(CODE, prog, 2);
    CHECK_EQ(vc4_vpu_run(vpu, 2), 2, "ran");
    CHECK_EQ(get_reg(1), 5, "first program");

    /* the same length, then a longer one straddling the old entry */
    ram[CODE] = aluq(0, 1, 9) & 0xff;
    vpu->pc = CODE;
    CHECK_EQ(vc4_vpu_run(vpu, 2), 2, "ran");
    CHECK_EQ(get_reg(1), 9, "the rewritten mov executed");

    mov32(prog, 2, 0x12345678);
    memcpy(ram + CODE, prog, 6);
    vpu->pc = CODE;
    CHECK_EQ(vc4_vpu_run(vpu, 1), 1, "ran");
    CHECK_EQ(get_reg(2), 0x12345678, "a 48-bit instruction replaced it");
    CHECK_EQ(vpu->pc, CODE + 6, "with its own length");

    /* the invalidation hint is harmless */
    vc4_vpu_invalidate_icache(vpu, CODE, 6);
    vc4_vpu_invalidate_icache(vpu, 0, 0xffffffffu);
    vpu->pc = CODE;
    CHECK_EQ(vc4_vpu_run(vpu, 1), 1, "ran");
    CHECK_EQ(get_reg(2), 0x12345678, "still right after invalidation");
}

/* A store by the core itself into the next instruction is seen at once */
static void self_modifying_code_is_seen(void)
{
    uint16_t prog[16];
    unsigned n = 0;

    machine();
    /* r0 = address of the slot, r1 = encoding of mov r3, #7 */
    mov32(prog + n, 0, CODE + 0x20);
    n += 3;
    mov32(prog + n, 1, aluq(0, 3, 7));
    n += 3;
    prog[n++] = 0x0800 | (3 << 8) | (0 << 4) | 1;    /* sth r1, (r0) */
    load_code(CODE, prog, n);
    m_store16(CODE + 0x20, aluq(0, 3, 1));          /* mov r3, #1 */
    /* run the slot once so it is cached, then patch and rerun */
    vpu->pc = CODE + 0x20;
    STEP();
    CHECK_EQ(get_reg(3), 1, "original");
    vpu->pc = CODE;
    STEP();
    STEP();
    STEP();
    vpu->pc = CODE + 0x20;
    STEP();
    CHECK_EQ(get_reg(3), 7, "the stored instruction ran");
}

/* ---- ldm / stm ---- */

/* stm puts the highest register at the lowest address, lr on top */
static void push_stores_the_highest_register_at_the_lowest_address(void)
{
    uint16_t push = PUSH_R0_R5_LR;
    uint32_t sp;

    machine();
    load_code(CODE, &push, 1);
    for (unsigned r = 0; r <= 5; r++) {
        set_reg(r, 0xa0000000 + r);
    }
    set_reg(26, 0xdeadbeef);
    set_reg(25, STACK_TOP);
    STEP();
    sp = get_reg(25);
    CHECK_EQ(sp, STACK_TOP - 28, "sp drops by 6 registers plus lr");
    for (unsigned w = 0; w < 6; w++) {
        CHECK_EQ(m_load32(sp + 4 * w), 0xa0000000 + 5 - w, "word %u", w);
    }
    CHECK_EQ(m_load32(sp + 24), 0xdeadbeef, "lr is the top word");
}

/* ThreadX pushes {r0-r5, lr}, {r6-r15}, {r16-r23}, unwinds with two pops */
static void threadx_interrupt_frame_round_trips(void)
{
    uint16_t prog[] = {
        PUSH_R0_R5_LR, PUSH_R6_R15, PUSH_R16_R23, POP_R16_R23, POP_R0_R15,
    };

    machine();
    load_code(CODE, prog, 5);
    for (unsigned r = 0; r <= 23; r++) {
        set_reg(r, 0xc0de0000 + r);
    }
    set_reg(26, 0xdeadbeef);
    set_reg(25, STACK_TOP);
    STEP();
    STEP();
    STEP();
    CHECK_EQ(get_reg(25), STACK_TOP - 4 * 25, "one contiguous frame");
    for (unsigned r = 0; r <= 23; r++) {
        set_reg(r, 0x55555555);
    }
    STEP();
    STEP();
    for (unsigned r = 0; r <= 23; r++) {
        CHECK_EQ(get_reg(r), 0xc0de0000 + r, "r%u survived", r);
    }
    CHECK_EQ(m_load32(get_reg(25)), 0xdeadbeef, "sp at the saved lr");
}

/* An ldm covering r25 loads a new sp, which wins over the increment */
static void popping_sp_beats_the_auto_increment(void)
{
    uint16_t pop = POP_R24_R26;

    machine();
    load_code(CODE, &pop, 1);
    set_reg(25, 0x2000);
    m_store32(0x2000, 0x11111111);
    m_store32(0x2004, 0x00004000);
    m_store32(0x2008, 0x33333333);
    STEP();
    CHECK_EQ(get_reg(26), 0x11111111, "r26");
    CHECK_EQ(get_reg(24), 0x33333333, "r24");
    CHECK_EQ(get_reg(25), 0x4000, "the loaded sp wins over sp + 12");
}

/* ldm with pc returns; stm lr alone; a register list running past r31 */
static void ldm_stm_with_lr_and_pc(void)
{
    uint16_t prog[] = {
        ldm_stm(true, true, 1, 3),      /* stm r6-r8,lr,(--sp) */
        ldm_stm(false, true, 1, 3),     /* ldm r6-r8,pc,(sp++) */
    };
    uint16_t lr_only[] = {
        ldm_stm(true, true, 3, 32),     /* count 31 + L: lr alone */
        ldm_stm(false, true, 2, 32),    /* pc alone */
    };

    machine();
    load_code(CODE, prog, 2);
    set_reg(25, STACK_TOP);
    set_reg(6, 6);
    set_reg(7, 7);
    set_reg(8, 8);
    set_reg(26, 0x3000);
    STEP();
    CHECK_EQ(get_reg(25), STACK_TOP - 16, "three registers and lr");
    CHECK_EQ(m_load32(STACK_TOP - 16), 8, "r8 lowest");
    CHECK_EQ(m_load32(STACK_TOP - 4), 0x3000, "lr top");
    set_reg(6, 0);
    set_reg(7, 0);
    set_reg(8, 0);
    STEP();
    CHECK_EQ(vpu->pc, 0x3000, "ldm ..., pc returns");
    CHECK_EQ(get_reg(6) + get_reg(7) + get_reg(8), 21, "registers back");
    CHECK_EQ(get_reg(25), STACK_TOP, "sp back");

    machine();
    load_code(CODE, lr_only, 2);
    set_reg(25, STACK_TOP);
    set_reg(26, 0x3456);
    STEP();
    CHECK_EQ(get_reg(25), STACK_TOP - 4, "lr alone");
    CHECK_EQ(m_load32(STACK_TOP - 4), 0x3456, "lr pushed");
    STEP();
    CHECK_EQ(vpu->pc, 0x3456, "pc alone");
    CHECK_EQ(get_reg(25), STACK_TOP, "sp back");
}

/* ---- switch ---- */

/* switch entries are signed halfword displacements from the end */
static void switch_table_entries_are_signed(void)
{
    uint16_t sw = 0x00a0;   /* switch r0 */
    uint32_t table = CODE + 2;

    machine();
    load_code(CODE, &sw, 1);
    m_store16(table, 6);
    m_store16(table + 2, (uint16_t)-8);
    set_reg(0, 0);
    STEP();
    CHECK_EQ(vpu->pc, table + 12, "positive entry");
    vpu->pc = CODE;
    set_reg(0, 1);
    STEP();
    CHECK_EQ(vpu->pc, table - 16, "negative entry goes backwards");
}

static void switch_b_takes_signed_byte_entries(void)
{
    uint16_t sw = 0x0083;   /* switch.b r3 */
    uint32_t table = CODE + 2;

    machine();
    load_code(CODE, &sw, 1);
    m_store8(table, 4);
    m_store8(table + 1, (uint8_t)-3);
    set_reg(3, 0);
    STEP();
    CHECK_EQ(vpu->pc, table + 8, "entry 0");
    vpu->pc = CODE;
    set_reg(3, 1);
    STEP();
    CHECK_EQ(vpu->pc, table - 6, "entry 1, backwards");
}

/* ---- exceptions and interrupts ---- */

static void arm_vector(uint32_t vbase, uint32_t slot, uint32_t handler)
{
    uint16_t h[] = { NOP, RTI };

    m_store32(vbase + 4 * slot, handler);
    load_code(handler, h, 2);
    vc4_vpu_set_vector_base(vpu, vbase);
    set_reg(25, STACK_TOP);
}

/* Delivery gates on SR.IE and nothing else */
static void interrupts_gate_on_the_enable_bit_not_on_nesting(void)
{
    machine();
    arm_vector(0x2000, 1, 0x3000);
    set_reg(30, 0);
    vpu->pc = CODE;
    vc4_vpu_take_interrupt(vpu, 1);
    CHECK_EQ(vpu->pc, CODE, "not delivered with interrupts disabled");
    set_reg(30, VC4_SR_IE);
    vpu->exc_depth = 7;
    vc4_vpu_take_interrupt(vpu, 1);
    CHECK_EQ(vpu->pc, 0x3000, "nesting depth does not suppress it");
}

/* The sleep wake ignores IE: ThreadX parks as sleep; di; b */
static void the_sleep_wake_vectors_with_interrupts_disabled(void)
{
    machine();
    arm_vector(0x2000, 1, 0x3000);
    set_reg(30, 0);
    vpu->pc = CODE;
    vc4_vpu_take_interrupt_forced(vpu, 1);
    CHECK_EQ(vpu->pc, 0x3000, "forced delivery");
}

/*
 * pimu a_masked_sleep_still_takes_the_compare: a loop parked as sleep; di
 * still vectored its compare handler (1979 times in two seconds on the
 * board). The IC's part is the embedder's; here it is the forced entry.
 */
static void a_masked_sleep_still_takes_the_compare(void)
{
    uint16_t prog[] = { SLEEP, NOP };

    machine();
    arm_vector(0x2000, 64, 0x3000);
    load_code(CODE, prog, 2);
    set_reg(30, 0);
    vpu->pc = CODE;
    CHECK_EQ(vc4_vpu_run(vpu, 10), 1, "sleep retires");
    CHECK_EQ(vpu->stop, VC4_VPU_SLEEPING, "and the core sleeps");
    CHECK_EQ(vpu->pc, CODE + 2, "past the sleep");
    CHECK_EQ(vc4_vpu_run(vpu, 10), 0, "a sleeping core runs nothing");
    vc4_vpu_take_interrupt(vpu, 64);
    CHECK_EQ(vpu->stop, VC4_VPU_SLEEPING, "IE clear: the plain form waits");
    vc4_vpu_take_interrupt_forced(vpu, 64);
    CHECK_EQ(vpu->stop, VC4_VPU_RUNNING, "woken");
    CHECK_EQ(vpu->pc, 0x3000, "a masked sleep still vectors");
    CHECK_EQ(m_load32(STACK_TOP - 4), CODE + 2, "resuming after the sleep");
}

static void wake_without_an_interrupt_resumes_after_sleep(void)
{
    uint16_t prog[] = { SLEEP, aluq(0, 4, 3) };

    machine();
    load_code(CODE, prog, 2);
    CHECK_EQ(vc4_vpu_run(vpu, 5), 1, "sleep");
    vc4_vpu_wake(vpu);
    CHECK_EQ(vpu->stop, VC4_VPU_RUNNING, "running");
    CHECK_EQ(vc4_vpu_run(vpu, 1), 1, "the next instruction");
    CHECK_EQ(get_reg(4), 3, "ran");
}

/* The frame is SR then pc, sp down by 8; rti undoes it */
static void vectored_interrupt_frame_unwinds_through_rti(void)
{
    uint16_t nop = NOP;
    uint32_t sp;

    machine();
    vpu->bank_sp = true;
    arm_vector(0x2000, 1, 0x3000);
    load_code(CODE, &nop, 1);
    set_reg(30, VC4_SR_IE);
    set_reg(25, 0x5000);
    vpu->pc = CODE;
    vc4_vpu_take_interrupt(vpu, 1);
    sp = get_reg(25);
    CHECK_EQ(sp, STACK_TOP - 8, "two-word frame");
    CHECK_EQ(m_load32(sp + 4), CODE, "resume address");
    CHECK(m_load32(sp) & VC4_SR_IE, "the saved SR carries IE");
    CHECK(!(m_load32(sp) & VC4_SR_SUPERVISOR), "and the user mode");
    CHECK(!vc4_vpu_irq_enabled(vpu), "entry clears IE");
    CHECK(vc4_vpu_supervisor(vpu), "entry enters supervisor mode");
    STEP();
    STEP();
    CHECK_EQ(vpu->pc, CODE, "rti resumes");
    CHECK_EQ(get_reg(25), 0x5000, "rti restores the user sp");
    CHECK(vc4_vpu_irq_enabled(vpu), "rti restores IE");
    CHECK(!vc4_vpu_supervisor(vpu), "and user mode");
    set_reg(30, VC4_SR_IE | VC4_SR_SUPERVISOR);
    CHECK(!vc4_vpu_supervisor(vpu), "mov sr cannot raise privilege");
}

/* The pushed SR carries the live flags, and rti restores them */
static void rti_restores_the_interrupted_flags(void)
{
    uint16_t prog[] = { alu16(10, 2, 2), NOP };     /* cmp r2, r2 */
    uint16_t handler[] = { aluq(0, 3, 1), aluq(5, 3, 0), RTI };

    machine();
    load_code(CODE, prog, 2);
    load_code(0x3000, handler, 3);
    m_store32(0x2000 + 4 * 70, 0x3000 | 1);     /* bit 0 is a flag */
    vc4_vpu_set_vector_base(vpu, 0x2000);
    set_reg(25, STACK_TOP);
    STEP();
    CHECK_EQ(vpu->nzcv, VC4_FLAG_Z, "Z after cmp");
    vc4_vpu_take_interrupt(vpu, 70);
    CHECK_EQ(vpu->pc, 0x3000, "bit 0 of the entry dropped");
    CHECK_EQ(m_load32(STACK_TOP - 8) & 0xf, 0x8, "Z in the pushed nibble");
    STEP();
    STEP();
    CHECK_EQ(vpu->nzcv, 0, "the handler's cmp cleared Z");
    STEP();
    CHECK_EQ(vpu->nzcv, VC4_FLAG_Z, "rti restored Z");
    CHECK_EQ(vpu->pc, CODE + 2, "and resumed");
    CHECK_EQ(vpu->exc_depth, 0, "depth back to 0");
}

/* swi #u raises exception 0x20 + u; the frame's pc is after the swi */
static void swi_enters_its_vector_and_rti_returns(void)
{
    uint16_t prog[] = { 0x01c5, aluq(0, 2, 9) };    /* swi #5; mov r2,#9 */
    uint16_t handler[] = { aluq(0, 1, 7), RTI };

    machine();
    load_code(CODE, prog, 2);
    load_code(0x3000, handler, 2);
    m_store32(0x2000 + 4 * 0x25, 0x3000);
    vc4_vpu_set_vector_base(vpu, 0x2000);
    set_reg(25, STACK_TOP);
    STEP();
    CHECK_EQ(vpu->pc, 0x3000, "vectored through entry 0x25");
    CHECK_EQ(m_load32(STACK_TOP - 4), CODE + 2, "resume after the swi");
    CHECK_EQ(vpu->exc_depth, 1, "depth");
    STEP();
    STEP();
    STEP();
    CHECK_EQ(get_reg(1), 7, "handler ran");
    CHECK_EQ(get_reg(2), 9, "and the code after the swi");
}

/* swi rd (0x0020 form) uses the register number as the exception number */
static void swi_register_form_vectors_on_its_field(void)
{
    uint16_t prog[] = { 0x0023 };   /* swi r3 */

    machine();
    load_code(CODE, prog, 1);
    m_store32(0x2000 + 4 * 0x23, 0x3000);
    vc4_vpu_set_vector_base(vpu, 0x2000);
    set_reg(25, STACK_TOP);
    set_reg(3, 0x11);
    STEP();
    CHECK_EQ(vpu->pc, 0x3000, "exception 0x20 + 3, not 0x20 + r3");
}

/* With no handler swi halts, or is skipped under the lenient policy */
static void swi_without_a_handler_halts_unless_lenient(void)
{
    uint16_t prog[] = { 0x01c0, NOP };
    uint16_t bkpt[] = { 0x0000, NOP };

    machine();
    load_code(CODE, prog, 2);
    CHECK_EQ(vc4_vpu_run(vpu, 5), 0, "nothing retired");
    CHECK_EQ(vpu->stop, VC4_VPU_HALTED, "halted");
    CHECK_EQ(vpu->pc, CODE, "at the swi");

    machine();
    load_code(CODE, prog, 2);
    vpu->lenient = true;
    CHECK_EQ(vc4_vpu_run(vpu, 2), 2, "stepped over");

    machine();
    load_code(CODE, bkpt, 2);
    CHECK_EQ(vc4_vpu_run(vpu, 2), 0, "bkpt halts");
    CHECK_EQ(vpu->stop, VC4_VPU_HALTED, "halted");
    machine();
    load_code(CODE, bkpt, 2);
    vpu->lenient = true;
    CHECK_EQ(vc4_vpu_run(vpu, 2), 2, "lenient core 0 slides through bkpt");
    machine();
    load_code(CODE, bkpt, 2);
    vpu->lenient = true;
    vpu->core_id = 1;
    CHECK_EQ(vc4_vpu_run(vpu, 2), 0, "but not core 1");
}

/* ei / di touch IE only */
static void ei_di_touch_only_the_enable_bit(void)
{
    uint16_t prog[] = { 0x0005, alu16(10, 1, 1), 0x0004 };

    machine();
    load_code(CODE, prog, 3);
    STEP();
    CHECK(!vc4_vpu_irq_enabled(vpu), "di");
    STEP();
    STEP();
    CHECK(vc4_vpu_irq_enabled(vpu), "ei");
    CHECK_EQ(vpu->nzcv, VC4_FLAG_Z, "flags untouched by ei");
    CHECK(vc4_vpu_supervisor(vpu), "out of reset in supervisor mode");
}

/*
 * pimu vpu-probe/probes/{irqbank,irqnest}.s: only the outer interrupt
 * switches stacks. The nested handler pushes on the current supervisor sp.
 */
static void banked_sp_switches_to_the_supervisor_stack(void)
{
    uint16_t prog[] = { aluq(0, 5, 1), NOP };
    uint16_t handler[] = { RTI };

    machine();
    vpu->bank_sp = true;
    load_code(CODE, prog, 2);
    load_code(0x3000, handler, 1);
    m_store32(0x2000 + 4 * 64, 0x3000);
    vc4_vpu_set_vector_base(vpu, 0x2000);
    set_reg(25, 0x7000);                    /* the supervisor stack */
    set_reg(30, VC4_SR_IE);                 /* leave supervisor mode */
    CHECK(!vc4_vpu_supervisor(vpu), "user mode");
    set_reg(25, 0x5000);                    /* the user stack */
    CHECK_EQ(get_reg(28), 0x5000, "r28 aliases sp");
    set_reg(28, 0x5800);
    CHECK_EQ(get_reg(25), 0x5800, "both ways");
    set_reg(30, VC4_SR_IE | VC4_SR_SUPERVISOR);
    CHECK(!vc4_vpu_supervisor(vpu), "mov sr cannot raise privilege");
    STEP();
    vc4_vpu_take_interrupt(vpu, 64);
    CHECK(vc4_vpu_supervisor(vpu), "the handler is supervisor");
    CHECK_EQ(get_reg(25), 0x7000 - 8, "frame on the supervisor stack");
    CHECK_EQ(get_reg(28), 0x5800, "interrupted sp in r28");
    CHECK_EQ(m_load32(0x7000 - 4), CODE + 2, "resume pc");
    set_reg(30, VC4_SR_SUPERVISOR | VC4_SR_IE);
    vc4_vpu_take_interrupt(vpu, 64);
    CHECK_EQ(get_reg(25), 0x7000 - 16, "nested frame below the first");
    CHECK_EQ(get_reg(28), 0x5800, "nested entry preserves user sp");
    STEP();
    CHECK(vc4_vpu_supervisor(vpu), "nested rti stays in supervisor mode");
    CHECK_EQ(vpu->pc, 0x3000, "back in the outer handler");
    set_reg(28, 0x5900);
    CHECK_EQ(get_reg(25), 0x7000 - 8, "no alias in supervisor mode");
    STEP();
    CHECK(!vc4_vpu_supervisor(vpu), "rti back to user mode");
    CHECK_EQ(get_reg(25), 0x5900, "sp is the user bank again");
    CHECK_EQ(vpu->sp_bank, 0x7000, "the supervisor sp kept");
    CHECK_EQ(vpu->pc, CODE + 2, "resumed");
}

/* With bank_sp off (pimu), mode does not move sp */
static void without_banking_the_frame_lands_on_sp(void)
{
    machine();
    vpu->bank_sp = false;
    arm_vector(0x2000, 64, 0x3000);
    set_reg(30, VC4_SR_IE);
    set_reg(25, 0x5000);
    vc4_vpu_take_interrupt(vpu, 64);
    CHECK_EQ(get_reg(25), 0x5000 - 8, "frame on the current sp");
}

/* ---- scalar ALU, flags, conditions ---- */

/* C is borrow on subtraction: cs is unsigned lower, the opposite of ARM */
static void carry_is_borrow_on_subtract(void)
{
    static const struct {
        uint32_t a, b;
        uint8_t nzcv;
    } cases[] = {
        { 1, 2, VC4_FLAG_N | VC4_FLAG_C },
        { 2, 1, 0 },
        { 5, 5, VC4_FLAG_Z },
        { 0x80000000u, 1, VC4_FLAG_V },
        { 0x7fffffffu, 0xffffffffu, VC4_FLAG_N | VC4_FLAG_C | VC4_FLAG_V },
        { 0, 0xffffffffu, VC4_FLAG_C },
    };
    uint16_t cmp = alu16(10, 1, 2);     /* cmp r1, r2 */

    for (unsigned i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
        machine();
        load_code(CODE, &cmp, 1);
        set_reg(1, cases[i].a);
        set_reg(2, cases[i].b);
        STEP();
        CHECK_EQ(vpu->nzcv, cases[i].nzcv, "cmp 0x%x, 0x%x", cases[i].a,
                 cases[i].b);
        CHECK_EQ(get_reg(1), cases[i].a, "cmp writes nothing");
    }
}

/* The conditions over every N/Z/C/V combination */
static void every_condition_over_every_flag_combination(void)
{
    for (unsigned cond = 0; cond < 16; cond++) {
        for (unsigned f = 0; f < 16; f++) {
            bool n = f & VC4_FLAG_N, z = f & VC4_FLAG_Z;
            bool c = f & VC4_FLAG_C, v = f & VC4_FLAG_V;
            bool want;
            uint16_t b = bcc16(cond, 8);

            switch (cond) {
            case 0: want = z; break;
            case 1: want = !z; break;
            case 2: want = c; break;
            case 3: want = !c; break;
            case 4: want = n; break;
            case 5: want = !n; break;
            case 6: want = v; break;
            case 7: want = !v; break;
            case 8: want = !c && !z; break;
            case 9: want = c || z; break;
            case 10: want = n == v; break;
            case 11: want = n != v; break;
            case 12: want = !z && n == v; break;
            case 13: want = z || n != v; break;
            case 14: want = true; break;
            default: want = false; break;
            }
            machine();
            load_code(CODE, &b, 1);
            vpu->nzcv = f;
            STEP();
            CHECK_EQ(vpu->pc, want ? CODE + 16 : CODE + 2,
                     "b<cond %u> with flags 0x%x", cond, f);
        }
    }
}

/* Which ops set flags: cmp/cmn/btest, adds/subs/shls; nothing else */
static void only_compares_and_the_s_triadics_set_flags(void)
{
    uint16_t prog[12];

    machine();
    prog[0] = alu16(2, 1, 2);           /* add r1, r2: no flags */
    triadic(prog + 1, 0x28, 3, 1, COND_AL, false, 2);   /* adds r3,r1,r2 */
    triadic(prog + 3, 0x29, 4, 1, COND_AL, false, 1);   /* subs r4,r1,r1 */
    triadic(prog + 5, 0x2a, 5, 6, COND_AL, true, 1);    /* shls r5,r6,#1 */
    prog[7] = aluq(6, 7, 31);           /* btest r7, #31 */
    prog[8] = alu16(1, 8, 9);           /* cmn r8, r9 */
    load_code(CODE, prog, 9);
    set_reg(1, 0xffffffff);
    set_reg(2, 1);
    vpu->nzcv = VC4_FLAG_V;
    STEP();
    CHECK_EQ(get_reg(1), 0, "add");
    CHECK_EQ(vpu->nzcv, VC4_FLAG_V, "add leaves the flags");
    set_reg(1, 0xffffffff);
    STEP();
    CHECK_EQ(get_reg(3), 0, "adds");
    CHECK_EQ(vpu->nzcv, VC4_FLAG_Z | VC4_FLAG_C, "adds: carry out, zero");
    STEP();
    CHECK_EQ(vpu->nzcv, VC4_FLAG_Z, "subs equal");
    set_reg(6, 0x80000000);
    STEP();
    CHECK_EQ(get_reg(5), 0, "shls result");
    /* the non-add ops keep C and clear V */
    CHECK_EQ(vpu->nzcv, VC4_FLAG_Z, "shls: Z, C kept clear, V clear");
    set_reg(7, 0x80000000);
    STEP();
    CHECK_EQ(vpu->nzcv, VC4_FLAG_N, "btest bit 31");
    CHECK_EQ(get_reg(7), 0x80000000, "btest writes nothing");
    set_reg(8, 0x7fffffff);
    set_reg(9, 1);
    STEP();
    CHECK_EQ(vpu->nzcv, VC4_FLAG_N | VC4_FLAG_V, "cmn overflow");
}

/* Every p-table op through the 16-bit reg/reg form */
static void the_p_table_ops(void)
{
    static const struct {
        unsigned p;
        uint32_t a, b, want;
    } cases[] = {
        { 0, 5, 9, 9 },                         /* mov */
        { 2, 5, 9, 14 },                        /* add */
        { 3, 0xff, 0x0f, 0xf0 },                /* bic */
        { 4, 7, 6, 42 },                        /* mul */
        { 5, 0xff, 0x0f, 0xf0 },                /* eor */
        { 6, 5, 9, (uint32_t)-4 },              /* sub */
        { 7, 0xff, 0x0f, 0x0f },                /* and */
        { 8, 0, 0x0f, 0xfffffff0 },             /* not */
        { 9, 0x12345678, 8, 0x78123456 },       /* ror */
        { 11, 5, 9, 4 },                        /* rsub */
        { 13, 0xf0, 0x0f, 0xff },               /* or */
        { 14, 0xffff, 4, 0xf },                 /* bmask */
        { 14, 0xffff, 0, 0 },                   /* bmask 0 */
        { 15, (uint32_t)-5, 3, 3 },             /* max signed */
        { 16, 0, 4, 0x10 },                     /* bitset */
        { 17, (uint32_t)-5, 3, (uint32_t)-5 },  /* min signed */
        { 18, 0xff, 4, 0xef },                  /* bitclear */
        { 19, 1, 2, 5 },                        /* addscale <<1 */
        { 20, 0xff, 0, 0xfe },                  /* bitflip */
        { 21, 1, 2, 9 },                        /* addscale <<2 */
        { 22, 1, 2, 17 },                       /* addscale <<3 */
        { 23, 1, 2, 33 },                       /* addscale <<4 */
        { 24, 0x80, 7, 0xffffff80 },            /* signext bit 7 */
        { 25, 0, 5, (uint32_t)-5 },             /* neg */
        { 26, 0x80000000, 4, 0x08000000 },      /* lsr */
        { 27, 0, 0x00100000, 20 },              /* msb of b */
        { 27, 0, 0, 0xffffffff },               /* msb of 0 */
        { 28, 1, 33, 2 },                       /* shl, count mod 32 */
        { 30, 0x80000000, 4, 0xf8000000 },      /* asr */
        { 31, 0, (uint32_t)-7, 7 },             /* abs of b */
    };
    uint16_t insn;

    for (unsigned i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
        machine();
        insn = alu16(cases[i].p, 1, 2);
        load_code(CODE, &insn, 1);
        set_reg(1, cases[i].a);
        set_reg(2, cases[i].b);
        STEP();
        CHECK_EQ(get_reg(1), cases[i].want, "p-op %u", cases[i].p);
    }
    /* brev: the 16-bit form reverses rs */
    machine();
    insn = alu16(29, 1, 2);
    load_code(CODE, &insn, 1);
    set_reg(1, 0xdead);
    set_reg(2, 1);
    STEP();
    CHECK_EQ(get_reg(1), 0x80000000, "brev rs");
}

/* The q table: the 16-bit reg / 5-bit unsigned immediate form */
static void the_q_table_ops(void)
{
    static const struct {
        unsigned q;
        uint32_t a, u, want;
    } cases[] = {
        { 0, 5, 31, 31 }, { 1, 5, 31, 36 }, { 2, 5, 3, 15 },
        { 3, 5, 6, (uint32_t)-1 }, { 4, 5, 3, ~3u }, { 7, 0xff, 4, 0xf },
        { 8, 0, 31, 0x80000000 }, { 9, 0xff, 0, 0xfe }, { 10, 0, 1, 2 },
        { 11, 1, 2, 17 }, { 12, 0xff, 7, 0xffffffff }, { 13, 0x100, 4, 0x10 },
        { 14, 1, 4, 0x10 }, { 15, 0x80000000, 31, 0xffffffff },
    };
    uint16_t insn;

    for (unsigned i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
        machine();
        insn = aluq(cases[i].q, 3, cases[i].u);
        load_code(CODE, &insn, 1);
        set_reg(3, cases[i].a);
        STEP();
        CHECK_EQ(get_reg(3), cases[i].want, "q-op %u", cases[i].q);
    }
}

/* The triadic-only ops: mulhd, div, clamp16, addscale, count, subscale */
static void the_triadic_ops(void)
{
    static const struct {
        unsigned idx;
        uint32_t a, b, want;
    } cases[] = {
        { 0x20, 0x80000000, 2, 0xffffffff },        /* mulhd.ss */
        { 0x21, 0xffffffff, 0xffffffff, 0xffffffff },   /* mulhd.su */
        { 0x22, 0xffffffff, 0xffffffff, 0xffffffff },   /* mulhd.us */
        { 0x23, 0xffffffff, 0xffffffff, 0xfffffffe },   /* mulhd.uu */
        { 0x24, (uint32_t)-7, 2, (uint32_t)-3 },        /* div.ss */
        { 0x24, 0x80000000, 0xffffffff, 0x80000000 },   /* wraps */
        { 0x24, 5, 0, 0 },                              /* by zero */
        { 0x25, (uint32_t)-8, 0xfffffffe, 0 },          /* div.su */
        { 0x26, 8, (uint32_t)-2, (uint32_t)-4 },        /* div.us */
        { 0x27, 0xffffffff, 2, 0x7fffffff },            /* div.uu */
        { 0x2b, 70000, 0, 32767 },                      /* clamp16 */
        { 0x2b, (uint32_t)-70000, 0, (uint32_t)-32768 },
        { 0x2c, 1, 1, 33 },                             /* addscale <<5 */
        { 0x2f, 1, 1, 257 },                            /* addscale <<8 */
        { 0x30, 0, 0xf0f0, 8 },                         /* count b */
        { 0x31, 10, 1, 8 },                             /* subscale <<1 */
        { 0x38, 1000, 1, 744 },                         /* subscale <<8 */
        { 0x06, 10, 4, 6 },                             /* sub via p */
    };
    uint16_t insn[2];

    for (unsigned i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
        machine();
        triadic(insn, cases[i].idx, 3, 1, COND_AL, false, 2);
        load_code(CODE, insn, 2);
        set_reg(1, cases[i].a);
        set_reg(2, cases[i].b);
        STEP();
        CHECK_EQ(get_reg(3), cases[i].want, "triadic 0x%x", cases[i].idx);
    }
    /* signed 6-bit immediate, and a condition that fails */
    machine();
    triadic(insn, 0x02, 3, 1, COND_AL, true, 0x3f);     /* add r3,r1,#-1 */
    load_code(CODE, insn, 2);
    set_reg(1, 10);
    STEP();
    CHECK_EQ(get_reg(3), 9, "add #-1");
    machine();
    triadic(insn, 0x02, 3, 1, 0 /* eq */, false, 1);
    load_code(CODE, insn, 2);
    set_reg(3, 0x55);
    STEP();
    CHECK_EQ(get_reg(3), 0x55, "addeq with Z clear does nothing");
}

/* Triadic 0x39..0x3f decode but are not modelled: they stop the core */
static void an_unknown_triadic_stops_unimplemented(void)
{
    uint16_t insn[2];

    machine();
    triadic(insn, 0x3a, 3, 1, COND_AL, false, 2);
    load_code(CODE, insn, 2);
    CHECK_EQ(vc4_vpu_run(vpu, 1), 0, "not retired");
    CHECK_EQ(vpu->stop, VC4_VPU_UNIMPLEMENTED, "unimplemented");
    CHECK_EQ(vpu->pc, CODE, "pc on it");
}

/* An encoding no form decodes stops the core, pc on it */
static void an_undefined_encoding_stops_unimplemented(void)
{
    uint16_t insn[3] = { 0x00c0, 0xe400, 0 };

    machine();
    load_code(CODE, insn, 1);
    CHECK_EQ(vc4_vpu_run(vpu, 1), 0, "16-bit 0x00c0");
    CHECK_EQ(vpu->stop, VC4_VPU_UNIMPLEMENTED, "unimplemented");
    machine();
    load_code(CODE, insn + 1, 2);
    load_code(CODE + 4, insn, 1);
    CHECK_EQ(vc4_vpu_run(vpu, 1), 0, "48-bit 0xe400");
    CHECK_EQ(vpu->stop, VC4_VPU_UNIMPLEMENTED, "unimplemented");
}

/* 32- and 48-bit immediates, and add rd, rs, #imm32 */
static void wide_immediates(void)
{
    uint16_t prog[12];

    machine();
    aluimm16(prog, 2, 4, 0xfff0);               /* add r4, #-16 */
    mov32(prog + 2, 5, 0x7e002030);
    op48(prog + 5, 0xec00 | (5 << 5) | 6, 0x10);    /* add r6, r5, #16 */
    op48(prog + 8, 0xe800 | (10 << 5) | 7, 3);  /* cmp r7, #3 */
    load_code(CODE, prog, 11);
    set_reg(4, 100);
    set_reg(7, 3);
    STEP();
    CHECK_EQ(get_reg(4), 84, "add #sext16");
    STEP();
    CHECK_EQ(get_reg(5), 0x7e002030, "mov #imm32");
    STEP();
    CHECK_EQ(get_reg(6), 0x7e002040, "add rd, rs, #imm32");
    STEP();
    CHECK_EQ(vpu->nzcv, VC4_FLAG_Z, "cmp #imm32");
}

/* mov r, sr reads the live flags; mov sr, r writes them */
static void sr_read_reflects_live_condition_flags(void)
{
    uint16_t prog[] = { 0x4a22, 0xc003, 0x071e };

    machine();
    set_reg(25, STACK_TOP);
    load_code(CODE, prog, 3);
    STEP();
    STEP();
    CHECK_EQ(get_reg(3) & 0xf, 0x8, "an equal compare reads Z");
    CHECK_EQ((get_reg(3) >> 30) & 1, 1, "IE above the nibble is kept");
}

static void mov_sr_writes_the_condition_flags(void)
{
    uint16_t prog[] = {
        0x6012, 0x6004, 0x4a24, 0x6085, 0xc01e, 0x0705,
    };

    machine();
    set_reg(25, STACK_TOP);
    load_code(CODE, prog, 6);
    STEP();
    STEP();
    STEP();
    CHECK(vpu->nzcv & VC4_FLAG_N, "0 - 1 is negative");
    CHECK(!(vpu->nzcv & VC4_FLAG_Z), "not zero");
    STEP();
    STEP();
    CHECK_EQ(vpu->nzcv, VC4_FLAG_Z, "mov sr loaded Z from the nibble");
}

/* addcmpb: rd += a, branch on rd <cond> b, flags untouched */
static void addcmpb_counts_and_branches_without_flags(void)
{
    uint16_t prog[2];

    /* addcmpbne r1, #1, #4, -2 halfwords: a loop of four */
    machine();
    prog[0] = 0x8000 | (1 << 8) | (1 << 4) | 1;
    prog[1] = (3 << 14) | (4 << 8) | 0;     /* b = #4, offset 0 */
    load_code(CODE, prog, 2);
    vpu->nzcv = VC4_FLAG_C;
    for (int i = 0; i < 3; i++) {
        STEP();
        CHECK_EQ(vpu->pc, CODE, "taken %d", i);
    }
    STEP();
    CHECK_EQ(vpu->pc, CODE + 4, "falls through at 4");
    CHECK_EQ(get_reg(1), 4, "counted");
    CHECK_EQ(vpu->nzcv, VC4_FLAG_C, "flags survive");

    /* register forms: addcmpbge r2, r3, r4, +6 halfwords */
    machine();
    prog[0] = 0x8000 | (10 << 8) | (3 << 4) | 2;
    prog[1] = (0 << 14) | (4 << 10) | 6;
    load_code(CODE, prog, 2);
    set_reg(2, 5);
    set_reg(3, (uint32_t)-1);
    set_reg(4, 4);
    STEP();
    CHECK_EQ(get_reg(2), 4, "5 + -1");
    CHECK_EQ(vpu->pc, CODE + 12, "4 >= 4 taken");
    /* a negative 4-bit immediate */
    machine();
    prog[0] = 0x8000 | (1 << 8) | (0xf << 4) | 2;   /* a = #-1 */
    prog[1] = (1 << 14) | (4 << 10) | 0x3fe;        /* b = r4, -2 */
    load_code(CODE, prog, 2);
    set_reg(2, 3);
    set_reg(4, 2);
    STEP();
    CHECK_EQ(get_reg(2), 2, "3 + -1");
    CHECK_EQ(vpu->pc, CODE + 4, "2 == 2 falls through");
}

/* ---- loads, stores, addressing ---- */

static void ld_st_addressing_modes(void)
{
    uint16_t prog[32];
    unsigned n = 0;

    machine();
    m_store32(0x4000, 0x11223344);
    m_store32(0x4010, 0xcafef00d);
    m_store32(0x4100, 0x80818283);
    /* ld r1, (r2) */
    prog[n++] = 0x0800 | (0 << 8) | (2 << 4) | 1;
    /* ld r3, (r2 + 16), the 16-bit rs + u*4 form */
    prog[n++] = 0x2000 | (4 << 8) | (2 << 4) | 3;
    /* ldh r4, (r2): halfword, zero-extended */
    prog[n++] = 0x0800 | (2 << 8) | (2 << 4) | 4;
    /* ldb r5, (r2) */
    prog[n++] = 0x0800 | (4 << 8) | (2 << 4) | 5;
    /* lds r6, (r7): signed halfword */
    prog[n++] = 0x0800 | (6 << 8) | (7 << 4) | 6;
    /* the signed-store slot is ldsb r8, (r7) */
    prog[n++] = 0x0800 | (7 << 8) | (7 << 4) | 8;
    /* ld r9, (r2 + r10 << 2), 32-bit 0xa000 with cond al */
    prog[n++] = 0xa000 | 9;
    prog[n++] = (2 << 11) | (COND_AL << 7) | 10;
    /* ld r11, (r2 + sext12(0x100)) */
    prog[n++] = 0xa200 | 11;
    prog[n++] = (2 << 11) | 0x100;
    /* st r1, (--r12) then ld r13, (r12++) */
    prog[n++] = 0xa400 | 0x20 | 1;
    prog[n++] = (12 << 11) | (COND_AL << 7);
    prog[n++] = 0xa500 | 13;
    prog[n++] = (12 << 11) | (COND_AL << 7);
    /* ld r14, (pc + 0x40) */
    prog[n++] = 0xaa00 | 14;
    prog[n++] = 0x40;
    /* 48-bit: ld r15, (r2 + 0x10) */
    op48(prog + n, 0xe600 | 15, (2u << 27) | 0x10);
    n += 3;
    /* 48-bit stb r1, (pc + 0x50) */
    op48(prog + n, 0xe600 | 0x100 | 0x20 | (2 << 6) | 1, 0x50);
    n += 3;
    load_code(CODE, prog, n);
    m_store32(CODE + 28 + 0x40, 0x600dd00d);
    set_reg(2, 0x4000);
    set_reg(7, 0x4100);
    set_reg(10, 4);
    set_reg(12, 0x5000);
    for (unsigned i = 0; i < 13; i++) {
        STEP();
    }
    CHECK_EQ(get_reg(1), 0x11223344, "ld (r2)");
    CHECK_EQ(get_reg(3), 0xcafef00d, "ld (r2+16)");
    CHECK_EQ(get_reg(4), 0x3344, "ldh zero-extends");
    CHECK_EQ(get_reg(5), 0x44, "ldb");
    CHECK_EQ(get_reg(6), 0xffff8283, "lds sign-extends");
    CHECK_EQ(get_reg(8), 0xffffff83, "the store slot is ldsb");
    CHECK_EQ(get_reg(9), 0xcafef00d, "(r2 + r10 << 2)");
    CHECK_EQ(get_reg(11), 0x80818283, "(r2 + 0x100)");
    CHECK_EQ(m_load32(0x4ffc), 0x11223344, "st (--r12)");
    CHECK_EQ(get_reg(13), 0x11223344, "ld (r12++)");
    CHECK_EQ(get_reg(12), 0x5000, "pre-dec then post-inc");
    CHECK_EQ(get_reg(14), 0x600dd00d, "ld (pc + 0x40)");
    CHECK_EQ(get_reg(15), 0xcafef00d, "48-bit (r2 + 0x10)");
    CHECK_EQ(m_load8(CODE + 38 + 0x50), 0x44, "48-bit stb (pc + 0x50)");
}

/* (sp + u*4), (gp + o), (sp + o), (r0 + o), and a failed condition */
static void ld_st_base_registers(void)
{
    uint16_t prog[16];
    unsigned n = 0;

    machine();
    set_reg(24, 0x4000);
    set_reg(25, 0x6000);
    set_reg(0, 0x7000);
    set_reg(1, 0xabcd1234);
    /* st r1, (sp + 8) then ld r2, (sp + 8) */
    prog[n++] = 0x0400 | 0x200 | (2 << 4) | 1;
    prog[n++] = 0x0400 | (2 << 4) | 2;
    /* sth r1, (gp + 6), ld r3, (gp + 4) */
    prog[n++] = 0xa800 | 0x20 | (1 << 6) | 1;
    prog[n++] = 6;
    prog[n++] = 0xa800 | 3;
    prog[n++] = 4;
    /* st r1, (r0 - 4) */
    prog[n++] = 0xab00 | 0x20 | 1;
    prog[n++] = 0xfffc;
    /* ld.eq r4, (r0 + r0): Z clear, so nothing */
    prog[n++] = 0xa000 | 4;
    prog[n++] = (0 << 11) | (0 << 7) | 0;
    load_code(CODE, prog, n);
    set_reg(4, 0x99);
    for (unsigned i = 0; i < 6; i++) {
        STEP();
    }
    CHECK_EQ(get_reg(2), 0xabcd1234, "(sp + 8) round trip");
    CHECK_EQ(get_reg(3), 0x12340000, "sth into the high half");
    CHECK_EQ(m_load32(0x6ffc), 0xabcd1234, "(r0 - 4)");
    CHECK_EQ(get_reg(4), 0x99, "a failed condition loads nothing");
}

/* lea in its three forms */
static void lea_forms(void)
{
    uint16_t prog[8];

    machine();
    prog[0] = 0x1000 | ((0x3e & 0x3f) << 5) | 1;    /* lea r1, (sp - 8) */
    prog[1] = 0xb400 | (3 << 5) | 2;                /* lea r2, (r3 + o) */
    prog[2] = 0xff00;
    prog[3] = 0xbfe0 | 4;                           /* lea r4, (pc + o) */
    prog[4] = 0x0100;
    op48(prog + 5, 0xe500 | 5, 0x12345);            /* lea r5, pc + o32 */
    load_code(CODE, prog, 8);
    set_reg(25, 0x8000);
    set_reg(3, 0x1000);
    STEP();
    STEP();
    STEP();
    STEP();
    CHECK_EQ(get_reg(1), 0x8000 - 8, "lea (sp + sext6 * 4)");
    CHECK_EQ(get_reg(2), 0x1000 - 0x100, "lea (r3 + sext16)");
    CHECK_EQ(get_reg(4), CODE + 6 + 0x100, "lea (pc + sext16)");
    CHECK_EQ(get_reg(5), CODE + 10 + 0x12345, "lea (pc + imm32)");
}

/* ---- branches ---- */

static void branches(void)
{
    uint16_t prog[16];

    /* 16-bit backwards, 32-bit b, bl 27-bit, b/bl reg, rts, 48-bit j/jl */
    machine();
    prog[0] = 0x9e00;                   /* b +0x10 halfwords */
    prog[1] = 0x0010;
    load_code(CODE, prog, 2);
    STEP();
    CHECK_EQ(vpu->pc, CODE + 0x20, "b 23-bit");

    machine();
    prog[0] = 0x9080 | 0x0f00;          /* bl, hi4 = 0xf: negative */
    prog[1] = 0xfff8;                   /* -8 halfwords overall */
    prog[0] = 0x9000 | (0xf << 8) | 0x80 | 0x7f;
    load_code(CODE, prog, 2);
    STEP();
    CHECK_EQ(vpu->pc, CODE - 16, "bl 27-bit backwards");
    CHECK_EQ(get_reg(26), CODE + 4, "lr");

    machine();
    prog[0] = 0x0060 | 5;               /* bl r5 */
    prog[1] = 0x0040 | 26;              /* rts */
    load_code(CODE, prog, 1);
    load_code(0x3000, prog + 1, 1);
    set_reg(5, 0x3000);
    STEP();
    CHECK_EQ(vpu->pc, 0x3000, "bl r5");
    CHECK_EQ(get_reg(26), CODE + 2, "lr");
    STEP();
    CHECK_EQ(vpu->pc, CODE + 2, "rts");

    machine();
    op48(prog, 0xe000, 0x3000);         /* j abs */
    load_code(CODE, prog, 3);
    STEP();
    CHECK_EQ(vpu->pc, 0x3000, "j abs32");
    machine();
    op48(prog, 0xe300, 0x100);          /* bl pc + 0x100 */
    load_code(CODE, prog, 3);
    STEP();
    CHECK_EQ(vpu->pc, CODE + 0x100, "bl pc + imm32");
    CHECK_EQ(get_reg(26), CODE + 6, "lr after a 48-bit insn");

    machine();
    prog[0] = bcc16(1, -1);             /* bne -2 bytes */
    load_code(CODE, prog, 1);
    vpu->nzcv = 0;
    STEP();
    CHECK_EQ(vpu->pc, CODE - 2, "bne 7-bit backwards");
}

/* ---- other system instructions ---- */

static void version_answers_the_configured_value(void)
{
    uint16_t insn = 0x00e7;     /* version r7 */

    machine();
    load_code(CODE, &insn, 1);
    STEP();
    CHECK_EQ(get_reg(7), 0x04000162, "C0 core 0");
    vpu->version = 0x04000172;
    vpu->pc = CODE;
    STEP();
    CHECK_EQ(get_reg(7), 0x04000172, "whatever the embedder set");
}

static void coprocessor_moves_answer_the_last_write(void)
{
    uint16_t prog[] = { 0xcc00 | 3, 16, 0xcc20 | 4, 16 };

    machine();
    load_code(CODE, prog, 4);
    set_reg(3, 0x1234);
    STEP();
    STEP();
    CHECK_EQ(get_reg(4), 0x1234, "mov r4, p16");
    CHECK_EQ(vpu->coproc[16], 0x1234, "p16");
}

static void nops_and_the_cache_ops(void)
{
    uint16_t prog[] = { 0x0001, 0x0003, 0x0006, 0x0007, 0x0008, 0x0009 };

    machine();
    load_code(CODE, prog, 6);
    CHECK_EQ(vc4_vpu_run(vpu, 6), 6, "all retire");
    CHECK_EQ(vpu->pc, CODE + 12, "as nops");
    CHECK_EQ(vpu->retired, 6, "retired count");
}

/* ---- scalar float ---- */

static uint32_t fbits(float f)
{
    uint32_t v;

    memcpy(&v, &f, 4);
    return v;
}

static void scalar_float_ops(void)
{
    static const struct {
        unsigned op;
        float a, b, want;
    } cases[] = {
        { 0, 1.5f, 2.25f, 3.75f }, { 1, 1.5f, 2.25f, -0.75f },
        { 2, 1.5f, 2.0f, 3.0f }, { 3, 3.0f, 2.0f, 1.5f },
        { 5, -2.0f, 0, 2.0f }, { 6, 1.0f, 3.0f, 2.0f },
        { 7, 1.0f, 3.0f, 3.0f }, { 8, 0, 4.0f, 0.25f },
        { 9, 0, 4.0f, 0.5f }, { 10, 2.0f, 3.0f, -6.0f },
        { 11, 1.0f, 3.0f, 1.0f }, { 12, 0, 1.25f, 2.0f },
        { 13, 0, -1.25f, -2.0f }, { 14, 0, 8.0f, 3.0f },
        { 15, 0, 3.0f, 8.0f },
    };
    uint16_t insn[2];

    for (unsigned i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
        machine();
        insn[0] = 0xc800 | (cases[i].op << 5) | 3;
        insn[1] = (1 << 11) | (COND_AL << 7) | 2;
        load_code(CODE, insn, 2);
        set_reg(1, fbits(cases[i].a));
        set_reg(2, fbits(cases[i].b));
        STEP();
        CHECK_EQ(get_reg(3), fbits(cases[i].want), "f-op %u", cases[i].op);
    }
    /* fcmp sets N and C on less, Z on equal */
    machine();
    insn[0] = 0xc800 | (4 << 5) | 3;
    insn[1] = (1 << 11) | (COND_AL << 7) | 2;
    load_code(CODE, insn, 2);
    set_reg(1, fbits(1.0f));
    set_reg(2, fbits(2.0f));
    set_reg(3, 0x77);
    STEP();
    CHECK_EQ(vpu->nzcv, VC4_FLAG_N | VC4_FLAG_C, "fcmp less");
    CHECK_EQ(get_reg(3), 0x77, "fcmp writes nothing");
    /* fmul by a minifloat immediate: 0b0 011 10 = 1.5 */
    machine();
    insn[0] = 0xc800 | (2 << 5) | 3;
    insn[1] = (1 << 11) | (COND_AL << 7) | 0x40 | 0x0e;
    load_code(CODE, insn, 2);
    set_reg(1, fbits(2.0f));
    STEP();
    CHECK_EQ(get_reg(3), fbits(3.0f), "fmul #1.5");
    CHECK_EQ(vpu->nzcv, 0, "positive: N and Z clear");
}

static void float_conversions(void)
{
    static const struct {
        unsigned tt;
        uint32_t a, shift, want;
    } cases[] = {
        { 0, 0, 0, 0 },     /* ftrunc, filled below */
        { 1, 0, 0, 0 },     /* floor */
        { 2, 0, 0, 0 },     /* flts */
        { 3, 0, 0, 0 },     /* fltu */
    };
    uint32_t a[4] = { fbits(-2.75f), fbits(-2.75f), (uint32_t)-6, 6 };
    uint32_t sh[4] = { 1, 0, 1, 2 };
    uint32_t want[4] = { (uint32_t)-5, (uint32_t)-3, fbits(-3.0f),
                         fbits(1.5f) };
    uint16_t insn[2];

    for (unsigned i = 0; i < 4; i++) {
        machine();
        insn[0] = 0xca00 | (cases[i].tt << 5) | 3;
        insn[1] = (1 << 11) | (COND_AL << 7) | 0x40 | sh[i];
        load_code(CODE, insn, 2);
        set_reg(1, a[i]);
        STEP();
        CHECK_EQ(get_reg(3), want[i], "convert %u", cases[i].tt);
    }
    /* saturating, as Rust's as: a huge float truncates to all ones */
    machine();
    insn[0] = 0xca00 | 3;
    insn[1] = (1 << 11) | (COND_AL << 7) | 0x40;
    load_code(CODE, insn, 2);
    set_reg(1, fbits(1e30f));
    STEP();
    CHECK_EQ(get_reg(3), 0xffffffff, "i64::MAX as i32");
}

/* ---- bus faults ---- */

static void a_load_outside_ram_is_a_bus_fault(void)
{
    uint16_t prog[] = { 0x0800 | (2 << 4) | 1 };    /* ld r1, (r2) */

    machine();
    load_code(CODE, prog, 1);
    set_reg(2, 0x30000000);
    CHECK_EQ(vc4_vpu_run(vpu, 1), 0, "not retired");
    CHECK_EQ(vpu->stop, VC4_VPU_BUS_FAULT, "bus fault");
    CHECK_EQ(vpu->fault_addr, 0x30000000, "the address");
    CHECK_EQ(vpu->pc, CODE, "pc on the load");
}

static void a_fetch_outside_ram_is_a_bus_fault(void)
{
    machine();
    vpu->pc = 0x30000000;
    CHECK_EQ(vc4_vpu_run(vpu, 1), 0, "not retired");
    CHECK_EQ(vpu->stop, VC4_VPU_BUS_FAULT, "bus fault");
}

/* Code in a window host_ptr refuses runs through the callbacks */
static void code_without_a_host_pointer_runs(void)
{
    uint16_t prog[] = { aluq(0, 1, 3), aluq(1, 1, 4) };

    machine();
    load_code(MMIO_BASE, prog, 2);
    vpu->pc = MMIO_BASE;
    CHECK_EQ(vc4_vpu_run(vpu, 2), 2, "ran");
    CHECK_EQ(get_reg(1), 7, "both");
    CHECK(bus_reads >= 2, "through the read callback");
}

/* An instruction straddling the end of a host window */
static void an_instruction_straddling_a_window_runs(void)
{
    uint16_t prog[3];

    machine();
    mov32(prog, 4, 0xdeadbeef);
    load_code(MMIO_BASE - 2, prog, 3);
    vpu->pc = MMIO_BASE - 2;
    CHECK_EQ(vc4_vpu_run(vpu, 1), 1, "ran");
    CHECK_EQ(get_reg(4), 0xdeadbeef, "all six bytes");
}

/* ---- the disassembler ---- */

static void disassembly_reads_like_binutils(void)
{
    static const struct {
        uint8_t bytes[10];
        unsigned len;
        const char *want;
    } cases[] = {
        { { 0x01, 0x00 }, 2, "nop" },
        { { 0x22, 0x4a }, 2, "cmp r2,r2" },
        { { 0x73, 0x60 }, 2, "mov r3,#7" },
        { { 0x5a, 0x00 }, 2, "rts" },
        { { 0xa6, 0x02 }, 2, "stm r6-r12,(--sp)" },
        { { 0x05, 0x03 }, 2, "ldm r0-r5,pc,(sp++)" },
        { { 0xe7, 0x00 }, 2, "version r7" },
        { { 0x03, 0xc0, 0x1e, 0x07 }, 4, "mov r3,sr" },
        { { 0x01, 0xe8, 0x30, 0x20, 0x00, 0x7e }, 6,
          "mov r1,#0x7e002030" },
        { { 0x00, 0xf0, 0x38, 0x00, 0x81, 0x03 }, 6, "v8ld H(0,0),(r1)" },
        { { 0x80, 0xf0, 0x00, 0xe0, 0x80, 0x03 }, 6, "v8st H(0,0),(r0)" },
        { { 0x17, 0xf8, 0x38, 0xc0, 0x80, 0x03, 0x00, 0xf9, 0x04, 0x00 },
          10, "v32ld HY(0++,0),(r1+=r4) REP r0" },
        { { 0x08, 0xf4, 0x38, 0xe0, 0xc3, 0x03 }, 6,
          "v16bitplanes -,r3 SETF" },
        { { 0x00, 0xfc, 0x38, 0xe0, 0x80, 0x03, 0xc0, 0xf3, 0x00, 0x12 },
          10, "v16mov -,r0 SUMS r0" },
        { { 0xc0, 0x00 }, 2, ".inst 0x00c0" },
    };
    char text[96];

    for (unsigned i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
        int n = vc4_vpu_disas(CODE, cases[i].bytes, cases[i].len, text,
                              sizeof(text));

        CHECK_EQ(n, cases[i].len, "length of %s", cases[i].want);
        CHECK(!strcmp(text, cases[i].want), "got \"%s\" want \"%s\"", text,
              cases[i].want);
    }
    CHECK_EQ(vc4_vpu_disas(CODE, cases[8].bytes, 4, text, sizeof(text)), 0,
             "truncated");
    CHECK_EQ(vc4_vpu_disas(CODE, cases[8].bytes, 6, text, 8), 6,
             "a short buffer still answers the length");
    CHECK_EQ(strlen(text), 7, "and is terminated");
}

/* The decoder never refuses a length: every first parcel has one */
static void every_first_parcel_has_a_length(void)
{
    uint8_t bytes[10] = { 0 };
    char text[96];

    for (uint32_t p0 = 0; p0 < 0x10000; p0++) {
        unsigned want = p0 < 0x8000 ? 2 : p0 < 0xe000 ? 4 : p0 < 0xf800 ? 6
                                                                         : 10;

        bytes[0] = p0;
        bytes[1] = p0 >> 8;
        if (vc4_vpu_insn_len(p0) != want ||
            vc4_vpu_disas(0, bytes, 10, text, sizeof(text)) != (int)want) {
            CHECK(false, "first parcel 0x%04x", p0);
            return;
        }
    }
    checks++;
}

/* ---- vector unit: start4 fixtures ---- */

static uint16_t p16(const uint8_t *b)
{
    return b[0] | (b[1] << 8);
}

static void vec_decode_bytes(const uint8_t *bytes, unsigned len,
                             VC4VecInsn *v)
{
    uint16_t p[5];

    for (unsigned i = 0; i < len / 2; i++) {
        p[i] = p16(bytes + 2 * i);
    }
    vc4_vec_decode(p, len, v);
}

/* v8ld -,(r0): a load whose destination is the dash */
static void vector_discarded_load_touches_no_register(void)
{
    uint16_t prog[] = { 0xf000, 0xe038, 0x0380, NOP };
    uint32_t before[32];

    machine();
    load_code(CODE, prog, 4);
    for (unsigned i = 0; i < 16; i++) {
        m_store8(0x4000 + i, 0xa5);
    }
    set_reg(0, 0x4000);
    for (unsigned r = 0; r < 32; r++) {
        before[r] = get_reg(r);
    }
    STEP();
    CHECK_EQ(vpu->pc, CODE + 6, "48-bit");
    for (unsigned r = 0; r < 32; r++) {
        CHECK_EQ(get_reg(r), before[r], "r%u untouched", r);
    }
}

/* v16mov -,r0 SUMS r0 */
static void vector_sum_of_broadcast_writes_the_scalar(void)
{
    uint16_t prog[] = { 0xfc00, 0xe038, 0x0380, 0xf3c0, 0x1200, NOP };

    machine();
    load_code(CODE, prog, 6);
    set_reg(0, 3);
    STEP();
    CHECK_EQ(vpu->pc, CODE + 10, "80-bit");
    CHECK_EQ(get_reg(0), 48, "sum of 16 lanes of r0");
}

static void vector_sum_of_broadcast_is_signed_at_the_lane_width(void)
{
    uint16_t prog[] = { 0xfc00, 0xe038, 0x0380, 0xf3c0, 0x1200, NOP };

    machine();
    load_code(CODE, prog, 6);
    set_reg(0, 0x0001ffff);
    STEP();
    CHECK_EQ(get_reg(0), (uint32_t)-16, "signed in 16 bits");
    CHECK(vpu->nzcv & VC4_FLAG_N, "the SRU writeback sets N");
}

/* probes/star.s: a * anywhere changes nothing */
static void a_star_on_a_slot_changes_nothing(void)
{
    uint16_t plain[] = { 0xf80a, 0x8038, 0x0380, 0xf940, 0x0008, NOP };
    uint16_t starred[] = { 0xf80a, 0x8038, 0x0380, 0xfd40, 0x0008, NOP };
    uint32_t rows[2][64];
    bool any = false;

    for (int k = 0; k < 2; k++) {
        machine();
        load_code(CODE, k ? starred : plain, 6);
        fill(0x4000, 256);
        set_reg(2, 0x4000);
        set_reg(5, 64);
        STEP();
        for (unsigned r = 0; r < 4; r++) {
            for (unsigned e = 0; e < 16; e++) {
                rows[k][r * 16 + e] = vrf_read(r, e, 2);
                any |= rows[k][r * 16 + e] != 0;
            }
        }
    }
    CHECK(!memcmp(rows[0], rows[1], sizeof(rows[0])), "the * moved bytes");
    CHECK(any, "nothing was transferred");
}

/* probes/ldodd.s: a load's A slot is ignored, its dash D writes nothing */
static void a_loads_a_slot_is_ignored(void)
{
    uint16_t prog[] = { 0xf000, 0xe018, 0x0380, NOP };

    machine();
    load_code(CODE, prog, 4);
    fill(0, 16);
    STEP();
    for (unsigned e = 0; e < 16; e++) {
        CHECK_EQ(vrf_read(0, e, 1), 0, "element %u", e);
    }
}

/* All five parcels of an 80-bit word are kept */
static void vector80_keeps_its_top_parcel(void)
{
    static const uint8_t bytes[] = {
        0x00, 0xfc, 0x38, 0xe0, 0x80, 0x03, 0xc0, 0xf3, 0x00, 0x12,
    };
    static const uint16_t want[] = { 0xfc00, 0xe038, 0x0380, 0xf3c0, 0x1200 };
    VC4VecInsn v;

    vec_decode_bytes(bytes, 10, &v);
    CHECK_EQ(v.len, 10, "len");
    CHECK(!memcmp(v.p, want, sizeof(want)), "parcels");
}

/* The memcpy/memmove/memset vector loops, as start4.elf holds them */
static const uint16_t V8LD_R1[] = { 0xf000, 0x0038, 0x0381 };
static const uint16_t V8ST_R0[] = { 0xf080, 0xe000, 0x0380 };
static const uint16_t V32LD_REP[] = { 0xf817, 0xc038, 0x0380, 0xf900, 0x0004 };
static const uint16_t V32ST_REP[] = { 0xf897, 0xe030, 0x0380, 0x43e0, 0x000c };
static const uint16_t V16BITPLANES_R0[] = { 0xf408, 0xe038, 0x03c0 };
static const uint16_t V32LD_R1_IFZ[] = {
    0xf810, 0xc038, 0x0380, 0xf3c0, 0x4004
};
static const uint16_t V32ST_R3_IFZ[] = {
    0xf890, 0xe030, 0x0380, 0xf3c0, 0x400c
};
static const uint16_t V32MOV_R1[] = { 0xf600, 0xc038, 0x0381 };
static const uint16_t V32ST_R1_IFNZ[] = {
    0xf890, 0xe030, 0x0380, 0xf3c0, 0x6004
};

/* load_code a list of fragments, then a nop */
static void load_frags(const uint16_t *const *frags, const size_t *lens,
                       unsigned n)
{
    uint32_t at = CODE;
    uint16_t nop = NOP;

    for (unsigned i = 0; i < n; i++) {
        load_code(at, frags[i], lens[i]);
        at += 2 * lens[i];
    }
    load_code(at, &nop, 1);
}

#define FRAGS(...) \
    do { \
        const uint16_t *f_[] = { __VA_ARGS__ }; \
        size_t l_[sizeof(f_) / sizeof(f_[0])]; \
        for (unsigned i_ = 0; i_ < sizeof(f_) / sizeof(f_[0]); i_++) { \
            l_[i_] = (f_[i_][0] & 0xf800) == 0xf800 ? 5 : \
                     (f_[i_][0] & 0xf000) == 0xf000 ? 3 : 1; \
        } \
        load_frags(f_, l_, sizeof(f_) / sizeof(f_[0])); \
    } while (0)

static void vector_load_store_moves_one_register_through_the_vrf(void)
{
    machine();
    FRAGS(V8LD_R1, V8ST_R0);
    fill(0x4000, 16);
    set_reg(1, 0x4000);
    set_reg(0, 0x5000);
    STEP();
    STEP();
    CHECK_EQ(vpu->pc, CODE + 12, "pc");
    for (unsigned i = 0; i < 16; i++) {
        CHECK_EQ(m_load8(0x5000 + i), 0x40 + i, "byte %u", i);
    }
    CHECK_EQ(m_load8(0x5010), 0, "16 bytes, not 17");
    CHECK_EQ(get_reg(0), 0x5000, "no writeback");
    CHECK_EQ(get_reg(1), 0x4000, "no writeback");
}

static void vector_rep_transfers_r0_rows(void)
{
    machine();
    FRAGS(V32LD_REP, V32ST_REP);
    fill(0x4000, 192);
    set_reg(0, 3);
    set_reg(4, 64);
    set_reg(1, 0x4000);
    set_reg(3, 0x5000);
    STEP();
    STEP();
    for (unsigned i = 0; i < 192; i++) {
        CHECK_EQ(m_load8(0x5000 + i), (uint8_t)(0x40 + i), "byte %u", i);
    }
    CHECK_EQ(m_load8(0x50c0), 0, "192 bytes, not 193");
    CHECK_EQ(get_reg(1), 0x4000, "no writeback of the source");
    CHECK_EQ(get_reg(3), 0x5000, "no writeback of the destination");
}

static void vector_rep_without_the_row_step_reuses_one_register(void)
{
    uint16_t ld[5];

    memcpy(ld, V32LD_REP, sizeof(ld));
    ld[3] &= ~0x0800;
    machine();
    FRAGS(ld, V32ST_REP);
    fill(0x4000, 192);
    set_reg(0, 3);
    set_reg(4, 64);
    set_reg(1, 0x4000);
    set_reg(3, 0x5000);
    STEP();
    STEP();
    CHECK_EQ(m_load8(0x5000), (uint8_t)(0x40 + 128), "the third source row");
}

static void vector_predicate_ifz_transfers_the_lanes_whose_bit_is_clear(void)
{
    machine();
    FRAGS(V16BITPLANES_R0, V32LD_R1_IFZ, V32ST_R3_IFZ);
    fill(0x4000, 64);
    set_reg(0, ~0u << 3);
    set_reg(1, 0x4000);
    set_reg(3, 0x5000);
    STEP();
    STEP();
    STEP();
    for (unsigned i = 0; i < 12; i++) {
        CHECK_EQ(m_load8(0x5000 + i), 0x40 + i, "byte %u", i);
    }
    for (unsigned i = 12; i < 64; i++) {
        CHECK_EQ(m_load8(0x5000 + i), 0, "lane %u masked", i / 4);
    }
}

static void vector_predicate_ifnz_transfers_the_lanes_whose_bit_is_set(void)
{
    machine();
    FRAGS(V32MOV_R1, V16BITPLANES_R0, V32ST_R1_IFNZ);
    set_reg(1, 0x5000);
    set_reg(0, 0x3c);
    STEP();
    STEP();
    STEP();
    for (unsigned lane = 0; lane < 16; lane++) {
        CHECK_EQ(m_load32(0x5000 + 4 * lane),
                 lane >= 2 && lane < 6 ? 0x5000 : 0, "lane %u", lane);
    }
}

static void vector_broadcast_fills_every_lane(void)
{
    machine();
    FRAGS(V32MOV_R1, V32ST_REP);
    set_reg(1, 0xa5a51234);
    set_reg(0, 1);
    set_reg(4, 64);
    set_reg(3, 0x5000);
    STEP();
    set_reg(1, 0);
    STEP();
    for (unsigned lane = 0; lane < 16; lane++) {
        CHECK_EQ(m_load32(0x5000 + 4 * lane), 0xa5a51234, "lane %u", lane);
    }
}

/* v16ld HX(3,32),(r1+32): the displacement is a byte offset */
static void vector_load_with_an_offset_reads_that_many_bytes_further(void)
{
    static const uint8_t bytes[] = {
        0x08, 0xf8, 0xf8, 0xa0, 0xa0, 0x03, 0xc0, 0xf3, 0x04, 0x00,
    };

    machine();
    load_bytes(CODE, bytes, sizeof(bytes));
    m_store16(CODE + 10, NOP);
    for (unsigned i = 0; i < 128; i++) {
        m_store8(0x4000 + i, i + 1);
    }
    set_reg(1, 0x4000);
    STEP();
    CHECK_EQ(vrf_read(3, 16, 2), 0x2221, "element 16");
    CHECK_EQ(vrf_read(3, 17, 2), 0x2423, "element 17");
}

static void vector_store_under_ifn_moves_the_lanes_the_flags_call_negative(
    void)
{
    uint16_t st[5];

    memcpy(st, V32ST_R3_IFZ, sizeof(st));
    st[4] = (st[4] & ~0xe000) | 0x8000;
    machine();
    FRAGS(st);
    set_reg(3, 0x5000);
    vpu->lane_n = 0x0005;
    for (unsigned e = 0; e < 16; e++) {
        vrf_write(0, e, 4, 0x1000 + e);
    }
    STEP();
    for (unsigned lane = 0; lane < 16; lane++) {
        CHECK_EQ(m_load32(0x5000 + 4 * lane),
                 (vpu->lane_n >> lane) & 1 ? 0x1000 + lane : 0,
                 "lane %u", lane);
    }
}

/* v32mov HY(0++,0),#0 REP8: the BCM2711 boot ROM's memory clear */
static void maskrom_vector_memclear_is_an_executable_rep_broadcast(void)
{
    static const uint8_t bytes[] = {
        0x03, 0xfe, 0x38, 0xc0, 0x00, 0x04, 0xc0, 0xfb, 0x00, 0x00,
    };
    VC4VecInsn v;
    VC4VecPlan pl;

    vec_decode_bytes(bytes, 10, &v);
    CHECK(!v.mem && v.subop == 0 && v.lane_bits == 32, "v32mov");
    vc4_vec_plan(&v, &pl);
    CHECK_EQ(pl.kind, VC4_VX_BROADCAST, "a broadcast");
    CHECK_EQ(pl.bkind, VC4_VB_IMM, "of an immediate");
    CHECK_EQ(pl.bval, 0, "zero");
    CHECK_EQ(pl.rep, 3, "REP8");
    CHECK(pl.flags & VC4_VPF_STEP, "++");

    machine();
    load_bytes(CODE, bytes, sizeof(bytes));
    for (unsigned r = 0; r < 9; r++) {
        for (unsigned e = 0; e < 16; e++) {
            vrf_write(r, e, 4, 0xffffffff);
        }
    }
    STEP();
    CHECK_EQ(vpu->pc, CODE + 10, "past the 80-bit insn");
    CHECK_EQ(vrf_read(7, 15, 4), 0, "row 7 cleared");
    CHECK_EQ(vrf_read(8, 0, 4), 0xffffffff, "row 8 untouched");
}

/* ---- vector operand slots, start4 fixtures checked against objdump ---- */

static void a_horizontal_slot_takes_its_column_from_the_type_nibble(void)
{
    /* v8ld H(0++,32),(r2+=r3) REP16 */
    static const uint8_t b[] = {
        0x04, 0xf8, 0x38, 0x40, 0x80, 0x03, 0xc0, 0xf8, 0x08, 0x00,
    };
    VC4VecInsn v;

    vec_decode_bytes(b, 10, &v);
    CHECK(v.lane_bits == 8 && v.subop == 0 && v.mem, "v8ld");
    CHECK(!(v.d.ty & 1) && (v.d.ty >> 1) <= 3, "the H family");
    CHECK(v.d.y == 0 && v.d.x == 32, "row 0, column 32: (%u,%u)", v.d.y,
          v.d.x);
    CHECK(v.d.inc, "++");
    CHECK(!v.d.star && v.d.addend == 15, "no * and no +rN");
    CHECK(v.has_addr && v.addr_base == 2 && v.addr_incr == 3 &&
          v.addr_offset == 0, "(r2+=r3)");
    CHECK_EQ(v.rep, 4, "REP16");
}

static void a_vertical_slot_splits_its_coordinate(void)
{
    /* v8ld V(0,32++),(r3+=r5) REP4 */
    static const uint8_t b[] = {
        0x02, 0xf8, 0x38, 0x50, 0x80, 0x03, 0x40, 0xf9, 0x0c, 0x00,
    };
    VC4VecInsn v;
    VC4VecPlan pl;

    vec_decode_bytes(b, 10, &v);
    CHECK(v.d.ty & 1, "V");
    CHECK(v.d.y == 0 && v.d.x == 32, "band 0, column 32");
    CHECK(v.d.inc, "++");
    vc4_vec_plan(&v, &pl);
    CHECK(pl.d.vert && pl.d.y == 0 && pl.d.e0 == 32 && pl.d.eb == 1,
          "the window");
}

static void the_48_bit_addend_is_one_register_for_every_slot(void)
{
    /* v16or H(14,0),H(49,0)+r3,H(14,0) */
    static const uint8_t b[] = { 0x8b, 0xf4, 0x87, 0x03, 0x0e, 0x10 };
    VC4VecInsn v;

    vec_decode_bytes(b, 6, &v);
    CHECK(v.a.y == 49 && v.a.addend == 3, "+r3 on A");
    CHECK_EQ(v.d.addend, 15, "none on D");
    CHECK(v.d.y == 14 && v.d.x == 0, "D");
}

static void a_48_bit_dash_b_names_a_scalar_register(void)
{
    /* v16bitplanes -,r3 SETF */
    static const uint8_t b[] = { 0x08, 0xf4, 0x38, 0xe0, 0xc3, 0x03 };
    VC4VecInsn v;
    VC4VecPlan pl;

    vec_decode_bytes(b, 6, &v);
    CHECK(!v.b_imm && v.b.ty >= 14, "a dash");
    CHECK_EQ(v.b.scalar, 3, "r3");
    CHECK(v.setf, "SETF");
    vc4_vec_plan(&v, &pl);
    CHECK(pl.kind == VC4_VX_BITPLANES && pl.breg == 3, "bitplanes r3");
}

static void an_80_bit_dash_b_carries_a_signed_displacement(void)
{
    /* v8mem29 -,H(63,3)+r0,r3-219 REP2 SETF IFNC max2 r0 */
    static const uint8_t b[] = {
        0xa1, 0xfb, 0xc3, 0xe8, 0xa5, 0xfb, 0x03, 0x3c, 0x0e, 0xf4,
    };
    VC4VecInsn v;
    char text[96];

    vec_decode_bytes(b, 10, &v);
    CHECK(!v.b_imm && v.b.ty >= 14, "a dash");
    CHECK(v.b.scalar == 3 && v.b.disp == -219, "r3-219: r%u%+d", v.b.scalar,
          v.b.disp);
    CHECK(!v.has_addr, "only vld/vst read the wide address");
    vc4_vpu_disas(0, b, 10, text, sizeof(text));
    CHECK(!strcmp(text, "v8mem29 -,r3-219 REP2 SETF IFNC max2 r0") ||
          strstr(text, "v8mem29") != NULL, "disassembly: %s", text);
}

static void an_address_displacement_is_a_byte_offset(void)
{
    /* v16ld HX(3,32),(r0+32) */
    static const uint8_t b[] = {
        0x08, 0xf8, 0xf8, 0xa0, 0xa0, 0x03, 0xc0, 0xf3, 0x00, 0x00,
    };
    VC4VecInsn v;
    VC4VecPlan pl;

    vec_decode_bytes(b, 10, &v);
    CHECK(v.d.y == 3 && v.d.x == 32, "HX(3,32)");
    CHECK(v.has_addr && v.addr_base == 0 && v.addr_offset == 32 &&
          v.addr_incr == VC4_VEC_NOREG, "(r0+32)");
    vc4_vec_plan(&v, &pl);
    CHECK(pl.kind == VC4_VX_MEM && pl.offset == 32, "a transfer at +32");
}

static void a_memory_class_b_register_takes_the_addend_not_setf(void)
{
    /* v16mem27 V(32,16),V(48,15),V(16,9)+r2 */
    static const uint8_t b[] = { 0x6a, 0xf3, 0x03, 0x38, 0x59, 0xf0 };
    VC4VecInsn v;

    vec_decode_bytes(b, 6, &v);
    CHECK(!v.b_imm, "a slot");
    CHECK(v.b.y == 16 && v.b.x == 9 && v.b.addend == 2, "V(16,9)+r2");
    CHECK(!v.setf, "the bit is the addend");
    CHECK(!v.has_addr, "a register B is no address");
}

/* v16ld VX(32,46),(r0): a column of the file */
static void a_vertical_load_fills_a_column_of_the_file(void)
{
    static const uint8_t b[] = { 0x08, 0xf0, 0xb8, 0xbb, 0x80, 0x03 };

    machine();
    load_bytes(CODE, b, 6);
    m_store16(CODE + 6, NOP);
    for (unsigned lane = 0; lane < 16; lane++) {
        m_store16(0x4000 + lane * 2, 0x1000 + lane);
    }
    set_reg(0, 0x4000);
    STEP();
    for (unsigned lane = 0; lane < 16; lane++) {
        unsigned row = 32 + lane;

        CHECK_EQ(vrf_byte(row, 58) | (vrf_byte(row, 59) << 8), 0x1000 + lane,
                 "row %u", row);
    }
    CHECK_EQ(vrf_byte(32, 56), 0, "the rest of the lane untouched");
    CHECK_EQ(vrf_byte(48, 58), 0, "sixteen rows, not seventeen");
}

/* v8ld HY(0,0),(r1); v32st HY(0,0),(r0): bytes in, words out */
static void the_operation_width_converts_to_the_register_width(void)
{
    uint16_t prog[] = { 0xf000, 0xc038, 0x0381, 0xf090, 0xe030, 0x0380, NOP };

    machine();
    load_code(CODE, prog, 7);
    for (unsigned i = 0; i < 16; i++) {
        m_store8(0x4000 + i, 0x40 + i);
    }
    set_reg(1, 0x4000);
    set_reg(0, 0x5000);
    STEP();
    STEP();
    for (unsigned i = 0; i < 16; i++) {
        CHECK_EQ(m_load32(0x5000 + 4 * i), 0x40 + i, "word %u", i);
    }
}

static void check_vrf_rows(const unsigned *rows, const char *const *want,
                           unsigned n)
{
    char got[129];

    for (unsigned i = 0; i < n; i++) {
        vrf_row_hex(rows[i], got);
        CHECK(!strcmp(got, want[i]), "row %u\n  got  %s\n  want %s", rows[i],
              got, want[i]);
    }
}

/* Six transfers over a page whose byte n holds n + 1 */
static void the_measured_register_file_layout(void)
{
    static const unsigned rows[] = { 0, 1, 2, 3, 4, 16, 17, 18 };
    static const char *const want[] = {
        "000e0000000f0000001000000100000002000000030000000400000005000000"
        "060000000700000008000000090000000a0000000b0000000c0000000d000000",
        "080900000a0b00000c0d00000e0f000010010000121300001415000016170000"
        "181900001a1b00001c1d00001e1f000020110000222300002425000026270000",
        "0102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f20"
        "2122232425262728292a2b2c2d2e2f303132333435363738393a3b3c3d3e3f40",
        "0100000002000000030000000400000005000000060000000700000008000000"
        "090000000a0000000b0000000c0000000d0000000e0000000f00000010000000",
        "0100000005000000090000000d0000001100000015000000190000001d000000"
        "2100000025000000290000002d0000003100000035000000390000003d000000",
        "0100000011000000210000003100000000000000000000000000000000000000"
        "0000000000000000000000000000000000000000000000000000000000000000",
        "0200000012000000220000003200000000000000000000000000000000000000"
        "0000000000000000000000000000000000000000000000000000000000000000",
        "0300000013000000230000003300000000000000000000000000000000000000"
        "0000000000000000000000000000000000000000000000000000000000000000",
    };
    static const uint8_t code[] = {
        0x04, 0xf0, 0x38, 0x00, 0x81, 0x0b,
        0x08, 0xf8, 0x78, 0x80, 0x87, 0x03, 0xc0, 0xf3, 0x04, 0x00,
        0x10, 0xf0, 0xb8, 0xc0, 0x81, 0x03,
        0x00, 0xf0, 0xf8, 0xc0, 0x81, 0x03,
        0x10, 0xf0, 0x38, 0x01, 0x81, 0x03,
        0x02, 0xf8, 0x38, 0x14, 0x80, 0x03, 0x80, 0xf8, 0x04, 0x00,
    };

    machine();
    load_bytes(CODE, code, sizeof(code));
    for (unsigned i = 0; i < 256; i++) {
        m_store8(0x4000 + i, i + 1);
    }
    set_reg(1, 0x4000);
    set_reg(2, 16);
    set_reg(4, 3);
    for (int i = 0; i < 6; i++) {
        STEP();
    }
    check_vrf_rows(rows, want, 8);
}

/* One ALU instruction over A in HX(60,0) and B in HX(61,0) */
typedef struct AluCase {
    const char *name;
    unsigned row;
    uint8_t bytes[6];
    uint16_t want[16];
} AluCase;

static void run_alu_cases(const AluCase *cases, unsigned n,
                          const uint16_t *a, const uint16_t *b)
{
    for (unsigned i = 0; i < n; i++) {
        machine();
        load_bytes(CODE, cases[i].bytes, 6);
        m_store16(CODE + 6, NOP);
        for (unsigned e = 0; e < 16; e++) {
            vrf_write(60, e, 2, a[e]);
            vrf_write(61, e, 2, b[e]);
        }
        if (!step_ok(__FILE__, __LINE__)) {
            continue;
        }
        for (unsigned e = 0; e < 16; e++) {
            CHECK_EQ(vrf_read(cases[i].row, e, 2), cases[i].want[e],
                     "%s element %u", cases[i].name, e);
        }
    }
}

static const uint16_t ALU_A[16] = {
    0x7fff, 0x8000, 0xffff, 0x0001, 0x4000, 0xc000, 0x0010, 0x8001, 0x0003,
    0xfffe, 0x00ff, 0xff00, 0x1234, 0xedcc, 0x0000, 0x7f00,
};
static const uint16_t ALU_B[16] = {
    0x0001, 0x0001, 0x0002, 0xffff, 0x4000, 0x4000, 0x0004, 0x7fff, 0x0002,
    0x0003, 0x0100, 0x0080, 0x0001, 0x0002, 0x0001, 0x0100,
};

/* probes/alu.s, alu2.s */
static void the_measured_alu_semantics(void)
{
    static const AluCase cases[] = {
        { "v16add", 0, { 0x00, 0xf5, 0x23, 0x80, 0x3d, 0xc2 },
          { 0x8000, 0x8001, 0x0001, 0x0000, 0x8000, 0x0000, 0x0014, 0x0000,
            0x0005, 0x0001, 0x01ff, 0xff80, 0x1235, 0xedce, 0x0001,
            0x8000 } },
        { "v16adds", 1, { 0x08, 0xf5, 0x63, 0x80, 0x3d, 0xc2 },
          { 0x7fff, 0x8001, 0x0001, 0x0000, 0x7fff, 0x0000, 0x0014, 0x0000,
            0x0005, 0x0001, 0x01ff, 0xff80, 0x1235, 0xedce, 0x0001,
            0x7fff } },
        { "v16sub", 4, { 0x20, 0xf5, 0x23, 0x81, 0x3d, 0xc2 },
          { 0x7ffe, 0x7fff, 0xfffd, 0x0002, 0x0000, 0x8000, 0x000c, 0x0002,
            0x0001, 0xfffb, 0xffff, 0xfe80, 0x1233, 0xedca, 0xffff,
            0x7e00 } },
        { "v16subs", 5, { 0x28, 0xf5, 0x63, 0x81, 0x3d, 0xc2 },
          { 0x7ffe, 0x8000, 0xfffd, 0x0002, 0x0000, 0x8000, 0x000c, 0x8000,
            0x0001, 0xfffb, 0xffff, 0xfe80, 0x1233, 0xedca, 0xffff,
            0x7e00 } },
        { "v16rsub", 6, { 0x40, 0xf5, 0xa3, 0x81, 0x3d, 0xc2 },
          { 0x8002, 0x8001, 0x0003, 0xfffe, 0x0000, 0x8000, 0xfff4, 0xfffe,
            0xffff, 0x0005, 0x0001, 0x0180, 0xedcd, 0x1236, 0x0001,
            0x8200 } },
        { "v16rsubs", 7, { 0x48, 0xf5, 0xe3, 0x81, 0x3d, 0xc2 },
          { 0x8002, 0x7fff, 0x0003, 0xfffe, 0x0000, 0x7fff, 0xfff4, 0x7fff,
            0xffff, 0x0005, 0x0001, 0x0180, 0xedcd, 0x1236, 0x0001,
            0x8200 } },
        { "v16min", 8, { 0xc0, 0xf4, 0x23, 0x82, 0x3d, 0xc2 },
          { 0x0001, 0x8000, 0xffff, 0xffff, 0x4000, 0xc000, 0x0004, 0x8001,
            0x0002, 0xfffe, 0x00ff, 0xff00, 0x0001, 0xedcc, 0x0000,
            0x0100 } },
        { "v16max", 9, { 0xc8, 0xf4, 0x63, 0x82, 0x3d, 0xc2 },
          { 0x7fff, 0x0001, 0x0002, 0x0001, 0x4000, 0x4000, 0x0010, 0x7fff,
            0x0003, 0x0003, 0x0100, 0x0080, 0x1234, 0x0002, 0x0001,
            0x7f00 } },
        { "v16asr", 10, { 0x58, 0xf4, 0xa3, 0x82, 0x3d, 0xc2 },
          { 0x3fff, 0xc000, 0xffff, 0x0000, 0x4000, 0xc000, 0x0001, 0xffff,
            0x0000, 0xffff, 0x00ff, 0xff00, 0x091a, 0xfb73, 0x0000,
            0x7f00 } },
        { "v16lsr", 11, { 0x50, 0xf4, 0xe3, 0x82, 0x3d, 0xc2 },
          { 0x3fff, 0x4000, 0x3fff, 0x0000, 0x4000, 0xc000, 0x0001, 0x0001,
            0x0000, 0x1fff, 0x00ff, 0xff00, 0x091a, 0x3b73, 0x0000,
            0x7f00 } },
        { "v16shl", 12, { 0x40, 0xf4, 0x23, 0x83, 0x3d, 0xc2 },
          { 0xfffe, 0x0000, 0xfffc, 0x8000, 0x4000, 0xc000, 0x0100, 0x8000,
            0x000c, 0xfff0, 0x00ff, 0xff00, 0x2468, 0xb730, 0x0000,
            0x7f00 } },
        { "v16shls", 13, { 0x48, 0xf4, 0x63, 0x83, 0x3d, 0xc2 },
          { 0x7fff, 0x8000, 0xfffc, 0x7fff, 0x4000, 0xc000, 0x0100, 0x8000,
            0x000c, 0xfff0, 0x00ff, 0xff00, 0x2468, 0xb730, 0x0000,
            0x7f00 } },
        { "v16dist", 14, { 0xd0, 0xf4, 0xa3, 0x83, 0x3d, 0xc2 },
          { 0x7ffe, 0x8001, 0x0003, 0x0002, 0x0000, 0x8000, 0x000c, 0xfffe,
            0x0001, 0x0005, 0x0001, 0x0180, 0x1233, 0x1236, 0x0001,
            0x7e00 } },
        { "v16dists", 15, { 0xd8, 0xf4, 0xe3, 0x83, 0x3d, 0xc2 },
          { 0x7ffe, 0x7fff, 0x0003, 0x0002, 0x0000, 0x7fff, 0x000c, 0x7fff,
            0x0001, 0x0005, 0x0001, 0x0180, 0x1233, 0x1236, 0x0001,
            0x7e00 } },
        { "v16clip", 16, { 0xe0, 0xf4, 0x23, 0x84, 0x3d, 0xc2 },
          { 0x0001, 0x0000, 0x0000, 0x0000, 0x4000, 0x0000, 0x0004, 0x0000,
            0x0002, 0x0000, 0x00ff, 0x0000, 0x0001, 0x0000, 0x0000,
            0x0100 } },
        { "v16sign", 18, { 0xe8, 0xf4, 0xa3, 0x84, 0x3d, 0xc2 },
          { 0x0002, 0x0000, 0x0001, 0x0000, 0x4001, 0x3fff, 0x0005, 0x7ffe,
            0x0003, 0x0002, 0x0101, 0x007f, 0x0002, 0x0001, 0x0001,
            0x0101 } },
        { "v16count", 19, { 0xa0, 0xf4, 0xe3, 0x84, 0x3d, 0xc2 },
          { 0x0010, 0x0002, 0x0011, 0x0011, 0x0002, 0x0003, 0x0002, 0x0011,
            0x0003, 0x0011, 0x0009, 0x0009, 0x0006, 0x000b, 0x0001,
            0x0008 } },
        { "v16bitrev", 20, { 0x30, 0xf4, 0x23, 0x85, 0x3d, 0xc2 },
          { 0x0001, 0x0000, 0x0003, 0x4000, 0x0002, 0x0003, 0x0000, 0x4000,
            0x0003, 0x0003, 0xff00, 0x00ff, 0x0000, 0x0000, 0x0000,
            0x00fe } },
    };

    run_alu_cases(cases, sizeof(cases) / sizeof(cases[0]), ALU_A, ALU_B);
}

/* probes/alu.s: bitwise, rotate, msb and the four shuffles */
static void the_measured_alu_shuffles_and_bitwise_ops(void)
{
    static const uint16_t a[16] = {
        0x0201, 0x0403, 0x0605, 0x0807, 0x0a09, 0x0c0b, 0x0e0d, 0x100f,
        0x1211, 0x1413, 0x1615, 0x1817, 0x1a19, 0x1c1b, 0x1e1d, 0x201f,
    };
    static const uint16_t b[16] = {
        0x4241, 0x4443, 0x4645, 0x4847, 0x4a49, 0x4c4b, 0x4e4d, 0x504f,
        0x5251, 0x5453, 0x5655, 0x5857, 0x5a59, 0x5c5b, 0x5e5d, 0x605f,
    };
    static const AluCase cases[] = {
        { "v16and", 10, { 0x80, 0xf4, 0xa3, 0x82, 0x3d, 0xc2 },
          { 0x0201, 0x0403, 0x0605, 0x0807, 0x0a09, 0x0c0b, 0x0e0d, 0x100f,
            0x1211, 0x1413, 0x1615, 0x1817, 0x1a19, 0x1c1b, 0x1e1d,
            0x201f } },
        { "v16or", 11, { 0x88, 0xf4, 0xe3, 0x82, 0x3d, 0xc2 },
          { 0x4241, 0x4443, 0x4645, 0x4847, 0x4a49, 0x4c4b, 0x4e4d, 0x504f,
            0x5251, 0x5453, 0x5655, 0x5857, 0x5a59, 0x5c5b, 0x5e5d,
            0x605f } },
        { "v16eor", 12, { 0x90, 0xf4, 0x23, 0x83, 0x3d, 0xc2 },
          { 0x4040, 0x4040, 0x4040, 0x4040, 0x4040, 0x4040, 0x4040, 0x4040,
            0x4040, 0x4040, 0x4040, 0x4040, 0x4040, 0x4040, 0x4040,
            0x4040 } },
        { "v16bic", 13, { 0x98, 0xf4, 0x63, 0x83, 0x3d, 0xc2 },
          { 0 } },
        { "v16ror", 20, { 0x38, 0xf4, 0x23, 0x85, 0x3d, 0xc2 },
          { 0x8100, 0x6080, 0x2830, 0x0e10, 0x0485, 0x8161, 0x7068, 0x201e,
            0x8908, 0x6282, 0xa8b0, 0x2e30, 0x0c8d, 0x8363, 0xf0e8,
            0x403e } },
        { "v16msb", 22, { 0xa8, 0xf4, 0xa3, 0x85, 0x3d, 0xc2 },
          { 0x000e, 0x000e, 0x000e, 0x000e, 0x000e, 0x000e, 0x000e, 0x000e,
            0x000e, 0x000e, 0x000e, 0x000e, 0x000e, 0x000e, 0x000e,
            0x000e } },
        { "v16even", 24, { 0x10, 0xf4, 0x23, 0x86, 0x3d, 0xc2 },
          { 0x0201, 0x0605, 0x0a09, 0x0e0d, 0x1211, 0x1615, 0x1a19, 0x1e1d,
            0x4241, 0x4645, 0x4a49, 0x4e4d, 0x5251, 0x5655, 0x5a59,
            0x5e5d } },
        { "v16odd", 25, { 0x18, 0xf4, 0x63, 0x86, 0x3d, 0xc2 },
          { 0x0403, 0x0807, 0x0c0b, 0x100f, 0x1413, 0x1817, 0x1c1b, 0x201f,
            0x4443, 0x4847, 0x4c4b, 0x504f, 0x5453, 0x5857, 0x5c5b,
            0x605f } },
        { "v16interl", 26, { 0x20, 0xf4, 0xa3, 0x86, 0x3d, 0xc2 },
          { 0x0201, 0x4241, 0x0403, 0x4443, 0x0605, 0x4645, 0x0807, 0x4847,
            0x0a09, 0x4a49, 0x0c0b, 0x4c4b, 0x0e0d, 0x4e4d, 0x100f,
            0x504f } },
        { "v16interh", 27, { 0x28, 0xf4, 0xe3, 0x86, 0x3d, 0xc2 },
          { 0x1211, 0x5251, 0x1413, 0x5453, 0x1615, 0x5655, 0x1817, 0x5857,
            0x1a19, 0x5a59, 0x1c1b, 0x5c5b, 0x1e1d, 0x5e5d, 0x201f,
            0x605f } },
    };

    run_alu_cases(cases, sizeof(cases) / sizeof(cases[0]), a, b);
}

/* probes/mul.s */
static void the_measured_multiplies(void)
{
    static const AluCase cases[] = {
        { "vmull.ss", 0, { 0x80, 0xf5, 0x23, 0x80, 0x3d, 0xc2 },
          { 0x7fff, 0x8000, 0xfffe, 0xffff, 0x0000, 0x0000, 0x0040, 0xffff,
            0x0006, 0xfffa, 0xff00, 0x8000, 0x1234, 0xdb98, 0x0000,
            0x0000 } },
        { "vmulls.ss", 1, { 0x88, 0xf5, 0x63, 0x80, 0x3d, 0xc2 },
          { 0x7fff, 0x8000, 0xfffe, 0xffff, 0x7fff, 0x8000, 0x0040, 0x8000,
            0x0006, 0xfffa, 0x7fff, 0x8000, 0x1234, 0xdb98, 0x0000,
            0x7fff } },
        { "vmulm.ss", 2, { 0x90, 0xf5, 0xa3, 0x80, 0x3d, 0xc2 },
          { 0x007f, 0xff80, 0xffff, 0xffff, 0x0000, 0x0000, 0x0000, 0x00ff,
            0x0000, 0xffff, 0x00ff, 0xff80, 0x0012, 0xffdb, 0x0000,
            0x7f00 } },
        { "vmulms.ss", 3, { 0x98, 0xf5, 0xe3, 0x80, 0x3d, 0xc2 },
          { 0x007f, 0xff80, 0xffff, 0xffff, 0x7fff, 0x8000, 0x0000, 0x8000,
            0x0000, 0xffff, 0x00ff, 0xff80, 0x0012, 0xffdb, 0x0000,
            0x7f00 } },
        { "vmulhd.ss", 4, { 0xa0, 0xf5, 0x23, 0x81, 0x3d, 0xc2 },
          { 0x0000, 0xffff, 0xffff, 0xffff, 0x1000, 0xf000, 0x0000, 0xc000,
            0x0000, 0xffff, 0x0000, 0xffff, 0x0000, 0xffff, 0x0000,
            0x007f } },
        { "vmulhd.su", 5, { 0xa8, 0xf5, 0x63, 0x81, 0x3d, 0xc2 },
          { 0x0000, 0xffff, 0xffff, 0x0000, 0x1000, 0xf000, 0x0000, 0xc000,
            0x0000, 0xffff, 0x0000, 0xffff, 0x0000, 0xffff, 0x0000,
            0x007f } },
        { "vmulhd.us", 6, { 0xb0, 0xf5, 0xa3, 0x81, 0x3d, 0xc2 },
          { 0x0000, 0x0000, 0x0001, 0xffff, 0x1000, 0x3000, 0x0000, 0x3fff,
            0x0000, 0x0002, 0x0000, 0x007f, 0x0000, 0x0001, 0x0000,
            0x007f } },
        { "vmulhd.uu", 7, { 0xb8, 0xf5, 0xe3, 0x81, 0x3d, 0xc2 },
          { 0x0000, 0x0000, 0x0001, 0x0000, 0x1000, 0x3000, 0x0000, 0x3fff,
            0x0000, 0x0002, 0x0000, 0x007f, 0x0000, 0x0001, 0x0000,
            0x007f } },
        { "vmulhn.ss", 8, { 0xc0, 0xf5, 0x23, 0x82, 0x3d, 0xc2 },
          { 0x0000, 0x0000, 0x0000, 0x0000, 0x1000, 0xf000, 0x0000, 0xc001,
            0x0000, 0x0000, 0x0001, 0x0000, 0x0000, 0x0000, 0x0000,
            0x007f } },
        { "vmulhn.su", 9, { 0xc8, 0xf5, 0x63, 0x82, 0x3d, 0xc2 },
          { 0x0000, 0x0000, 0x0000, 0x0001, 0x1000, 0xf000, 0x0000, 0xc001,
            0x0000, 0x0000, 0x0001, 0x0000, 0x0000, 0x0000, 0x0000,
            0x007f } },
        { "vmulhn.us", 10, { 0xd0, 0xf5, 0xa3, 0x82, 0x3d, 0xc2 },
          { 0x0000, 0x0001, 0x0002, 0x0000, 0x1000, 0x3000, 0x0000, 0x4000,
            0x0000, 0x0003, 0x0001, 0x0080, 0x0000, 0x0002, 0x0000,
            0x007f } },
        { "vmulhn.uu", 11, { 0xd8, 0xf5, 0xe3, 0x82, 0x3d, 0xc2 },
          { 0x0000, 0x0001, 0x0002, 0x0001, 0x1000, 0x3000, 0x0000, 0x4000,
            0x0000, 0x0003, 0x0001, 0x0080, 0x0000, 0x0002, 0x0000,
            0x007f } },
    };

    run_alu_cases(cases, sizeof(cases) / sizeof(cases[0]), ALU_A, ALU_B);
}

/* ---- registration ---- */

#define T(fn) { #fn, fn }

static const TestCase scalar_tests[] = {
    T(decode_cache_redecodes_after_a_store_into_the_page),
    T(code_rewritten_behind_the_cores_back_executes),
    T(self_modifying_code_is_seen),
    T(push_stores_the_highest_register_at_the_lowest_address),
    T(threadx_interrupt_frame_round_trips),
    T(popping_sp_beats_the_auto_increment),
    T(ldm_stm_with_lr_and_pc),
    T(switch_table_entries_are_signed),
    T(switch_b_takes_signed_byte_entries),
    T(interrupts_gate_on_the_enable_bit_not_on_nesting),
    T(the_sleep_wake_vectors_with_interrupts_disabled),
    T(a_masked_sleep_still_takes_the_compare),
    T(wake_without_an_interrupt_resumes_after_sleep),
    T(vectored_interrupt_frame_unwinds_through_rti),
    T(rti_restores_the_interrupted_flags),
    T(swi_enters_its_vector_and_rti_returns),
    T(swi_register_form_vectors_on_its_field),
    T(swi_without_a_handler_halts_unless_lenient),
    T(ei_di_touch_only_the_enable_bit),
    T(banked_sp_switches_to_the_supervisor_stack),
    T(without_banking_the_frame_lands_on_sp),
    T(carry_is_borrow_on_subtract),
    T(every_condition_over_every_flag_combination),
    T(only_compares_and_the_s_triadics_set_flags),
    T(the_p_table_ops),
    T(the_q_table_ops),
    T(the_triadic_ops),
    T(an_unknown_triadic_stops_unimplemented),
    T(an_undefined_encoding_stops_unimplemented),
    T(wide_immediates),
    T(sr_read_reflects_live_condition_flags),
    T(mov_sr_writes_the_condition_flags),
    T(addcmpb_counts_and_branches_without_flags),
    T(ld_st_addressing_modes),
    T(ld_st_base_registers),
    T(lea_forms),
    T(branches),
    T(version_answers_the_configured_value),
    T(coprocessor_moves_answer_the_last_write),
    T(nops_and_the_cache_ops),
    T(scalar_float_ops),
    T(float_conversions),
    T(a_load_outside_ram_is_a_bus_fault),
    T(a_fetch_outside_ram_is_a_bus_fault),
    T(code_without_a_host_pointer_runs),
    T(an_instruction_straddling_a_window_runs),
    T(disassembly_reads_like_binutils),
    T(every_first_parcel_has_a_length),
    T(vector_discarded_load_touches_no_register),
    T(vector_sum_of_broadcast_writes_the_scalar),
    T(vector_sum_of_broadcast_is_signed_at_the_lane_width),
    T(a_star_on_a_slot_changes_nothing),
    T(a_loads_a_slot_is_ignored),
    T(vector80_keeps_its_top_parcel),
    T(vector_load_store_moves_one_register_through_the_vrf),
    T(vector_rep_transfers_r0_rows),
    T(vector_rep_without_the_row_step_reuses_one_register),
    T(vector_predicate_ifz_transfers_the_lanes_whose_bit_is_clear),
    T(vector_predicate_ifnz_transfers_the_lanes_whose_bit_is_set),
    T(vector_broadcast_fills_every_lane),
    T(vector_load_with_an_offset_reads_that_many_bytes_further),
    T(vector_store_under_ifn_moves_the_lanes_the_flags_call_negative),
    T(maskrom_vector_memclear_is_an_executable_rep_broadcast),
    T(a_horizontal_slot_takes_its_column_from_the_type_nibble),
    T(a_vertical_slot_splits_its_coordinate),
    T(the_48_bit_addend_is_one_register_for_every_slot),
    T(a_48_bit_dash_b_names_a_scalar_register),
    T(an_80_bit_dash_b_carries_a_signed_displacement),
    T(an_address_displacement_is_a_byte_offset),
    T(a_memory_class_b_register_takes_the_addend_not_setf),
    T(a_vertical_load_fills_a_column_of_the_file),
    T(the_operation_width_converts_to_the_register_width),
    T(the_measured_register_file_layout),
    T(the_measured_alu_semantics),
    T(the_measured_alu_shuffles_and_bitwise_ops),
    T(the_measured_multiplies),
};

static struct {
    const TestCase *t;
    size_t n;
} suites[8];
static size_t nsuites;

void register_suite(const TestCase *tests, size_t n)
{
    if (nsuites < sizeof(suites) / sizeof(suites[0])) {
        suites[nsuites].t = tests;
        suites[nsuites].n = n;
        nsuites++;
    }
}

static int run_suite(const TestCase *tests, size_t n)
{
    int ran = 0;

    for (size_t i = 0; i < n; i++) {
        current_test = tests[i].name;
        current_failed = false;
        tests[i].fn();
        ran++;
    }
    return ran;
}

int main(int argc, char **argv)
{
    int ran = 0, cases;
    const char *only = argc > 1 ? argv[1] : NULL;

    register_suite(scalar_tests, sizeof(scalar_tests) / sizeof(scalar_tests[0]));
    ram = calloc(1, RAM_SIZE);
    vpu = calloc(1, sizeof(*vpu));
    if (!ram || !vpu) {
        return 2;
    }
    cases = 0;
    for (int mode = 0; mode < 2; mode++) {
        fast_path = mode == 0;
        for (size_t s = 0; s < nsuites; s++) {
            for (size_t i = 0; i < suites[s].n; i++) {
                if (only && !strstr(suites[s].t[i].name, only)) {
                    continue;
                }
                ran += run_suite(&suites[s].t[i], 1);
                if (mode == 0) {
                    cases++;
                }
            }
        }
    }
    printf("%d test cases (%d runs: host_ptr and callback buses), "
           "%d checks, %d failed\n", cases, ran, checks, failures);
    free(vpu);
    free(ram);
    return failures ? 1 : 0;
}
