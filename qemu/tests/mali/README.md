# Mali-G52 model tests

`panfrost_model.c` runs Mesa's `panfrost` driver on the GPU model in
`qemu-src/hw/display/mali/` inside one process, without a virtual machine:
Mesa's drm-shim answers the kernel driver's ioctls. `run_deqp.py` runs dEQP
case lists on it, several processes at a time.

Copy `panfrost_model.c` to `src/panfrost/drm-shim/` in a Mesa tree for Linux
on a little-endian host (26.2.5 works), and add this to the `meson.build`
there, with the model's path:

```meson
model_dir = '/path/to/qemu-src/hw/display/mali'
shared_library(
  'panfrost_model_drm_shim',
  ['panfrost_model.c'] +
    run_command('sh', '-c', 'ls ' + model_dir + '/*.c',
                check : true).stdout().strip().split('\n'),
  include_directories: [inc_include, inc_src],
  c_args: ['-I' + model_dir, '-O2', '-std=gnu11'],
  dependencies: [dep_drm_shim, dep_thread, dep_m],
)
```

Configure Mesa with `-Dgallium-drivers=panfrost,llvmpipe,softpipe
-Dvulkan-drivers= -Dplatforms= -Dglx=disabled -Dtools=panfrost,drm-shim` and
preload the library into a dEQP built for the surfaceless
platform. `run_deqp.py` takes the command to run and the case lists:

```sh
python3 run_deqp.py ./deqp-gles31 gles31-main.txt -j 14 -o result.csv \
    --fails MESA/src/panfrost/ci/panfrost-g52-fails.txt
```

`./deqp-gles31` here is a wrapper that sets `LD_PRELOAD`. `--timeout 400`
gives `fbo.no_attachments.maximums.all` the time it needs.

| Variable | Effect |
|---|---|
| `MALI_WORKERS=N` | threads that shade, 1 to 12 |
| `MALI_PAUSE=1` | soft-stops every job chain repeatedly and resumes it |
| `MALI_TRACE=1` | logs jobs |
| `MALI_ABORT=1` | aborts at the first GPU page fault, for a backtrace |
