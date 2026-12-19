#!/usr/bin/env python3
"""GLES2 triangles across the clip planes, drawn by Mesa on the guest's V3D
and checked against a homogeneous rasterizer: run it on a booted guest
(python3 clip.py); it prints each case and RESULT PASS or FAIL."""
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
gl.glCreateShader.restype = C.c_uint
gl.glCreateProgram.restype = C.c_uint
gl.glGetString.restype = C.c_char_p

fd = os.open('/dev/dri/renderD128', os.O_RDWR)
dev = gbm.gbm_create_device(fd)
dpy = egl.eglGetPlatformDisplay(0x31D7, dev, None)
assert egl.eglInitialize(dpy, None, None)
egl.eglBindAPI(0x30A0)
attrs = (C.c_int * 5)(0x3040, 4, 0x3038, 0, 0)  # RENDERABLE_TYPE ES2
cfg = C.c_void_p()
n = C.c_int()
assert egl.eglChooseConfig(dpy, attrs, C.byref(cfg), 1, C.byref(n)) and n.value
ctx = egl.eglCreateContext(dpy, cfg, None, (C.c_int * 3)(0x3098, 2, 0x3038))
assert ctx and egl.eglMakeCurrent(dpy, None, None, ctx)
print('renderer', gl.glGetString(0x1F01).decode())

W = H = 64


def shader(kind, src):
    s = gl.glCreateShader(kind)
    b = C.c_char_p(src.encode())
    gl.glShaderSource(s, 1, C.byref(b), None)
    gl.glCompileShader(s)
    ok = C.c_int()
    gl.glGetShaderiv(s, 0x8B81, C.byref(ok))
    assert ok.value, src
    return s


prog = gl.glCreateProgram()
gl.glAttachShader(prog, shader(0x8B31, 'attribute vec4 pos; attribute vec3 col; '
                               'varying vec3 v; void main() { gl_Position = pos; v = col; }'))
gl.glAttachShader(prog, shader(0x8B30, 'precision highp float; varying vec3 v; '
                               'void main() { gl_FragColor = vec4(v, 1.0); }'))
gl.glBindAttribLocation(prog, 0, b'pos')
gl.glBindAttribLocation(prog, 1, b'col')
gl.glLinkProgram(prog)
gl.glUseProgram(prog)

fbo, rb = C.c_uint(), C.c_uint()
gl.glGenFramebuffers(1, C.byref(fbo))
gl.glBindFramebuffer(0x8D40, fbo)
gl.glGenRenderbuffers(1, C.byref(rb))
gl.glBindRenderbuffer(0x8D41, rb)
gl.glRenderbufferStorage(0x8D41, 0x8058, W, H)  # RGBA8
gl.glFramebufferRenderbuffer(0x8D40, 0x8CE0, 0x8D41, rb)
assert gl.glCheckFramebufferStatus(0x8D40) == 0x8CD5
gl.glViewport(0, 0, W, H)

COLS = [(1, 0, 0), (0, 1, 0), (0, 0, 1)]


def solve(m, r):
    # 3x3 Cramer
    def det(a):
        return (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1]) -
                a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0]) +
                a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))
    d = det(m)
    if abs(d) < 1e-12:
        return None
    out = []
    for c in range(3):
        mc = [row[:] for row in m]
        for i in range(3):
            mc[i][c] = r[i]
        out.append(det(mc) / d)
    return out


def reference(verts, x, y):
    m = [[v[0] - x * v[3] for v in verts],
         [v[1] - y * v[3] for v in verts],
         [1, 1, 1]]
    lam = solve(m, [0, 0, 1])
    if lam is None:
        return None, 0
    w = sum(l * v[3] for l, v in zip(lam, verts))
    if w <= 0:
        return None, 0
    z = sum(l * v[2] for l, v in zip(lam, verts)) / w
    margin = min(min(lam) * 8, w * 8, 1 - abs(z))
    if min(lam) < 0 or abs(z) > 1:
        return None, margin
    return tuple(sum(l * c[k] for l, c in zip(lam, COLS)) for k in range(3)), margin


def run(name, verts):
    data = (C.c_float * 21)(*[f for v, c in zip(verts, COLS) for f in (*v, *c)])
    gl.glClearColor(0, 0, 0, 0)
    gl.glClear(0x4000)
    gl.glEnableVertexAttribArray(0)
    gl.glEnableVertexAttribArray(1)
    gl.glVertexAttribPointer(0, 4, 0x1406, 0, 28, data)
    gl.glVertexAttribPointer(1, 3, 0x1406, 0, 28, C.byref(data, 16))
    gl.glDrawArrays(4, 0, 3)
    px = (C.c_ubyte * (W * H * 4))()
    gl.glReadPixels(0, 0, W, H, 0x1908, 0x1401, px)
    bad = checked = drawn = 0
    for py in range(H):
        for pxx in range(W):
            x = (pxx + 0.5) / W * 2 - 1
            y = (py + 0.5) / H * 2 - 1
            exp, margin = reference(verts, x, y)
            got = px[(py * W + pxx) * 4:(py * W + pxx) * 4 + 4]
            if got[3]:
                drawn += 1
            if abs(margin) < 0.05:
                continue    # too close to an edge to call
            checked += 1
            if exp is None:
                ok = got[3] == 0
            else:
                ok = got[3] == 255 and all(abs(g - e * 255) <= 3 for g, e in zip(got[:3], exp))
            if not ok:
                if bad < 4:
                    print(f'  {name} ({pxx},{py}) expected {exp} got {list(got)}')
                bad += 1
    print(f'{name}: {drawn} drawn, {checked} checked, {bad} wrong')
    return bad


fails = 0
fails += run('inside', [(-1, -1, 0, 1), (1, -1, 0, 1), (0, 1, 0, 1)])
fails += run('far plane', [(-1, -1, 0, 1), (1, -1, 0, 1), (0, 1, 2, 1)])
fails += run('near plane', [(-1, -1, -0.5, 1), (1, -1, -0.5, 1), (0, 1, -3, 1)])
fails += run('behind the eye', [(-1, -1, 0, 1), (1, -1, 0, 1), (0, 3, 0, -1)])
fails += run('guard band', [(-1, -1, 0, 1), (1, -1, 0, 1), (0, 1e6, 0, 1)])
fails += run('perspective', [(-2, -2, 0.5, 2), (0.5, -0.5, 0, 0.5), (0, 4, 1, 4)])
print('RESULT', 'FAIL' if fails else 'PASS')
sys.exit(1 if fails else 0)
