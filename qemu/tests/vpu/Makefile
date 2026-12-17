# VC4 VPU core: standalone tests and firmware decode coverage
#
# Copyright (c) 2026 GBC CM4 AIO contributors
# SPDX-License-Identifier: GPL-2.0-or-later
#
#   make test                 run the instruction-set tests
#   make coverage FW=<dir>    sweep start4.elf and the EEPROM bootcode in <dir>

CC      ?= cc
CFLAGS  ?= -std=gnu11 -O2 -Wall -Werror
CORE    := ../../qemu-src/hw/videocore
CPPFLAGS += -I$(CORE) -I.
LDLIBS  += -lm

FW      ?= fw
START4  ?= $(FW)/start4.elf
EEPROM  ?= $(firstword $(wildcard $(FW)/pieeprom*.bin))

CORE_SRCS := $(CORE)/vc4-vpu.c $(CORE)/vc4-vpu-vector.c $(CORE)/vc4-vpu-disas.c
CORE_HDRS := $(CORE)/vc4-vpu.h $(CORE)/vc4-vpu-internal.h
TEST_SRCS := test-vc4-vpu.c test-vc4-vpu-probes-a.c test-vc4-vpu-probes-b.c \
             test-vc4-vpu-probes-c.c

.PHONY: all test coverage clean

all: test-vc4-vpu vpu-coverage

test-vc4-vpu: $(TEST_SRCS) $(CORE_SRCS) $(CORE_HDRS) vpu-test.h
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ $(TEST_SRCS) $(CORE_SRCS) $(LDLIBS)

vpu-coverage: vpu-coverage.c $(CORE_SRCS) $(CORE_HDRS)
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ vpu-coverage.c $(CORE_SRCS) $(LDLIBS)

test: test-vc4-vpu
	./test-vc4-vpu

coverage: vpu-coverage
	@if [ ! -f "$(START4)" ] || [ -z "$(EEPROM)" ]; then \
	    echo "coverage: need $(FW)/start4.elf and $(FW)/pieeprom*.bin" \
	         "(or FW=<dir>, START4=, EEPROM=)"; exit 1; fi
	./vpu-coverage "$(START4)" "$(EEPROM)"

clean:
	rm -f test-vc4-vpu vpu-coverage
