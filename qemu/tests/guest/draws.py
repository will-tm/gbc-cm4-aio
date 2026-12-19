#!/usr/bin/env python3
"""GLES3 draws that use vertex and instance numbers, instanced attributes,
base vertices and instances, and per-vertex point sizes, drawn by Mesa on the
guest's V3D and compared with the picture they must give: run it on a booted
guest (python3 draws.py); it prints each case and RESULT PASS or FAIL."""
import ctypes as C
import os
import sys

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
egl.eglGetProcAddress.restype = C.c_void_p
egl.eglGetProcAddress.argtypes = [C.c_char_p]
gl.glCreateShader.restype = C.c_uint
gl.glCreateProgram.restype = C.c_uint
gl.glGetString.restype = C.c_char_p

fd = os.open('/dev/dri/renderD128', os.O_RDWR)
dpy = egl.eglGetPlatformDisplay(0x31D7, gbm.gbm_create_device(fd), None)
assert egl.eglInitialize(dpy, None, None)
egl.eglBindAPI(0x30A0)
cfg, n = C.c_void_p(), C.c_int()
assert egl.eglChooseConfig(dpy, (C.c_int * 5)(0x3040, 0x40, 0x3038, 0, 0), C.byref(cfg), 1, C.byref(n)) and n.value
ctx = egl.eglCreateContext(dpy, cfg, None, (C.c_int * 3)(0x3098, 3, 0x3038))
assert ctx and egl.eglMakeCurrent(dpy, None, None, ctx)
print('renderer', gl.glGetString(0x1F01).decode())
extensions = gl.glGetString(0x1F03).decode().split()

W = H = 128     # several tiles
CELL = 16       # an 8x8 grid of cells

fbo, rb = C.c_uint(), C.c_uint()
gl.glGenFramebuffers(1, C.byref(fbo))
gl.glBindFramebuffer(0x8D40, fbo)
gl.glGenRenderbuffers(1, C.byref(rb))
gl.glBindRenderbuffer(0x8D41, rb)
gl.glRenderbufferStorage(0x8D41, 0x8058, W, H)  # RGBA8
gl.glFramebufferRenderbuffer(0x8D40, 0x8CE0, 0x8D41, rb)
assert gl.glCheckFramebufferStatus(0x8D40) == 0x8CD5
gl.glViewport(0, 0, W, H)

# A cell of the grid from a corner (0 or 1, 0 or 1), its colour from its number
COMMON = '''#version 300 es
precision highp float;
precision highp int;
vec4 at(int cell, vec2 corner, float z) {
    return vec4((vec2(cell % 8, cell / 8) + corner) / 4.0 - 1.0, z, 1.0);
}
vec3 colour(int cell) {
    return vec3(cell % 8 + 1, cell / 8 + 1, 8) / 8.0;
}
vec2 corner(int v) { return vec2(v & 1, v >> 1); }
flat out vec3 c;
'''
FRAGMENT = '''#version 300 es
precision highp float;
flat in vec3 c;
out vec4 f;
void main() { f = vec4(c, 1.0); }'''


def colour(cell):
    return [round(v * 255 / 8) for v in (cell % 8 + 1, cell // 8 + 1, 8)]


def program(main, names=()):
    p = gl.glCreateProgram()
    for kind, src in ((0x8B31, COMMON + main), (0x8B30, FRAGMENT)):
        s = gl.glCreateShader(kind)
        gl.glShaderSource(s, 1, C.byref(C.c_char_p(src.encode())), None)
        gl.glCompileShader(s)
        ok, log = C.c_int(), C.create_string_buffer(2000)
        gl.glGetShaderiv(s, 0x8B81, C.byref(ok))
        gl.glGetShaderInfoLog(s, 2000, None, log)
        assert ok.value, log.value.decode()
        gl.glAttachShader(p, s)
    for i, name in enumerate(names):
        gl.glBindAttribLocation(p, i, name.encode())
    gl.glLinkProgram(p)
    gl.glUseProgram(p)


def attribute(i, data, size, divisor=0):
    b = C.c_uint()
    gl.glGenBuffers(1, C.byref(b))
    gl.glBindBuffer(0x8892, b)
    array = (C.c_float * len(data))(*data)
    gl.glBufferData(0x8892, C.c_ssize_t(C.sizeof(array)), array, 0x88E4)
    gl.glEnableVertexAttribArray(i)
    gl.glVertexAttribPointer(i, size, 0x1406, 0, 0, None)
    gl.glVertexAttribDivisor(i, divisor)


def elements(values):
    b = C.c_uint()
    gl.glGenBuffers(1, C.byref(b))
    gl.glBindBuffer(0x8893, b)
    array = (C.c_ushort * len(values))(*values)
    gl.glBufferData(0x8893, C.c_ssize_t(C.sizeof(array)), array, 0x88E4)


def entry(name):
    f = C.CFUNCTYPE(None, *[C.c_uint] * 4 if 'Arrays' in name else
                    [C.c_uint, C.c_int, C.c_uint, C.c_void_p], C.c_uint if 'Arrays' in name else C.c_int)
    return f(egl.eglGetProcAddress(name.encode()))


def check(name, draw, expected):
    """expected: pixel (x, y) to its colour, None for the background"""
    gl.glClearColor(C.c_float(0), C.c_float(0), C.c_float(0), C.c_float(0))
    gl.glClear(0x4000)
    draw()
    px = (C.c_ubyte * (W * H * 4))()
    gl.glReadPixels(0, 0, W, H, 0x1908, 0x1401, px)
    error, bad = gl.glGetError(), 0
    for y in range(H):
        for x in range(W):
            want = expected(x, y)
            got = list(px[(y * W + x) * 4:(y * W + x) * 4 + 4])
            want = [0] * 4 if want is None else want + [255]
            if any(abs(a - b) > 1 for a, b in zip(got, want)):
                if bad < 3:
                    print(f'  {name} ({x},{y}) expected {want} got {got}')
                bad += 1
    print(f'{name}: {bad} wrong, GL error {error:#x}')
    for i in range(4):
        gl.glDisableVertexAttribArray(i)
        gl.glVertexAttribDivisor(i, 0)
    return bad + bool(error)


def cells(numbers):
    return lambda x, y: colour(y // CELL * 8 + x // CELL) if y // CELL * 8 + x // CELL in numbers else None


CORNERS = [0, 0, 1, 0, 0, 1, 1, 1]
fails = 0

program('void main() { int q = gl_VertexID / 6; int k = gl_VertexID % 6; c = colour(q);'
        ' gl_Position = at(q, corner(k < 3 ? k : 6 - k), 0.0); }')
fails += check('vertex numbers', lambda: gl.glDrawArrays(4, 6, 6 * 62), cells(range(1, 63)))

program('void main() { c = colour(gl_InstanceID); gl_Position = at(gl_InstanceID, corner(gl_VertexID), 0.0); }')
fails += check('instance numbers', lambda: gl.glDrawArraysInstanced(5, 0, 4, 64), cells(range(64)))

program('void main() { c = colour(gl_InstanceID * 3); vec2 k = corner(gl_VertexID);'
        ' gl_Position = at(gl_InstanceID * 3, k, k.x * 2.0); }')
fails += check('instances across the far plane', lambda: gl.glDrawArraysInstanced(5, 0, 4, 20),
               lambda x, y: cells(range(0, 60, 3))(x, y) if x % CELL < CELL // 2 else None)

program('in vec2 k; in float cell; in float row; void main() { int n = int(cell) + 8 * int(row);'
        ' c = colour(n); gl_Position = at(n, k, 0.0); }', ('k', 'cell', 'row'))
attribute(0, CORNERS, 2)
attribute(1, [0, 2, 4, 6] * 8, 1, 1)
attribute(2, range(8), 1, 4)
fails += check('attribute divisors', lambda: gl.glDrawArraysInstanced(5, 0, 4, 32), cells(range(0, 64, 2)))

program('in vec2 k; void main() { c = colour(gl_InstanceID); gl_Position = at(gl_InstanceID, k, 0.0); }', ('k',))
attribute(0, CORNERS, 2)
elements([0, 1, 2, 2, 1, 3] * 60)
fails += check('long indexed instances', lambda: gl.glDrawElementsInstanced(4, 360, 0x1403, None, 5), cells(range(5)))

if 'GL_OES_draw_elements_base_vertex' in extensions:
    program('in vec2 k; void main() { c = colour(gl_VertexID / 4); gl_Position = at(gl_VertexID / 4, k, 0.0); }', ('k',))
    attribute(0, CORNERS * 10, 2)
    elements([0, 1, 2, 2, 1, 3])
    draw = entry('glDrawElementsBaseVertexOES')

    def based():
        draw(4, 6, 0x1403, None, 36)
        gl.glDrawElements(4, 6, 0x1403, None)   # the base is for one draw only
    fails += check('base vertex', based, cells([0, 9]))
else:
    print('base vertex: no extension')

if 'GL_EXT_base_instance' in extensions:
    program('in vec2 k; in float cell; void main() { c = colour(int(cell)); gl_Position = at(int(cell), k, 0.0); }',
            ('k', 'cell'))
    attribute(0, CORNERS, 2)
    attribute(1, range(64), 1, 1)
    draw_instances = entry('glDrawArraysInstancedBaseInstanceEXT')
    fails += check('base instance', lambda: draw_instances(5, 0, 4, 10, 20), cells(range(20, 30)))
else:
    print('base instance: no extension')

program('void main() { c = colour(gl_VertexID); gl_PointSize = float(2 + 2 * (gl_VertexID % 8));'
        ' gl_Position = at(gl_VertexID, vec2(0.5), 0.0); }')


def points(x, y):
    half = 1 + x // CELL
    inside = all(-half <= v % CELL - CELL // 2 < half for v in (x, y))
    return cells(range(64))(x, y) if inside else None


fails += check('point sizes', lambda: gl.glDrawArrays(0, 0, 64), points)
print('RESULT', 'FAIL' if fails else 'PASS')
sys.exit(1 if fails else 0)
