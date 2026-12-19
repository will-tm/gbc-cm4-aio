/*
 * Run Mesa's panfrost driver on the Mali-G52 model without a kernel driver
 * or a virtual machine.
 *
 * Mesa's drm-shim answers the ioctls of a process in which this library is
 * preloaded; a submitted job chain runs on the model before the ioctl
 * returns. Derived from Mesa's src/panfrost/drm-shim/panfrost_noop.c,
 * Copyright (C) 2021 Icecream95, 2019 Google LLC, 2024 Collabora, Ltd., MIT.
 *
 * Copyright (c) 2026 GBC CM4 AIO contributors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */

#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include "drm-shim/drm_shim.h"
#include "drm-uapi/panfrost_drm.h"
#include "util/u_math.h"
#include "mali-job.h"

#define MEM_SIZE (4ull << 30)
#define PAGES    (MEM_SIZE / MALI_PAGE_SIZE)

static uint8_t *memory;
static uint8_t mapped[PAGES];
static MaliSlot slot;
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_once_t once = PTHREAD_ONCE_INIT;
static bool trace;

/* MALI_PAUSE: soft-stop chains again and again, and resume them */
static unsigned pause_after;    /* microseconds, 0 without MALI_PAUSE */
static unsigned long pauses;

void mali_log(const char *fmt, ...)
{
   va_list ap;

   va_start(ap, fmt);
   vfprintf(stderr, fmt, ap);
   va_end(ap);
}

static uint8_t *
model_page(void *opaque, uint64_t va, int access)
{
   if (va >= MEM_SIZE || !mapped[va / MALI_PAGE_SIZE]) {
      fprintf(stderr, "mali: fault at 0x%llx, access %d\n",
              (unsigned long long)va, access);
      if (getenv("MALI_ABORT"))
         abort();
      slot.control.stop = 1;
      return NULL;
   }
   return memory + va;
}

static uint64_t
model_time(void *opaque)
{
   struct timespec ts;

   clock_gettime(CLOCK_MONOTONIC, &ts);
   return (ts.tv_sec * 1000000000ull + ts.tv_nsec) * 24 / 1000;
}

static void *
pause_thread(void *arg)
{
   for (;;) {
      usleep(__atomic_load_n(&pause_after, __ATOMIC_RELAXED));
      __atomic_store_n(&slot.control.pause, 1, __ATOMIC_RELAXED);
   }
   return NULL;
}

static void
pause_report(void)
{
   fprintf(stderr, "mali: resumed %lu times\n", pauses);
}

static void
model_init(void)
{
   static const MaliEnv env = { .page = model_page };
   const char *workers = getenv("MALI_WORKERS");

   memory = mmap(NULL, MEM_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED,
                 shim_device.mem_fd, 0);
   if (memory == MAP_FAILED)
      abort();
   mali_slot_init(&slot, &env, workers ? atoi(workers) : 1);
   slot.cycles = model_time;
   slot.timestamp = model_time;
   trace = getenv("MALI_TRACE") != NULL;
   if (getenv("MALI_PAUSE")) {
      pthread_t thread;

      pause_after = 20;
      atexit(pause_report);
      pthread_create(&thread, NULL, pause_thread, NULL);
   }
}

static int
ioctl_noop(int fd, unsigned long request, void *arg)
{
   return 0;
}

static int
ioctl_submit(int fd, unsigned long request, void *arg)
{
   struct drm_panfrost_submit *submit = arg;
   uint64_t head = submit->jc;
   uint32_t status;

   pthread_once(&once, model_init);
   pthread_mutex_lock(&lock);
   slot.control.stop = 0;
   slot.control.tlb_epoch++;
   if (trace)
      fprintf(stderr, "mali: chain at 0x%llx, requirements %d\n",
              (unsigned long long)submit->jc, submit->requirements);
   status = mali_slot_run(&slot, &head);
   while (pause_after && status == MALI_EXC_STOPPED && !slot.control.stop) {
      /* Longer each time, so that every chain comes to its end */
      pauses++;
      __atomic_store_n(&pause_after, pause_after + pause_after / 2,
                       __ATOMIC_RELAXED);
      __atomic_store_n(&slot.control.pause, 0, __ATOMIC_RELAXED);
      status = mali_slot_run(&slot, &head);
   }
   if (pause_after)
      __atomic_store_n(&pause_after, 20, __ATOMIC_RELAXED);
   if (status != MALI_EXC_DONE) {
      fprintf(stderr, "mali: job 0x%llx failed: 0x%x at 0x%llx\n",
              (unsigned long long)head, status,
              (unsigned long long)slot.fault_address);
   }
   pthread_mutex_unlock(&lock);
   return 0;
}

/* Registers of the RK3566's Mali-G52 */
static int
ioctl_get_param(int fd, unsigned long request, void *arg)
{
   struct drm_panfrost_get_param *gp = arg;

   switch (gp->param) {
   case DRM_PANFROST_PARAM_GPU_PROD_ID:
      gp->value = 0x7402;
      break;
   case DRM_PANFROST_PARAM_GPU_REVISION:
      gp->value = 0x1000;
      break;
   case DRM_PANFROST_PARAM_SHADER_PRESENT:
   case DRM_PANFROST_PARAM_TILER_PRESENT:
   case DRM_PANFROST_PARAM_L2_PRESENT:
   case DRM_PANFROST_PARAM_NR_CORE_GROUPS:
   case DRM_PANFROST_PARAM_MEM_FEATURES:
      gp->value = 1;
      break;
   case DRM_PANFROST_PARAM_AS_PRESENT:
      gp->value = 0xff;
      break;
   case DRM_PANFROST_PARAM_JS_PRESENT:
      gp->value = 7;
      break;
   case DRM_PANFROST_PARAM_L2_FEATURES:
      gp->value = 0x07110206;
      break;
   case DRM_PANFROST_PARAM_CORE_FEATURES:
      gp->value = 2;
      break;
   case DRM_PANFROST_PARAM_TILER_FEATURES:
      gp->value = 0x209;
      break;
   case DRM_PANFROST_PARAM_MMU_FEATURES:
      gp->value = 0x2823;
      break;
   case DRM_PANFROST_PARAM_TEXTURE_FEATURES0:
   case DRM_PANFROST_PARAM_TEXTURE_FEATURES1:
   case DRM_PANFROST_PARAM_TEXTURE_FEATURES2:
   case DRM_PANFROST_PARAM_TEXTURE_FEATURES3:
      gp->value = ~0;
      break;
   case DRM_PANFROST_PARAM_MAX_THREADS:
      gp->value = 768;
      break;
   case DRM_PANFROST_PARAM_THREAD_MAX_WORKGROUP_SZ:
   case DRM_PANFROST_PARAM_THREAD_MAX_BARRIER_SZ:
      gp->value = 384;
      break;
   case DRM_PANFROST_PARAM_SYSTEM_TIMESTAMP:
      gp->value = model_time(NULL);
      break;
   case DRM_PANFROST_PARAM_SYSTEM_TIMESTAMP_FREQUENCY:
      gp->value = 24000000;
      break;
   case DRM_PANFROST_PARAM_ALLOWED_JM_CTX_PRIORITIES:
      gp->value = 3;
      break;
   default:
      gp->value = 0;
      break;
   }
   return 0;
}

static int
ioctl_create_bo(int fd, unsigned long request, void *arg)
{
   struct drm_panfrost_create_bo *create = arg;
   struct shim_fd *shim_fd = drm_shim_fd_lookup(fd);
   struct shim_bo *bo = calloc(1, sizeof(*bo));
   size_t size = align_uintptr(create->size, 4096);

   if (drm_shim_bo_init(bo, size)) {
      free(bo);
      return -ENOMEM;
   }
   /* The kernel gives out cleared pages */
   fallocate(shim_device.mem_fd, FALLOC_FL_PUNCH_HOLE | FALLOC_FL_KEEP_SIZE,
             bo->mem_addr, size);
   memset(mapped + bo->mem_addr / MALI_PAGE_SIZE, 1, size / MALI_PAGE_SIZE);
   create->handle = drm_shim_bo_get_handle(shim_fd, bo);
   create->offset = bo->mem_addr;
   drm_shim_bo_put(bo);
   return 0;
}

static void
bo_free(struct shim_bo *bo)
{
   memset(mapped + bo->mem_addr / MALI_PAGE_SIZE, 0,
          bo->size / MALI_PAGE_SIZE);
}

static int
ioctl_mmap_bo(int fd, unsigned long request, void *arg)
{
   struct drm_panfrost_mmap_bo *mmap_bo = arg;
   struct shim_fd *shim_fd = drm_shim_fd_lookup(fd);
   struct shim_bo *bo = drm_shim_bo_lookup(shim_fd, mmap_bo->handle);

   mmap_bo->offset = drm_shim_bo_get_mmap_offset(shim_fd, bo);
   drm_shim_bo_put(bo);
   return 0;
}

static int
ioctl_get_bo_offset(int fd, unsigned long request, void *arg)
{
   struct drm_panfrost_get_bo_offset *get = arg;
   struct shim_bo *bo = drm_shim_bo_lookup(drm_shim_fd_lookup(fd),
                                           get->handle);

   get->offset = bo->mem_addr;
   drm_shim_bo_put(bo);
   return 0;
}

static int
ioctl_madvise(int fd, unsigned long request, void *arg)
{
   struct drm_panfrost_madvise *madvise = arg;

   madvise->retained = 1;
   return 0;
}

static ioctl_fn_t ioctls[] = {
   [DRM_PANFROST_SUBMIT] = ioctl_submit,
   [DRM_PANFROST_WAIT_BO] = ioctl_noop,
   [DRM_PANFROST_CREATE_BO] = ioctl_create_bo,
   [DRM_PANFROST_MMAP_BO] = ioctl_mmap_bo,
   [DRM_PANFROST_GET_PARAM] = ioctl_get_param,
   [DRM_PANFROST_GET_BO_OFFSET] = ioctl_get_bo_offset,
   [DRM_PANFROST_PERFCNT_ENABLE] = ioctl_noop,
   [DRM_PANFROST_PERFCNT_DUMP] = ioctl_noop,
   [DRM_PANFROST_MADVISE] = ioctl_madvise,
   [DRM_PANFROST_SET_LABEL_BO] = ioctl_noop,
};

void
drm_shim_driver_init(void)
{
   shim_device.version_major = 1;
   shim_device.version_minor = 4;
   shim_device.driver_ioctls = ioctls;
   shim_device.driver_ioctl_count = ARRAY_SIZE(ioctls);
   shim_device.driver_bo_free = bo_free;
   drm_shim_platform_device_setup("panfrost", "/soc/mali",
                                  "arm,mali-bifrost");
}
