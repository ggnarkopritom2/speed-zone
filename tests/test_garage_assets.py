import struct
import unittest

from garage_assets import _add_assets, _asset, _icon, _index, _key, _move_interface, _preview


class GarageAssetsTests(unittest.TestCase):
    def test_pak_keeps_existing_entries_and_sorts_new_index(self):
        header = b"KCAP0.1.0\0".ljust(64, b"\0")
        original = _add_assets(header, {}, {"p_greenrocket_g3_09": b"stock"})
        entries = _index(original)
        name = "icons/airacegre_g"
        patched = _add_assets(original, entries, {name: b"badge"})
        new_entries = _index(patched)
        self.assertEqual(list(new_entries), sorted(new_entries))
        self.assertEqual(new_entries[_key("p_greenrocket_g3_09")], entries[_key("p_greenrocket_g3_09")])
        self.assertEqual(_asset(patched, new_entries, "p_greenrocket_g3_09"), b"stock")
        self.assertEqual(_asset(patched, new_entries, name), b"badge")
        with self.assertRaises(ValueError):
            _add_assets(patched, new_entries, {name: b"replacement"})

    def test_fst_moves_only_interface(self):
        fst = (
            struct.pack(">9I", 0x01000000, 0, 3, 0, 128, 64, 14, 144, 71)
            + b"interface.pak\0track.pak\0"
        )
        updated = _move_interface(fst, 256)
        self.assertEqual(len(updated), len(fst))
        self.assertEqual(struct.unpack_from(">2I", updated, 16), (672 // 4, 256))
        self.assertEqual(updated[:16], fst[:16])
        self.assertEqual(updated[24:], fst[24:])

    def test_preview_uses_racing_mip_not_the_stock_pixels(self):
        def xet(size, width, height):
            texture = bytearray(size)
            texture[:8] = b"XET\0\x01\x01\x09\0"
            struct.pack_into("<2I", texture, 16, width, height)
            return texture

        garage = xet(32864, 8, 8)
        race = xet(699144, 2, 10)
        struct.pack_into("<I", garage, 8, 32824)
        struct.pack_into("<I", race, 8, 699104)
        start = 52 + (1024**2 + 512**2) // 2
        race[start:start + 32768] = b"\xab" * 32768
        preview = _preview(garage, race)
        self.assertEqual(preview[:52], garage[:52])
        self.assertEqual(preview[52:52 + 32768], b"\xab" * 32768)
        self.assertEqual(len(preview), len(garage))

        icon = _icon(xet(8289, 7, 7), "g", "airacegre_g")
        self.assertEqual(struct.unpack_from("<HHI", icon, 52), (0, 0, 0xffffffff))
        self.assertNotEqual(icon[52 + 8 * (15 * 32 + 15):][:8], icon[52:60])
        self.assertTrue(icon.endswith(b"\\airacegre_g.tga\0"))
