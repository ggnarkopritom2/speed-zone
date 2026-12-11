"""Build a local RZSEGJ disc overlay with opponent livery previews and icons."""

import errno
import hashlib
from pathlib import Path
import struct
import tempfile
import zlib


_HEADER = b"KCAP0.1.0\0"
_ROW = struct.Struct(">4I")
_TEXTURES = "/amr/resources/textures/skins/"
_CARS = {
    "bluerocket_g3": "airaceblue",
    "cyanrocket_g3": "airacecyan",
    "greenrocket_g3": "airacegre",
    "magentarocket_g3": "airacemag",
    "redrocket_g3": "airacered",
    "yellowrocket_g3": "airaceyell",
}
# The same order as the first eight [SKINS] entries on each model.
_SWATCHES = {
    "r": (0xc163, 0xff19),
    "g": (0x6482, 0xc768),
    "b": (0x3277, 0x9e7f),
    "c": (0x04f5, 0x9fff),
    "m": (0xa1d3, 0xfcbf),
    "y": (0xdf43, 0xffd5),
    "bk": (0x3186, 0xbdf7),
    "w": (0xef7d, 0x94b2),
}


def _align32(size):
    return (size + 31) & ~31


def _key(name):
    return zlib.crc32((_TEXTURES + name.lower() + ".tex").encode("ascii"))


def _index(pak):
    if not pak.startswith(_HEADER):
        raise ValueError("Неизвестный формат пакета Speed Zone.")
    offset, packed, size = struct.unpack_from(">3I", pak, 0x14)
    rows = zlib.decompress(pak[offset:offset + packed])
    if len(rows) != size:
        raise ValueError("Неверный размер каталога пакета Speed Zone.")
    entries = {}
    for key, packed, size, offset in _ROW.iter_unpack(rows):
        if key in entries or offset + packed > len(pak):
            raise ValueError("Повреждён каталог пакета Speed Zone.")
        entries[key] = packed, size, offset
    return entries


def _asset(pak, entries, name):
    key = _key(name)
    if key not in entries:
        raise ValueError(f"В пакете не найден ресурс {name}.")
    packed, size, offset = entries[key]
    data = zlib.decompress(pak[offset:offset + packed])
    if len(data) != size:
        raise ValueError(f"Неверный размер ресурса {name}.")
    return data


def _add_assets(pak, entries, additions):
    entries = entries.copy()
    result = bytearray(pak)

    def append(data):
        offset = _align32(len(result))
        result.extend(bytes(offset - len(result)))
        result.extend(data)
        return offset

    for name, data in additions.items():
        key = _key(name)
        if key in entries:
            raise ValueError(f"Ресурс {name} уже существует: оригинал не заменён.")
        packed = zlib.compress(data)
        entries[key] = len(packed), len(data), append(packed)
    index = b"".join(_ROW.pack(key, *row) for key, row in sorted(entries.items()))
    packed = zlib.compress(index)
    struct.pack_into(">4I", result, 0x14, append(packed), len(packed), len(index), 0x40 + len(index))
    return result


def _preview(template, racing_texture):
    # XET DXT1: a 52-byte header, then the mip levels from largest to
    # smallest. Keep the stock garage header and use the racing texture's 256² mip.
    prefix = b"XET\0\x01\x01\x09\0"
    if (template[:8] != prefix or template[16:24] != struct.pack("<2I", 8, 8)
            or racing_texture[:8] != prefix
            or racing_texture[16:24] != struct.pack("<2I", 2, 10)
            or struct.unpack_from("<I", racing_texture, 8)[0] != 699104
            or struct.unpack_from("<I", template, 8)[0] != 32824
            or len(racing_texture) <= 699104 or len(template) <= 32824):
        raise ValueError("Неожиданный формат текстуры машины.")
    start = 52 + (1024**2 + 512**2) // 2
    pixels = racing_texture[start:start + 256**2 // 2]
    return template[:52] + pixels + template[52 + len(pixels):32824] + racing_texture[699104:]


def _icon(template, slot, name):
    # The asset stores ordinary little-endian DXT1 in row-major block order.
    # The game's texture loader handles conversion for GX.
    if (template[:8] != b"XET\0\x01\x01\x09\0"
            or template[16:24] != struct.pack("<2I", 7, 7)
            or len(template) != 8289):
        raise ValueError("Неожиданный формат значка раскраски.")
    base, stripe_color = _SWATCHES[slot]
    dark = 0x2941

    def pixel(x, y):
        radius = (2 * x - 127)**2 + (2 * y - 127)**2
        if radius >= 116**2:
            return None
        if radius >= 102**2:
            return dark
        slant = 2 * x + y - 190
        return stripe_color if any(abs(slant - stripe) < 8 for stripe in (-38, 0, 38)) else base

    payload = bytearray()
    for y in range(0, 128, 4):
        for x in range(0, 128, 4):
            pixels = [pixel(x + i, y + j) for j in range(4) for i in range(4)]
            colors = sorted(set(pixels) - {None}) or [0]
            first, second = colors[0], colors[-1]
            indices = {first: 0, None: 3}
            if second != first:
                indices[second] = 1
            if len(colors) == 3:
                indices[colors[1]] = 2
            bits = sum(indices[color] << (2 * index) for index, color in enumerate(pixels))
            payload.extend(struct.pack("<HHI", first, second, bits))
    path = f"X:\\Textures\\Skins\\Icons\\{name}.tga\0".encode("ascii")
    return template[:52] + payload + template[8244:8248] + struct.pack("<I", len(path) + 4) + path


def _move_interface(fst, size):
    count = struct.unpack_from(">I", fst, 8)[0]
    root_end = count * 12
    end = 0
    target = None
    for entry in range(12, root_end, 12):
        name, offset, length = struct.unpack_from(">3I", fst, entry)
        if name >> 24:
            continue
        at = root_end + name
        if fst[at:fst.index(0, at)] == b"interface.pak":
            target = entry
        end = max(end, 4 * offset + length)
    if target is None:
        raise ValueError("В таблице диска не найден interface.pak.")
    updated = bytearray(fst)
    struct.pack_into(">2I", updated, target + 4, _align32(end) // 4, size)
    return updated


def garage_disc(disc):
    """Return original-layout sys/ from a cached overlay; never edit the disc."""
    interface = (disc / "files/interface.pak").read_bytes()
    fst = (disc / "sys/fst.bin").read_bytes()
    races = {car: disc / "files" / f"{car}.pak" for car in _CARS}
    digest = hashlib.sha256(b"speedzone-garage-preview-v3")
    for data in (interface, fst):
        digest.update(hashlib.sha256(data).digest())
    for path in races.values():
        with path.open("rb") as racing:
            checksum = hashlib.sha256()
            for block in iter(lambda: racing.read(1 << 20), b""):
                checksum.update(block)
            digest.update(checksum.digest())
    overlay = disc.parent / f"garage-assets-{digest.hexdigest()[:16]}"
    if overlay.is_dir():
        return overlay / "sys"

    entries = _index(interface)
    assets = {}
    icon_template = _asset(interface, entries, "icons/racinggreen1")
    for car, path in races.items():
        racing = path.read_bytes()
        race_entries = _index(racing)
        for marker in ("", "_m"):
            template = _asset(interface, entries, f"p_{car}{marker}_09")
            for number in range(1, 9):
                name = f"{car}{marker}_{number:02}"
                assets[f"p_{name}"] = _preview(template, _asset(racing, race_entries, name))
        for slot in _SWATCHES:
            name = f"{_CARS[car]}_{slot}"
            assets[f"icons/{name}"] = _icon(icon_template, slot, name)
    pak = _add_assets(interface, entries, assets)
    relocated_fst = _move_interface(fst, len(pak))

    with tempfile.TemporaryDirectory(prefix="garage-assets-", dir=disc.parent) as temp:
        staging = Path(temp) / "disc"
        staging.mkdir()
        for item in disc.iterdir():
            if item.name not in ("sys", "files"):
                (staging / item.name).symlink_to(item.resolve())
                continue
            target = staging / item.name
            target.mkdir()
            for child in item.iterdir():
                if child.name not in ("fst.bin", "interface.pak"):
                    (target / child.name).symlink_to(child.resolve())
        (staging / "sys/fst.bin").write_bytes(relocated_fst)
        (staging / "files/interface.pak").write_bytes(pak)
        try:
            staging.rename(overlay)
        except OSError as error:
            if error.errno not in (errno.EEXIST, errno.ENOTEMPTY) or not overlay.is_dir():
                raise
    return overlay / "sys"
