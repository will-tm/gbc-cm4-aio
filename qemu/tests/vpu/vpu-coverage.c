/*
 * VC4 VPU core: decode coverage over real firmware
 *
 * Copyright (c) 2026 GBC CM4 AIO contributors
 * Derived from pimu (https://github.com/rusty-pi/pimu),
 * Copyright (c) 2026 Valtteri R, MIT License.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Linear sweep of start4.elf's executable PT_LOAD segments and of the
 * EEPROM bootcode, through the core's own decoder: instructions per class,
 * every encoding no form decodes and every one that decodes but the core
 * does not carry out, by frequency. A linear sweep cannot tell a jump table
 * or a constant pool from code, so each finding is also marked with
 * whether it lies on a path from the entry points: a recursive descent
 * along direct control flow and through switch tables, from the entry and
 * from every stm ..., lr prologue a bl, a lea, an immediate or a word of
 * the image points at.
 *
 * Usage: vpu-coverage start4.elf pieeprom.bin
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "vc4-vpu.h"
#include "vc4-vpu-internal.h"

#define BOOTCODE_MAGIC  0x55aaf00fu
#define BOOTCODE_LOAD   0x80000000u
#define BOOTCODE_ENTRY  0x200u
#define ADDR_FOLD       0x0fffffffu     /* the VC alias bits */
#define MAX_TABLE       4096            /* the largest switch table taken */

enum {
    REACH_INSN = 1,     /* an instruction on a path from the entry points */
    REACH_TABLE = 2,    /* a switch table one of them indexes */
};

typedef struct Segment {
    uint32_t vaddr;
    uint32_t size;
    const uint8_t *data;
    uint8_t *reach;     /* per byte: REACH_INSN, REACH_TABLE or 0 */
} Segment;

typedef struct Image {
    const char *name;
    Segment seg[32];
    unsigned nseg;
    /* every loaded segment's bytes, searched for code pointers */
    const uint8_t *data[32];
    uint32_t data_size[32];
    unsigned ndata;
    uint32_t entry;
} Image;

typedef struct Finding {
    uint16_t p[5];
    uint8_t len;
    uint8_t reachable;
    uint32_t addr;
} Finding;

typedef struct Findings {
    Finding *f;
    size_t n, cap;
} Findings;

static const char *const class_names[5] = {
    "scalar16", "scalar32", "scalar48", "vector48", "vector80",
};

static uint8_t *read_file(const char *path, size_t *len)
{
    FILE *f = fopen(path, "rb");
    uint8_t *buf;
    long n;

    if (!f) {
        perror(path);
        exit(2);
    }
    fseek(f, 0, SEEK_END);
    n = ftell(f);
    fseek(f, 0, SEEK_SET);
    buf = malloc(n ? n : 1);
    if (!buf || fread(buf, 1, n, f) != (size_t)n) {
        fprintf(stderr, "%s: read failed\n", path);
        exit(2);
    }
    fclose(f);
    *len = n;
    return buf;
}

static uint32_t le32(const uint8_t *p)
{
    return p[0] | (p[1] << 8) | (p[2] << 16) | ((uint32_t)p[3] << 24);
}

static uint16_t le16(const uint8_t *p)
{
    return p[0] | (p[1] << 8);
}

static uint32_t be32(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | (p[1] << 16) | (p[2] << 8) | p[3];
}

static void add_segment(Image *img, uint32_t vaddr, const uint8_t *data,
                        uint32_t size)
{
    Segment *s = &img->seg[img->nseg++];

    s->vaddr = vaddr;
    s->size = size;
    s->data = data;
    s->reach = calloc(size + 1, 1);
}

/* The executable PT_LOAD segments of a little-endian ELF32, machine 137 */
static void load_elf(Image *img, const uint8_t *d, size_t len)
{
    uint32_t phoff;
    unsigned phentsize, phnum;

    if (len < 52 || memcmp(d, "\177ELF", 4) || d[4] != 1 || d[5] != 1 ||
        le16(d + 18) != 137) {
        fprintf(stderr, "%s: not a little-endian VC4 ELF32\n", img->name);
        exit(2);
    }
    img->entry = le32(d + 24);
    phoff = le32(d + 28);
    phentsize = le16(d + 42);
    phnum = le16(d + 44);
    for (unsigned i = 0; i < phnum; i++) {
        const uint8_t *ph = d + phoff + i * phentsize;
        uint32_t off = le32(ph + 4), vaddr = le32(ph + 8);
        uint32_t filesz = le32(ph + 16), flags = le32(ph + 24);

        if (le32(ph) != 1 || !filesz || off + (uint64_t)filesz > len) {
            continue;
        }
        if ((flags & 1) && img->nseg < 32) {
            add_segment(img, vaddr, d + off, filesz);
        }
        if (img->ndata < 32) {
            img->data[img->ndata] = d + off;
            img->data_size[img->ndata++] = filesz;
        }
    }
}

/* The bootcode section at the start of an EEPROM image */
static void load_bootcode(Image *img, const uint8_t *d, size_t len)
{
    uint32_t size;

    if (len < 8 || be32(d) != BOOTCODE_MAGIC) {
        fprintf(stderr, "%s: no bootcode section at offset 0\n", img->name);
        exit(2);
    }
    size = be32(d + 4);
    if (8 + (uint64_t)size > len || size <= BOOTCODE_ENTRY) {
        fprintf(stderr, "%s: bootcode length 0x%x too long\n", img->name,
                size);
        exit(2);
    }
    img->entry = BOOTCODE_LOAD + BOOTCODE_ENTRY;
    img->data[0] = d + 8;
    img->data_size[0] = size;
    img->ndata = 1;
    /* the first 0x200 bytes precede the entry; the sweep starts there */
    add_segment(img, img->entry, d + 8 + BOOTCODE_ENTRY,
                size - BOOTCODE_ENTRY);
}

static Segment *find_segment(Image *img, uint32_t addr, uint32_t *off)
{
    for (unsigned i = 0; i < img->nseg; i++) {
        Segment *s = &img->seg[i];
        uint32_t o = (addr & ADDR_FOLD) - (s->vaddr & ADDR_FOLD);

        if (o < s->size) {
            *off = o;
            return s;
        }
    }
    return NULL;
}

static void add_finding(Findings *fs, const uint8_t *bytes, unsigned len,
                        uint32_t addr, bool reachable)
{
    Finding *f;

    if (fs->n == fs->cap) {
        fs->cap = fs->cap ? 2 * fs->cap : 256;
        fs->f = realloc(fs->f, fs->cap * sizeof(*fs->f));
    }
    f = &fs->f[fs->n++];
    memset(f, 0, sizeof(*f));
    for (unsigned i = 0; i < len / 2; i++) {
        f->p[i] = le16(bytes + 2 * i);
    }
    f->len = len;
    f->addr = addr;
    f->reachable = reachable;
}

/* ---- recursive descent along direct control flow ---- */

typedef struct Work {
    uint32_t *a;
    size_t n, cap;
} Work;

static void push(Work *w, uint32_t addr)
{
    if (w->n == w->cap) {
        w->cap = w->cap ? 2 * w->cap : 1024;
        w->a = realloc(w->a, w->cap * sizeof(*w->a));
    }
    w->a[w->n++] = addr;
}

/* Decode at addr if a whole instruction lies inside a segment */
static bool decode_at(Image *img, uint32_t addr, VC4VPUInsn *in,
                      Segment **sp, uint32_t *offp)
{
    uint32_t off;
    Segment *s = find_segment(img, addr, &off);
    unsigned len;

    if (!s || (addr & 1) || s->size - off < 2) {
        return false;
    }
    len = vc4_vpu_insn_len(le16(s->data + off));
    if (s->size - off < len) {
        return false;
    }
    vc4_vpu_decode(s->data + off, addr, in);
    *sp = s;
    *offp = off;
    return true;
}

static bool opens_with_a_prologue(Image *img, uint32_t addr)
{
    VC4VPUInsn in;
    Segment *s;
    uint32_t off;

    return decode_at(img, addr, &in, &s, &off) &&
           in.kind == VC4_INSN_PUSH && (in.u.s.flags & VC4_IF_RET);
}

/*
 * How many entries the table after a switch on rd has, from the range
 * check GCC puts in front of it: `addcmpbhi rd,#0,#N` or `cmp rd,#N`
 * then bhi (N + 1 entries) or bcc, unsigned >= (N entries). 0: unknown.
 */
static unsigned switch_entries(Image *img, uint32_t addr, unsigned rd)
{
    static const unsigned back[] = { 2, 4, 6 };
    VC4VPUInsn br, cmp;
    Segment *s;
    uint32_t off;

    /* addcmpbhi rd, #0, #N right before */
    if (decode_at(img, addr - 4, &br, &s, &off) && br.len == 4 &&
        br.kind == VC4_INSN_ADDCMPB && br.u.s.rd == rd &&
        br.u.s.cond == VC4_COND_HI && (br.u.s.flags & VC4_IF_AIMM) &&
        br.u.s.ra == 0 && (br.u.s.flags & VC4_IF_BIMM)) {
        return br.u.s.rb + 1;
    }
    /* a conditional branch right before, a cmp rd, #N before that */
    for (unsigned i = 0; i < 2; i++) {
        uint32_t b_at = addr - (i ? 4 : 2);

        if (!decode_at(img, b_at, &br, &s, &off) ||
            br.len != addr - b_at || br.kind != VC4_INSN_B ||
            (br.u.s.flags & VC4_IF_LINK) ||
            (br.u.s.cond != VC4_COND_HI && br.u.s.cond != VC4_COND_CC)) {
            continue;
        }
        for (unsigned k = 0; k < 3; k++) {
            uint32_t c_at = b_at - back[k];

            if (decode_at(img, c_at, &cmp, &s, &off) &&
                cmp.len == back[k] && cmp.u.s.op == VC4_ALU_CMP &&
                (cmp.kind == VC4_INSN_ALUIMM) && cmp.u.s.rd == rd &&
                cmp.u.s.imm < MAX_TABLE) {
                return cmp.u.s.imm + (br.u.s.cond == VC4_COND_HI);
            }
        }
    }
    return 0;
}

/*
 * The table after a switch: signed displacements in halfwords from the
 * end of the instruction, as many as the range check in front allows. A
 * table whose size cannot be found is not followed.
 */
static void follow_switch(Image *img, Work *w, Segment *s, uint32_t off,
                          uint32_t addr, const VC4VPUScalarInsn *si)
{
    bool byte = si->flags & VC4_IF_BYTE;
    unsigned n = switch_entries(img, addr, si->rd);
    uint32_t base = off + 2;
    unsigned esz = byte ? 1 : 2;

    if (!n || base + (uint64_t)n * esz > s->size) {
        return;
    }
    memset(s->reach + base, REACH_TABLE, n * esz);
    for (unsigned i = 0; i < n; i++) {
        uint32_t at = base + i * esz;
        int32_t disp = byte ? (int8_t)s->data[at]
                            : (int16_t)le16(s->data + at);

        push(w, addr + 2 + disp * 2);
    }
}

static void descend(Image *img, Work *w)
{
    while (w->n) {
        uint32_t addr = w->a[--w->n];
        VC4VPUInsn in;
        Segment *s;
        uint32_t off;
        bool fall = true;

        if (!decode_at(img, addr, &in, &s, &off) || s->reach[off]) {
            continue;
        }
        s->reach[off] = REACH_INSN;
        switch (in.kind) {
        case VC4_INSN_B:
            if (in.u.s.cond != VC4_COND_F) {
                push(w, in.u.s.imm);
            }
            fall = in.u.s.cond != VC4_COND_AL || (in.u.s.flags & VC4_IF_LINK);
            break;
        case VC4_INSN_ADDCMPB:
            push(w, in.u.s.imm);
            break;
        case VC4_INSN_BREG:
            fall = in.u.s.flags & VC4_IF_LINK;
            break;
        case VC4_INSN_POP:
            fall = !(in.u.s.flags & VC4_IF_RET);
            break;
        case VC4_INSN_SWITCH:
            follow_switch(img, w, s, off, addr, &in.u.s);
            fall = false;
            break;
        case VC4_INSN_RTI:
        case VC4_INSN_UNDEF:
            fall = false;
            break;
        default:
            break;
        }
        if (fall) {
            push(w, addr + in.len);
        }
    }
}

/* ---- the sweep ---- */

typedef struct Stats {
    unsigned long total;
    unsigned long by_class[5];
    unsigned long vec_exec;
    unsigned long truncated;
    unsigned long reachable;
    unsigned long table_bytes;
    Findings undecodable;
    Findings unimplemented;
} Stats;

static void sweep(Image *img, Stats *st)
{
    Work w = { 0 };

    /*
     * Roots: the entry, then every stm ..., lr prologue that a bl, a lea
     * pc, a 32-bit immediate or an aligned word of the image points at.
     */
    push(&w, img->entry);
    for (unsigned i = 0; i < img->ndata; i++) {
        for (uint32_t off = 0; off + 4 <= img->data_size[i]; off += 4) {
            uint32_t v = le32(img->data[i] + off);

            if (opens_with_a_prologue(img, v)) {
                push(&w, v);
            }
        }
    }
    for (unsigned i = 0; i < img->nseg; i++) {
        Segment *s = &img->seg[i];

        for (uint32_t off = 0; off + 2 <= s->size;) {
            uint32_t addr = s->vaddr + off;
            unsigned len = vc4_vpu_insn_len(le16(s->data + off));
            VC4VPUInsn in;

            if (off + len > s->size) {
                break;
            }
            vc4_vpu_decode(s->data + off, addr, &in);
            if (in.kind == VC4_INSN_B && (in.u.s.flags & VC4_IF_LINK) &&
                opens_with_a_prologue(img, in.u.s.imm)) {
                push(&w, in.u.s.imm);
            } else if (in.kind == VC4_INSN_LEA && in.u.s.rb == VC4_AM_PC &&
                       opens_with_a_prologue(img, addr + in.u.s.imm)) {
                push(&w, addr + in.u.s.imm);
            } else if (in.kind == VC4_INSN_ALUIMM && len == 6 &&
                       opens_with_a_prologue(img, in.u.s.imm)) {
                push(&w, in.u.s.imm);
            }
            off += len;
        }
    }
    descend(img, &w);
    free(w.a);

    for (unsigned i = 0; i < img->nseg; i++) {
        Segment *s = &img->seg[i];

        for (uint32_t off = 0; off + 2 <= s->size;) {
            uint16_t p0 = le16(s->data + off);
            unsigned len = vc4_vpu_insn_len(p0);
            uint32_t addr = s->vaddr + off;
            VC4VPUInsn in;
            bool reach;

            if (s->reach[off] == REACH_TABLE) {
                /* a switch table: resume at the next even address after */
                uint32_t end = off;

                while (end < s->size && s->reach[end] == REACH_TABLE) {
                    end++;
                }
                end = (end + 1) & ~1u;
                st->table_bytes += end - off;
                off = end;
                continue;
            }
            if (off + len > s->size) {
                st->truncated++;
                break;
            }
            reach = s->reach[off] == REACH_INSN;
            vc4_vpu_decode(s->data + off, addr, &in);
            st->total++;
            st->reachable += reach;
            st->by_class[vc4_insn_class(p0)]++;
            if (in.kind == VC4_INSN_UNDEF) {
                add_finding(&st->undecodable, s->data + off, len, addr, reach);
            } else if ((in.kind == VC4_INSN_VECTOR &&
                        in.u.v.kind == VC4_VX_NEEDS_VRF) ||
                       (in.kind == VC4_INSN_ALU3 &&
                        in.u.s.op == VC4_ALU_UNIMPL)) {
                add_finding(&st->unimplemented, s->data + off, len, addr,
                            reach);
            } else if (in.kind == VC4_INSN_VECTOR) {
                st->vec_exec++;
            }
            off += len;
        }
    }
}

/* ---- reporting ---- */

static int cmp_encoding(const void *a, const void *b)
{
    const Finding *x = a, *y = b;
    int c = memcmp(x->p, y->p, sizeof(x->p));

    return c ? c : (x->addr > y->addr) - (x->addr < y->addr);
}

typedef struct Group {
    size_t first, n;
    unsigned reachable;
} Group;

static int cmp_group(const void *a, const void *b)
{
    const Group *x = a, *y = b;

    if (x->n != y->n) {
        return x->n < y->n ? 1 : -1;
    }
    return (x->first > y->first) - (x->first < y->first);
}

static unsigned report(const char *what, Findings *fs)
{
    Group *g;
    size_t ng = 0;
    unsigned reachable = 0;

    qsort(fs->f, fs->n, sizeof(*fs->f), cmp_encoding);
    g = calloc(fs->n + 1, sizeof(*g));
    for (size_t i = 0; i < fs->n; i++) {
        if (!i || memcmp(fs->f[i].p, fs->f[i - 1].p, sizeof(fs->f[i].p))) {
            g[ng].first = i;
            ng++;
        }
        g[ng - 1].n++;
        g[ng - 1].reachable += fs->f[i].reachable;
        reachable += fs->f[i].reachable;
    }
    qsort(g, ng, sizeof(*g), cmp_group);
    printf("  %s: %zu (%zu distinct encodings), %u on a path from the "
           "entry points\n", what, fs->n, ng, reachable);
    for (size_t k = 0; k < ng; k++) {
        const Finding *f = &fs->f[g[k].first];
        uint8_t bytes[10];
        char text[128], parcels[40];
        int at = 0;

        for (unsigned i = 0; i < f->len / 2; i++) {
            bytes[2 * i] = f->p[i];
            bytes[2 * i + 1] = f->p[i] >> 8;
            at += snprintf(parcels + at, sizeof(parcels) - at, "%s%04x",
                           i ? " " : "", f->p[i]);
        }
        vc4_vpu_disas(f->addr, bytes, f->len, text, sizeof(text));
        printf("    %5zu  %-24s %-44s%s at", g[k].n, parcels, text,
               g[k].reachable ? " REACHABLE" : "");
        for (size_t j = 0; j < g[k].n && j < 3; j++) {
            printf(" 0x%08x", fs->f[g[k].first + j].addr);
        }
        printf("%s\n", g[k].n > 3 ? " ..." : "");
    }
    free(g);
    return reachable;
}

/* Unimplemented vector forms by mnemonic */
static void report_mnemonics(Findings *fs)
{
    struct {
        char name[32];
        unsigned n;
    } m[256];
    unsigned nm = 0;

    for (size_t i = 0; i < fs->n; i++) {
        uint8_t bytes[10];
        char text[128], *sp;
        unsigned k;

        for (unsigned j = 0; j < fs->f[i].len / 2; j++) {
            bytes[2 * j] = fs->f[i].p[j];
            bytes[2 * j + 1] = fs->f[i].p[j] >> 8;
        }
        vc4_vpu_disas(fs->f[i].addr, bytes, fs->f[i].len, text,
                      sizeof(text));
        sp = strchr(text, ' ');
        if (sp) {
            *sp = 0;
        }
        for (k = 0; k < nm && strcmp(m[k].name, text); k++) {
            continue;
        }
        if (k == nm && nm < 256) {
            snprintf(m[nm].name, sizeof(m[nm].name), "%s", text);
            m[nm++].n = 0;
        }
        if (k < nm) {
            m[k].n++;
        }
    }
    printf("  unimplemented by mnemonic:");
    for (unsigned k = 0; k < nm; k++) {
        printf("%s %s %u", k ? "," : "", m[k].name, m[k].n);
    }
    printf("\n");
}

static unsigned cover(Image *img)
{
    Stats st;
    unsigned reach_undef;

    memset(&st, 0, sizeof(st));
    sweep(img, &st);
    printf("%s: entry 0x%08x, %u executable segment%s:", img->name,
           img->entry, img->nseg, img->nseg == 1 ? "" : "s");
    for (unsigned i = 0; i < img->nseg; i++) {
        printf(" 0x%08x+0x%x", img->seg[i].vaddr, img->seg[i].size);
    }
    printf("\n  instructions: %lu (%lu on a path from the entry points)\n",
           st.total, st.reachable);
    printf("   ");
    for (unsigned c = 0; c < 5; c++) {
        printf(" %s %lu", class_names[c], st.by_class[c]);
    }
    printf("\n  switch tables skipped: %lu bytes\n", st.table_bytes);
    printf("  vector instructions the core executes: %lu of %lu\n",
           st.vec_exec, st.by_class[3] + st.by_class[4]);
    if (st.truncated) {
        printf("  a segment ends inside an instruction %lu time%s\n",
               st.truncated, st.truncated == 1 ? "" : "s");
    }
    reach_undef = report("undecodable", &st.undecodable);
    report("decodable, not implemented", &st.unimplemented);
    if (st.unimplemented.n) {
        report_mnemonics(&st.unimplemented);
    }
    printf("\n");
    free(st.undecodable.f);
    free(st.unimplemented.f);
    return reach_undef;
}

int main(int argc, char **argv)
{
    Image elf = { .name = NULL }, boot = { .name = NULL };
    uint8_t *elf_data, *boot_data;
    size_t elf_len, boot_len;
    unsigned bad;

    if (argc != 3) {
        fprintf(stderr, "usage: %s start4.elf pieeprom.bin\n", argv[0]);
        return 2;
    }
    elf.name = argv[1];
    boot.name = argv[2];
    elf_data = read_file(argv[1], &elf_len);
    boot_data = read_file(argv[2], &boot_len);
    load_elf(&elf, elf_data, elf_len);
    load_bootcode(&boot, boot_data, boot_len);
    bad = cover(&elf) + cover(&boot);
    printf("undecodable encodings on a path from the entry points: %u\n",
           bad);
    for (unsigned i = 0; i < elf.nseg; i++) {
        free(elf.seg[i].reach);
    }
    for (unsigned i = 0; i < boot.nseg; i++) {
        free(boot.seg[i].reach);
    }
    free(elf_data);
    free(boot_data);
    return bad ? 1 : 0;
}
