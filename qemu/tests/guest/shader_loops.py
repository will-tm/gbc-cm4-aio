#!/usr/bin/env python3
"""Long fragment shaders on the guest's V3D, through Mesa.

python3 shader_loops.py loop: six 1024x1024 jobs of a 200-iteration loop,
which must render the loop's value without a GPU reset.
python3 shader_loops.py hang: one job whose loop does not end in time; the
kernel resets the GPU and later jobs must still render. Run it with
--no-host-gpu only: on the host GPU the loop would stall the host's GPU.
Either prints RESULT PASS or FAIL."""
import ctypes as C
import os
import subprocess
import sys
import time

egl = C.CDLL('libEGL.so.1')
gl = C.CDLL('libGLESv2.so.2')
gbm = C.CDLL('libgbm.so.1')
gbm.gbm_create_device.restype = C.c_void_p
gbm.gbm_create_device.argtypes = [C.c_int]
egl.eglGetPlatformDisplay.restype = C.c_void_p
egl.eglGetPlatformDisplay.argtypes = [C.c_uint, C.c_void_p, C.c_void_p]
egl.eglCreateContext.restype = C.c_void_p
egl.eglCreateContext.argtypes = [C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p]
egl.eglMakeCurrent.argtypes = [C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p]
egl.eglInitialize.argtypes = [C.c_void_p, C.c_void_p, C.c_void_p]
egl.eglChooseConfig.argtypes = [C.c_void_p, C.c_void_p, C.c_void_p, C.c_int, C.c_void_p]
egl.eglBindAPI.argtypes = [C.c_uint]
gl.glCreateShader.restype = C.c_uint
gl.glCreateProgram.restype = C.c_uint
gl.glGetUniformLocation.restype = C.c_int

fd = os.open('/dev/dri/renderD128', os.O_RDWR)
dpy = egl.eglGetPlatformDisplay(0x31D7, gbm.gbm_create_device(fd), None)
assert egl.eglInitialize(dpy, None, None)
egl.eglBindAPI(0x30A0)
cfg, n = C.c_void_p(), C.c_int()
assert egl.eglChooseConfig(dpy, (C.c_int * 5)(0x3040, 4, 0x3038, 0, 0), C.byref(cfg), 1, C.byref(n))
ctx = egl.eglCreateContext(dpy, cfg, None, (C.c_int * 3)(0x3098, 2, 0x3038))
assert ctx and egl.eglMakeCurrent(dpy, None, None, ctx)


def program(fs):
    p = gl.glCreateProgram()
    for kind, src in ((0x8B31, 'attribute vec4 pos; void main() { gl_Position = pos; }'),
                      (0x8B30, fs)):
        s = gl.glCreateShader(kind)
        b = C.c_char_p(src.encode())
        gl.glShaderSource(s, 1, C.byref(b), None)
        gl.glCompileShader(s)
        gl.glAttachShader(p, s)
    gl.glBindAttribLocation(p, 0, b'pos')
    gl.glLinkProgram(p)
    return p


HANG = len(sys.argv) > 1 and sys.argv[1] == 'hang'
LOOPS = 100000000 if HANG else 200
heavy = program('precision highp float; uniform float k; void main() { float a = k / 8.0;'
                f' for (int i = 0; i < {LOOPS}; i++) {{ if (a > 1e30) break; a = a * 0.98 + 0.01; }}'
                ' gl_FragColor = vec4(a, a, a, 1.0); }')
plain = program('precision mediump float; uniform vec4 c; void main() { gl_FragColor = c; }')


def target(size):
    fbo, rb = C.c_uint(), C.c_uint()
    gl.glGenFramebuffers(1, C.byref(fbo))
    gl.glBindFramebuffer(0x8D40, fbo)
    gl.glGenRenderbuffers(1, C.byref(rb))
    gl.glBindRenderbuffer(0x8D41, rb)
    gl.glRenderbufferStorage(0x8D41, 0x8058, size, size)
    gl.glFramebufferRenderbuffer(0x8D40, 0x8CE0, 0x8D41, rb)
    gl.glViewport(0, 0, size, size)


quad = (C.c_float * 8)(-1, -1, 1, -1, -1, 1, 1, 1)
gl.glEnableVertexAttribArray(0)
gl.glVertexAttribPointer(0, 2, 0x1406, 0, 0, quad)


def resets():
    out = subprocess.run(['dmesg'], capture_output=True, text=True).stdout
    return out.count('Resetting GPU')


before = resets()
target(1024)
gl.glUseProgram(heavy)
t0 = time.time()
JOBS = 1 if HANG else 6
for i in range(JOBS):
    gl.glUniform1f(gl.glGetUniformLocation(heavy, b'k'), C.c_float(i))
    gl.glDrawArrays(5, 0, 4)
    gl.glFlush()
gl.glFinish()
hp = (C.c_ubyte * 4)()
gl.glReadPixels(512, 512, 1, 1, 0x1908, 0x1401, hp)
want = round((0.5 + ((JOBS - 1) / 8 - 0.5) * 0.98 ** 200) * 255)
print(f'heavy jobs done in {time.time() - t0:.1f} s, resets {resets() - before}, pixel {list(hp)} want {want}')

# Afterwards plain jobs must render
target(64)
gl.glUseProgram(plain)
bad = 0
for i, col in enumerate([(1, 0, 0, 1), (0, 1, 0, 1), (0, 0, 1, 1)]):
    gl.glUniform4f(gl.glGetUniformLocation(plain, b'c'), *[C.c_float(v) for v in col])
    gl.glDrawArrays(5, 0, 4)
    px = (C.c_ubyte * 4)()
    gl.glReadPixels(32, 32, 1, 1, 0x1908, 0x1401, px)
    if list(px) != [int(v * 255) for v in col]:
        bad += 1
        print('after:', list(px), 'expected', col)
if HANG:
    bad += resets() == before
else:
    bad += resets() != before or list(hp) != [want, want, want, 255]
print('RESULT', 'FAIL' if bad else 'PASS', 'resets', resets() - before)
