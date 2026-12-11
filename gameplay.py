"""Speed Zone gameplay settings and RZSEGJ translation hooks."""

import configparser
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DEFAULT_GAMEPLAY = ROOT / "gameplay.ini"
DIFFICULTY = {"stock": None, "easy": 0, "normal": 1, "hard": 2, "expert": 3}


def gameplay_env(path):
    parser = configparser.ConfigParser(interpolation=None)
    with path.open(encoding="utf-8") as file:
        parser.read_file(file)
    if parser.defaults() or parser.sections() != ["gameplay"]:
        raise ValueError(f"{path}: ожидается только секция [gameplay].")
    settings = parser["gameplay"]
    if unknown := settings.keys() - {"battle_seconds", "ai_difficulty"}:
        raise ValueError(f"{path}: неизвестная настройка: {', '.join(sorted(unknown))}.")
    seconds = settings.get("battle_seconds", "stock")
    if seconds != "stock":
        if not (seconds.isascii() and seconds.isdecimal() and len(seconds) <= 3
                and 10 <= int(seconds) <= 900):
            raise ValueError(f"{path}: battle_seconds — stock или целое число от 10 до 900.")
        seconds = str(int(seconds))
    difficulty = settings.get("ai_difficulty", "stock")
    if difficulty not in DIFFICULTY:
        raise ValueError(f"{path}: ai_difficulty — {', '.join(DIFFICULTY)}.")
    tier = DIFFICULTY[difficulty]
    return {
        "SPEEDZONE_BATTLE_SECONDS": "" if seconds == "stock" else seconds,
        "SPEEDZONE_AI_UPGRADES": "" if tier is None else str(tier),
    }


def insert(before, after, code):
    return before + after, before + code + after


# Hook only the exact RZSEGJ sites. The game has already parsed the Battle
# timeout and populated the upgrade fields by the time we override them.
_FLOAT_SWAP_PROLOGUE = (
    "void f_8000f434(void) { POLL();\n"
    "{ uint32_t e = (cpu.r[1] + -16); wr32s(e, cpu.r[1]); cpu.r[1] = e; }\n"
    "cpu.f[0] = cpu.p[0] = single_to_double(rd32((cpu.r[3] + 0)));\n"
)
HOOKS = (
    (
        _FLOAT_SWAP_PROLOGUE + "wr32s((cpu.r[1] + 8), double_to_single(cpu.f[0]));\n",
        _FLOAT_SWAP_PROLOGUE
        + "/* This helper swaps asset bytes, not float values. With host FTZ, the\n"
          "   float round trip zeros reversed literals such as 600 (0x00001644). */\n"
          "wr32s((cpu.r[1] + 8), rd32(cpu.r[3]));\n",
    ),
    insert(
        " if (1) { cpu.lr = 0x80135e30u; f_80012adc(); }\n",
        "wr32((cpu.r[31] + 120), double_to_single(cpu.f[1]));\n",
        """{ const char *setting = getenv("SPEEDZONE_BATTLE_SECONDS");
  if (setting && *setting) {
    char *end;
    long seconds = strtol(setting, &end, 10);
    if (!*end && seconds >= 10 && seconds <= 900)
      cpu.f[1] = cpu.p[1] = (double)seconds;
  }
}
""",
    ),
    insert(
        "wr8((cpu.r[31] + 71), cpu.r[0]);\n",
        "L_80126eec:;\n",
        """{ const char *tier = getenv("SPEEDZONE_AI_UPGRADES");
  if (tier && tier[0] >= '0' && tier[0] <= '3' && !tier[1])
    for (unsigned offset = 64; offset <= 72; ++offset)
      wr8(cpu.r[31] + offset, (unsigned)(tier[0] - '0'));
}
""",
    ),
)

# Kept only to upgrade generated C from the single-livery build.
_SINGLE_SKIN_HOOKS = (
    insert(
        "void f_801c0558(void) { POLL();\n",
        "{ uint32_t e = (cpu.r[1] + -96); wr32s(e, cpu.r[1]); cpu.r[1] = e; }\n",
        "uint32_t bonus_skin = 0;\n"
        "int adding_bonus = 0;\n",
    ),
    insert(
        "L_801c06f4:;\n",
        "cpu.r[22] = rd32((cpu.r[22] + 0));\n",
        "if (adding_bonus) goto L_801c0710;\n",
    ),
    insert(
        "L_801c063c:;\n",
        "cpu.cr[0] = cr_compare_unsigned(cpu.r[24], 8u);\n",
        """if (cpu.r[24] < 8) {
  const char name[] = "AIRaceGre_G";
  uint32_t key = rd32(cpu.r[22] + 0x10);
  if (key) {
    unsigned i = 0;
    while (i < sizeof name && rd8(key + i) == (unsigned char)name[i]) ++i;
    if (i == sizeof name) bonus_skin = cpu.r[22];
  }
}
""",
    ),
    insert(
        " if (!cr_bit(2)) { POLL(); goto L_801c063c; }\n",
        "L_801c0710:;\n",
        """if (bonus_skin) {
  cpu.r[22] = bonus_skin;
  bonus_skin = 0;
  adding_bonus = 1;
  goto L_801c0670;
}
""",
    ),
)


def _price_patch(register, item, following):
    return insert(
        f"cpu.r[{register}] = cpu.r[0] * (uint32_t)(2500);\n",
        following,
        f"""{{ uint32_t key = rd32(rd32(cpu.r[{item}] + 24) + 16);
  if (key && rd32(key) == 0x41495261u && rd16(key + 4) == 0x6365u) /* AIRace */
    cpu.r[{register}] = 100;
}}
""",
    )


# Let the original shop add its usual rows first. Revisit the eight skipped
# AIRace entries and feed them through the same item/ownership/selection path.
_AI_SKIN_INSERTS = (
    "uint32_t bonus_skin = 0;\n"
    "unsigned bonus_added = 0;\n"
    "int adding_bonus = 0;\n",
    "if (adding_bonus && ++bonus_added == 8) goto L_801c0710;\n",
    """if (adding_bonus) goto L_801c0670;
if (cpu.r[24] == 0) {
  uint32_t key = rd32(cpu.r[22] + 16);
  if (key && rd32(key) == 0x41495261u && rd16(key + 4) == 0x6365u) /* AIRace */
    bonus_skin = cpu.r[22];
}
""",
    """if (bonus_skin) {
  cpu.r[22] = bonus_skin;
  bonus_skin = 0;
  adding_bonus = 1;
  goto L_801c0670;
}
""",
)

_AI_SKIN_ANCHORS = (
    len("void f_801c0558(void) { POLL();\n"),
    len("L_801c06f4:;\n"),
    len("L_801c063c:;\n"),
    len(" if (!cr_bit(2)) { POLL(); goto L_801c063c; }\n"),
)
HOOKS += tuple(
    insert(site[:anchor], site[anchor:], code)
    for (site, _), anchor, code in zip(_SINGLE_SKIN_HOOKS, _AI_SKIN_ANCHORS, _AI_SKIN_INSERTS)
) + (
    _price_patch(0, 27, "cpu.r[30] = cpu.r[30] + cpu.r[0];\n"),
    _price_patch(3, 23, "cpu.cr[0] = cr_compare((int32_t)cpu.r[3], 0);\n"),
)


def install_hooks(generated):
    legacy = dict(_SINGLE_SKIN_HOOKS)
    for site, hook in HOOKS:
        matches = []
        for path in sorted(generated.glob("part*.c")):
            text = path.read_text()
            count = text.count(site) + text.count(hook)
            old = legacy.get(site)
            if old and old != hook:
                count += text.count(old)
            matches.extend((path, text) for _ in range(count))
        if len(matches) != 1:
            raise ValueError(f"Не найдена однозначная точка RZSEGJ: {site.splitlines()[0].strip()}")
        path, text = matches[0]
        if hook not in text:
            text = text.replace(old, hook) if old and old in text else text.replace(site, hook)
            if "getenv(" in hook and "#include <stdlib.h>\n" not in text:
                text = "#include <stdlib.h>\n" + text
            path.write_text(text)
