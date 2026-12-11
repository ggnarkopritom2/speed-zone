import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from gameplay import HOOKS, _SINGLE_SKIN_HOOKS, gameplay_env, install_hooks


class GameplayTests(unittest.TestCase):
    def config(self, settings):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "gameplay.ini"
            path.write_text("[gameplay]\n" + settings)
            return gameplay_env(path)

    def test_stock(self):
        self.assertEqual(self.config(""), {
            "SPEEDZONE_BATTLE_SECONDS": "", "SPEEDZONE_AI_UPGRADES": "",
        })

    def test_override(self):
        self.assertEqual(self.config("battle_seconds = 240\nai_difficulty = hard\n"), {
            "SPEEDZONE_BATTLE_SECONDS": "240", "SPEEDZONE_AI_UPGRADES": "2",
        })

    def test_invalid_settings(self):
        for setting in ("battle_seconds = 901", "battle_seconds = -10",
                        "ai_difficulty = 4", "battle_seconds = 60.5", "typo = true"):
            with self.subTest(setting=setting), self.assertRaises(ValueError):
                self.config(setting)

    def test_hooks_are_idempotent(self):
        with tempfile.TemporaryDirectory() as work:
            directory = Path(work)
            path = directory / "part0000.c"
            path.write_text("".join(site for site, _ in HOOKS))
            install_hooks(directory)
            first = path.read_text()
            install_hooks(directory)
            self.assertEqual(path.read_text(), first)
            for site, hook in HOOKS:
                self.assertNotIn(site, first)
                self.assertIn(hook, first)

    def test_upgrades_single_livery_hooks(self):
        with tempfile.TemporaryDirectory() as work:
            directory = Path(work)
            path = directory / "part0000.c"
            legacy = dict(_SINGLE_SKIN_HOOKS)
            path.write_text("".join(legacy.get(site, site) for site, _ in HOOKS))
            install_hooks(directory)
            for _, hook in HOOKS:
                self.assertIn(hook, path.read_text())
            self.assertNotIn('"AIRaceGre_G"', path.read_text())

    @unittest.skipUnless(shutil.which("cc"), "C compiler unavailable")
    def test_float_swap_preserves_asset_bytes_under_flush_to_zero(self):
        _, swap = HOOKS[0]
        # Model the volatile float registers and the dangerous conversion as
        # zero; the patched staging write must use the four raw guest bytes.
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "swap.c"
            sample = Path(work) / "swap"
            path.write_text("""
#include <stdint.h>
#define POLL() ((void)0)
static struct { uint32_t r[32]; double f[32], p[32]; } cpu;
static uint32_t memory[32];
static uint32_t rd32(uint32_t address) { return memory[address / 4]; }
static void wr32s(uint32_t address, uint32_t word) { memory[address / 4] = word; }
static double single_to_double(uint32_t bits) { (void)bits; return 0.0; }
""" + swap + """
  cpu.r[1] += 16;
}
int main(void) {
    cpu.r[1] = 64;
    cpu.r[3] = 4;
    wr32s(4, 0x00001644); /* little-endian 600.0f seen by the guest */
    f_8000f434();
    return rd32(56) != 0x00001644;
}
""")
            subprocess.run(["cc", "-O2", path, "-o", sample], check=True)
            subprocess.run([sample], check=True)


if __name__ == "__main__":
    unittest.main()
