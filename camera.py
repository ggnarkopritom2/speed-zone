"""Install the RZSEGJ camera hooks in the translated title."""

import hashlib
from pathlib import Path

from gameplay import insert


_HEADER = Path(__file__).with_name("camera.h")
_PREVIOUS_GARAGE = (
    insert(
        "void f_801c0ae4(void) { POLL();\n",
        "{ uint32_t e = (cpu.r[1] + -32); wr32s(e, cpu.r[1]); cpu.r[1] = e; }\n",
        """static SpeedZoneOrbit orbit;
float yaw = 0, pitch = 0;
int refresh = 0;
const uint32_t shop = cpu.r[3];
if (rd32(shop + 0x6e0) == 13 && rd32(shop + 0x72c)) {
    refresh = orbit.yaw != 0 || orbit.pitch != 0;
    sz_orbit_update(&orbit, rd32(shop + 0x70c), 0, 0);
    yaw = orbit.yaw;
    pitch = orbit.pitch;
    refresh |= yaw != 0 || pitch != 0;
} else {
    orbit = (SpeedZoneOrbit){0};
}
""",
    ),
    insert(
        " if (1) { cpu.lr = 0x801c0b14u; f_800c7f18(); }\n",
        "cpu.cr[0] = cr_compare((int32_t)cpu.r[3], 0);\n",
        """if (refresh && !rd8(shop + 0x738)) {
    cpu.r[3] = 1;   /* Refresh the preview also when its stock animation is idle. */
}
""",
    ),
    (
        "cpu.r[4] = cpu.r[6] + (uint32_t)(544);\n"
        " if (1) { cpu.lr = 0x801c0c28u; f_800ef3d0(); }\nL_801c0c28:;\n",
        """cpu.r[4] = cpu.r[6] + (uint32_t)(544);
 const uint32_t view = cpu.r[3];
 if (1) { cpu.lr = 0x801c0c28u; f_800ef3d0(); }
 if (cpu.r[3] && (yaw != 0 || pitch != 0)) {
    const float pivot[3] = {0, 0, 0.6f};
    sz_rotate_camera(view + 0x1c + 0x50, pivot, yaw, pitch);
 }
L_801c0c28:;
""",
    ),
)
_GARAGE = (
    insert(
        "void f_801c0ae4(void) { POLL();\n",
        "{ uint32_t e = (cpu.r[1] + -32); wr32s(e, cpu.r[1]); cpu.r[1] = e; }\n",
        """static SpeedZoneOrbit orbit;
static int manual;
float yaw = 0, pitch = 0;
const uint32_t shop = cpu.r[3];
if (rd32(shop + 0x6e0) == 13 && rd32(shop + 0x72c) && !rd8(shop + 0x738)) {
    const uint32_t target = rd32(shop + 0x70c);
    const uint32_t previous_target = orbit.target;
    const uint64_t previous_tick = orbit.tick;
    const float previous_yaw = orbit.yaw, previous_pitch = orbit.pitch;
    sz_orbit_update(&orbit, target, 0, 0);
    if (previous_target != target) manual = 0;
    if (previous_target == target && orbit.tick - previous_tick <= 12150000u) {
        yaw = remainderf(orbit.yaw - previous_yaw, 6.283185307f);
        pitch = orbit.pitch - previous_pitch;
    }
    if (yaw != 0 || pitch != 0) manual = 1;
} else {
    /* A new shop animation gets control back. */
    orbit = (SpeedZoneOrbit){0};
    manual = 0;
}
const int refresh = manual;
""",
    ),
    _PREVIOUS_GARAGE[1],
    (
        "cpu.r[4] = cpu.r[6] + (uint32_t)(544);\n"
        " if (1) { cpu.lr = 0x801c0c28u; f_800ef3d0(); }\nL_801c0c28:;\n",
        """cpu.r[4] = cpu.r[6] + (uint32_t)(544);
 const uint32_t matrix = cpu.r[3] + 0x1c + 0x50;
 uint32_t shown[16];
 if (refresh)
    for (unsigned i = 0; i < 16; i++) shown[i] = rd32(matrix + 4*i);
 if (1) { cpu.lr = 0x801c0c28u; f_800ef3d0(); }
 if (cpu.r[3] && refresh) sz_garage_apply(matrix, shown, yaw, pitch);
L_801c0c28:;
""",
    ),
)
_RACE = (
    insert(
        "void f_80133bb4(void) { POLL();\n",
        "{ uint32_t e = (cpu.r[1] + -128); wr32s(e, cpu.r[1]); cpu.r[1] = e; }\n",
        """static SpeedZoneOrbit orbit;
uint32_t orbit_matrix = 0, stock_matrix[16];
""",
    ),
    insert(
        "L_80133e6c:;\n",
        "cpu.f[1] = cpu.f[31];\ncpu.r[3] = cpu.r[30] | cpu.r[30];\n",
        """{
    const uint32_t racer = cpu.r[31], view = cpu.r[29];
    const uint32_t race_flags = rd32(0x80308064u);
    const uint32_t mode = rd32(0x80308098u);
    const uint16_t event = rd16(0x80308094u);
    /* A live local player in Solo/Race/Battle, excluding pause and transitions.
       The live event initializes mode from event; special viewing modes change it. */
    if (racer && rd8(racer + 0x2ca) == 0 && rd32(racer + 0x234) == 0
        && (race_flags & 0x0010c001u) == 0x00100000u && sz_race_orbit_mode(mode, event)) {
        sz_orbit_update(&orbit, racer, 0, 1);
        if (orbit.yaw != 0 || orbit.pitch != 0) {
            float pivot[3];
            if (sz_race_pivot(racer, view + 0x50, pivot)) {
                orbit_matrix = view + 0x50;
                for (unsigned i = 0; i < 16; i++) stock_matrix[i] = rd32(orbit_matrix + 4*i);
                sz_rotate_camera(orbit_matrix, pivot, orbit.yaw, orbit.pitch);
            }
        }
    } else {
        orbit = (SpeedZoneOrbit){0};
    }
}
""",
    ),
    insert(
        " if (1) { cpu.lr = 0x80133ed0u; f_8013397c(); }\n",
        "L_80133ed0:;\n",
        """if (orbit_matrix)
    for (unsigned i = 0; i < 16; i++) wr32(orbit_matrix + 4*i, stock_matrix[i]);
""",
    ),
)
_SITES = _GARAGE + _RACE
_PREVIOUS = dict(_PREVIOUS_GARAGE)
_PREVIOUS[_RACE[1][0]] = _RACE[1][1].replace(
    "sz_race_orbit_mode(mode, event)", "mode <= 2 && mode == event"
)


def install_camera_hooks(generated):
    header_text = _HEADER.read_text()
    include = '#include "speedzone_camera.h"'
    marked_include = f"{include} /* {hashlib.sha256(header_text.encode()).hexdigest()[:16]} */"
    for original, hook in _SITES:
        legacy = _PREVIOUS.get(original)
        forms = tuple(dict.fromkeys(x for x in (original, hook, legacy) if x))
        matches = []
        for path in sorted(generated.glob("part*.c")):
            text = path.read_text()
            for form in forms:
                matches.extend((path, text, form) for _ in range(text.count(form)))
        if len(matches) != 1:
            raise ValueError(f"Не найдена точка камеры RZSEGJ: {original.splitlines()[0]}")
        path, original_text, found = matches[0]
        updated = original_text.replace(found, hook) if found != hook else original_text
        if include in updated:
            previous = next(line for line in updated.splitlines() if line.startswith(include))
            updated = updated.replace(previous, marked_include, 1)
        else:
            updated = updated.replace('#include "functions.h"\n',
                                      f'#include "functions.h"\n{marked_include}\n', 1)
        if original_text != updated:
            path.write_text(updated)
    header = generated / "speedzone_camera.h"
    if not header.exists() or header.read_text() != header_text:
        header.write_text(header_text)
