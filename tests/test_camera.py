import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from camera import _PREVIOUS, _SITES, install_camera_hooks


class CameraTests(unittest.TestCase):
    def test_camera_hooks_are_idempotent(self):
        with tempfile.TemporaryDirectory() as work:
            generated = Path(work)
            source = generated / "part0000.c"
            source.write_text('#include "functions.h"\n' + "".join(site for site, _ in _SITES))
            install_camera_hooks(generated)
            first = source.read_text()
            install_camera_hooks(generated)
            self.assertEqual(source.read_text(), first)
            self.assertEqual(first.count('#include "speedzone_camera.h"'), 1)
            self.assertIn("sz_rotate_camera", (generated / "speedzone_camera.h").read_text())

    def test_upgrades_old_camera_hooks(self):
        with tempfile.TemporaryDirectory() as work:
            generated = Path(work)
            source = generated / "part0000.c"
            source.write_text('#include "functions.h"\n' + "".join(_PREVIOUS.get(site, site) for site, _ in _SITES))
            install_camera_hooks(generated)
            self.assertIn("sz_garage_apply(matrix, shown", source.read_text())
            self.assertNotIn("refresh |= yaw", source.read_text())
            self.assertIn("sz_race_orbit_mode(mode, event)", source.read_text())
            self.assertNotIn("mode <= 2 && mode == event", source.read_text())

    @unittest.skipUnless(shutil.which("cc"), "C compiler unavailable")
    def test_orbit_rotates_around_pivot_and_ignores_stick_drift(self):
        header_dir = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as work:
            src = Path(work) / "camera.c"
            binary = Path(work) / "camera"
            src.write_text(r"""
#include <stdint.h>
#include <string.h>
static float matrix[16];
static float stick[2];
static float left[2];
static uint64_t ticks = 1;
uint64_t time_base(void) { return ticks; }
void input_camera_stick(int player, float axes[2]) {
    (void)player; memcpy(axes, stick, sizeof stick);
}
void input_camera_left_stick(int player, float axes[2]) {
    (void)player; memcpy(axes, left, sizeof left);
}
static uint32_t rd32(uint32_t address) { uint32_t u; memcpy(&u, matrix + address/4, 4); return u; }
static uint16_t rd16(uint32_t address) { return (uint16_t)rd32(address); }
static void wr32(uint32_t address, uint32_t u) { memcpy(matrix + address/4, &u, 4); }
static double single_to_double(uint32_t bits) { float f; memcpy(&f, &bits, 4); return f; }
static uint32_t double_to_single(double d) { float f = d; uint32_t u; memcpy(&u, &f, 4); return u; }
#include "camera.h"
int main(void) {
    if (!sz_race_orbit_mode(0, 0) || !sz_race_orbit_mode(1, 1)
        || !sz_race_orbit_mode(2, 2) || !sz_race_orbit_mode(3, 2)
        || sz_race_orbit_mode(3, 1) || sz_race_orbit_mode(4, 2)
        || sz_race_orbit_mode(3, 3)) return 9;
    const float basis[16] = {1,0,0,0, 0,1,0,0, 0,0,1,0, 6,3,2,1};
    const float pivot[3] = {2,3,2};
    memcpy(matrix, basis, sizeof matrix);
    sz_rotate_camera(0, pivot, 1.570796327f, 0);
    if (fabsf(matrix[12] - 2) > 0.0001f || fabsf(matrix[13] - 7) > 0.0001f
        || fabsf(matrix[14] - 2) > 0.0001f || fabsf(matrix[1] - 1) > 0.0001f) return 1;
    SpeedZoneOrbit orbit = {0};
    stick[0] = 0.1f;
    sz_orbit_update(&orbit, 1, 0, 0);
    ticks += 1012500; sz_orbit_update(&orbit, 1, 0, 0);
    if (orbit.yaw != 0) return 2;
    stick[0] = 1;
    stick[1] = 1;
    ticks += 1012500; sz_orbit_update(&orbit, 1, 0, 0);
    float yaw = orbit.yaw;
    if (yaw <= 0 || orbit.pitch >= 0) return 3;
    stick[0] = stick[1] = 0;
    ticks += 1012500; sz_orbit_update(&orbit, 1, 0, 1);
    if (orbit.yaw >= yaw) return 4;
    ticks += 1012500; sz_orbit_update(&orbit, 2, 0, 1);
    if (orbit.yaw != 0) return 5;
    left[0] = -1;
    ticks += 1012500; sz_orbit_update(&orbit, 2, 0, 0);
    if (orbit.yaw >= 0) return 6;
    yaw = orbit.yaw;
    stick[0] = 1;
    ticks += 1012500; sz_orbit_update(&orbit, 2, 0, 0);
    if (orbit.yaw <= yaw) return 7;

    /* A stock refresh reset the matrix. At zero steering we must retain the
       upgrade view exactly, and at nonzero steering rotate from that view. */
    const float upgrade[16] = {0,1,0,0, -1,0,0,0, 0,0,1,0, 0,8,2,1};
    uint32_t shown[16];
    memcpy(shown, upgrade, sizeof shown);
    memcpy(matrix, basis, sizeof matrix);
    sz_garage_apply(0, shown, 0, 0);
    if (memcmp(matrix, upgrade, sizeof matrix)) return 8;
    memcpy(matrix, basis, sizeof matrix);
    sz_garage_apply(0, shown, 1.570796327f, 0);
    return fabsf(matrix[12] + 8) > 0.0001f || fabsf(matrix[13]) > 0.0001f;
}
""")
            subprocess.run(["cc", "-I", header_dir, src, "-o", binary, "-lm"], check=True)
            subprocess.run([binary], check=True)
