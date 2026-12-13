/* Included by the generated RZSEGJ code. Camera transforms are guest 4x4
 * matrices with three basis vectors followed by the world position. */
#pragma once
#include <math.h>
#include <stdint.h>

extern void input_camera_stick(int player, float axes[2]);
extern void input_camera_left_stick(int player, float axes[2]);
extern uint64_t time_base(void);

typedef struct {
    uint64_t tick;
    uint32_t target;
    float yaw, pitch;
} SpeedZoneOrbit;

static float sz_deadzone(float x) {
    const float limit = 0.18f;
    return fabsf(x) > limit ? (x - copysignf(limit, x)) / (1.0f - limit) : 0;
}

static void sz_orbit_update(SpeedZoneOrbit *orbit, uint32_t target, int player, int recenter) {
    const uint64_t now = time_base();
    const double gap = (now - orbit->tick) / 60750000.0;
    const float dt = gap <= 0.2 && orbit->target == target ? fminf((float)gap, 0.05f) : 0;
    if (!dt && (!orbit->tick || gap > 0.2 || orbit->target != target)) {
        orbit->yaw = orbit->pitch = 0;
    }
    orbit->tick = now;
    orbit->target = target;
    float axes[2];
    input_camera_stick(player, axes);
    if (sz_deadzone(axes[0]) == 0 && sz_deadzone(axes[1]) == 0)
        input_camera_left_stick(player, axes);
    const float x = sz_deadzone(axes[0]), y = sz_deadzone(axes[1]);
    if (recenter && x == 0 && y == 0) {
        /* Ease back to the game's chase camera when the stick is released. */
        const float k = fminf(dt * 8, 1);
        orbit->yaw = fabsf(orbit->yaw) < 0.002f ? 0 : orbit->yaw * (1 - k);
        orbit->pitch = fabsf(orbit->pitch) < 0.002f ? 0 : orbit->pitch * (1 - k);
    } else {
        orbit->yaw = remainderf(orbit->yaw + x * 2.4f * dt, 6.283185307f);
        /* Push up to raise the camera; keep the downward arc shallow. */
        orbit->pitch = fminf(0.18f, fmaxf(-0.60f, orbit->pitch - y * dt));
    }
}

static void sz_rotate_camera(uint32_t matrix, const float pivot[3], float yaw, float pitch) {
    const float c = cosf(yaw), s = sinf(yaw), u = cosf(pitch), v = sinf(pitch);
    float rx = single_to_double(rd32(matrix));
    float ry = single_to_double(rd32(matrix + 4));
    float length = hypotf(rx, ry);
    if (!isfinite(length) || length < 0.5f) return;
    rx /= length;
    ry /= length;
    for (unsigned i = 0; i < 4; i++) {
        const uint32_t row = matrix + 16 * i;
        const float *p = i == 3 ? pivot : (const float[3]){0, 0, 0};
        const float x = single_to_double(rd32(row)) - p[0];
        const float y = single_to_double(rd32(row + 4)) - p[1];
        const float z = single_to_double(rd32(row + 8)) - p[2];
        const float dot = rx * x + ry * y;
        const float xp = x * u + ry * z * v + rx * dot * (1 - u);
        const float yp = y * u - rx * z * v + ry * dot * (1 - u);
        const float zp = z * u + (rx * y - ry * x) * v;
        wr32(row, double_to_single(c * xp - s * yp + p[0]));
        wr32(row + 4, double_to_single(s * xp + c * yp + p[1]));
        wr32(row + 8, double_to_single(zp + p[2]));
    }
}

static void sz_garage_apply(uint32_t matrix, const uint32_t shown[16], float yaw, float pitch) {
    /* The preview refresh copied a named stock pose into the same viewport.
       Keep the pose that was actually displayed, including upgrade angles. */
    for (unsigned i = 0; i < 16; i++) wr32(matrix + 4*i, shown[i]);
    if (yaw != 0 || pitch != 0) {
        const float pivot[3] = {0, 0, 0.6f};
        sz_rotate_camera(matrix, pivot, yaw, pitch);
    }
}

static int sz_race_orbit_mode(uint32_t mode, uint16_t event) {
    /* Solo with a ghost has event 2 but switches the live mode to 3. */
    return (event <= 2 && mode == event) || (event == 2 && mode == 3);
}

static int sz_race_pivot(uint32_t racer, uint32_t matrix, float pivot[3]) {
    const uint32_t scene = rd32(0x8030783cu);
    const uint32_t cars = scene ? rd32(scene + 0x3d0) : 0;
    uint32_t node = cars ? rd32(cars + 0xc) : 0;
    for (unsigned i = 0; node && rd32(node) && i < 32; i++, node = rd32(node)) {
        if (rd16(node + 12) != 1) continue;
        const uint32_t car = rd32(node + 16);
        if (!car || rd32(car + 0x5e10) != racer) continue;
        const uint32_t physics = rd32(car + 0x14);
        if (!physics) break;
        float distance_squared = 0;
        for (unsigned axis = 0; axis < 3; axis++) {
            pivot[axis] = single_to_double(rd32(physics + 0xa0 + 4*axis));
            const float distance = single_to_double(rd32(matrix + 0x30 + 4*axis)) - pivot[axis];
            distance_squared += distance * distance;
        }
        pivot[2] += 0.6f;
        /* Don't move a cockpit view or a detached cinematic camera. */
        return isfinite(distance_squared) && distance_squared > 9 && distance_squared < 900;
    }
    return 0;
}
