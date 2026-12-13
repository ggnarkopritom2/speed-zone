#!/usr/bin/env python3
"""Экспериментальная перекомпиляция Speed Zone (USA) для Linux."""

import argparse
import configparser
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from gameplay import DEFAULT_GAMEPLAY, gameplay_env, install_hooks
from garage_assets import garage_disc
from camera import install_camera_hooks


ROOT = Path(__file__).resolve().parent
UPSTREAM = "https://github.com/Zontex/wii-recomp.git"
REVISION = "f4b48b4aa23ef4cdae42d653eec4744139a2b4b4"
DISC_ID = b"RZSEGJ"
DOL_HASH = "e92e4b6733b53ad42039d4a16f9cb7acd9f95823135a4d7bb7243d6488d03591"
WBFS_MEMBER = "Speed Zone (USA).wbfs"
ARCHIVE = ROOT / "Speed Zone (USA).7z"
FIFO_PATCH = ROOT / "patches/0001-linear-gx-write-gather-pipe.patch"
DEFAULT_INPUT = ROOT / "controllers.default.ini"
KEYBOARD_PATCH = ROOT / "patches/0002-keyboard-controls.patch"
RENDERER_PATCH = ROOT / "patches/0003-renderers.patch"
CAMERA_STICK_PATCH = ROOT / "patches/0004-camera-stick.patch"
TILT_CAMERA_STICKS_PATCH = ROOT / "patches/0005-tilt-camera-sticks.patch"
LAYOUTS = {
    "wasd": ROOT / "controls.ini",
    "arrows": ROOT / "controls.arrows.ini",
    "tilt": ROOT / "controls.tilt.ini",
}


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def require(*programs):
    missing = [program for program in programs if not shutil.which(program)]
    if missing:
        raise ValueError(f"Не найдены программы: {', '.join(missing)}")


def get_runtime(work):
    source = work / "wii-recomp"
    if not source.exists():
        with tempfile.TemporaryDirectory(dir=work) as temp:
            checkout = Path(temp) / "checkout"
            run("git", "init", "--quiet", checkout)
            run("git", "-C", checkout, "fetch", "--depth=1", UPSTREAM, REVISION)
            run("git", "-C", checkout, "checkout", "--quiet", "--detach", "FETCH_HEAD")
            checkout.rename(source)
    head = run("git", "-C", source, "rev-parse", "HEAD", capture_output=True, text=True)
    if head.stdout.strip() != REVISION:
        raise ValueError(f"Неожиданная ревизия Wii Recomp в {source}. Выберите новый --work.")
    for patch in (FIFO_PATCH, KEYBOARD_PATCH, RENDERER_PATCH, CAMERA_STICK_PATCH, TILT_CAMERA_STICKS_PATCH):
        # The camera patch adds a declaration immediately after the keyboard patch's
        # declaration. That keyboard hunk has only leading context so both can coexist.
        apply = ["git", "-C", source, "apply"]
        if patch == KEYBOARD_PATCH:
            apply.append("--unidiff-zero")
        applied = subprocess.run([*apply, "--reverse", "--check", patch],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if applied.returncode != 0:
            run(*apply, patch)
    return source


def check_disc(disc):
    sysfiles = disc / "sys"
    with (sysfiles / "boot.bin").open("rb") as boot:
        if boot.read(6) != DISC_ID:
            raise ValueError("Этот проект рассчитан на Speed Zone (USA), ID RZSEGJ.")
    if hashlib.sha256((sysfiles / "main.dol").read_bytes()).hexdigest() != DOL_HASH:
        raise ValueError("main.dol не совпадает с поддерживаемой версией Speed Zone.")
    return sysfiles


def prepare_disc(work, source, image, allow_unverified):
    disc = work / "disc"
    if disc.exists():
        if (disc / ".unverified").exists() and not allow_unverified:
            raise ValueError("Данные извлечены без проверки. Для этой сборки нужен "
                             "--allow-unverified; для другого образа укажите новый --work.")
        print(f"Используется уже извлечённый образ: {disc}")
        return check_disc(disc)
    if not image.is_file():
        raise ValueError(f"Образ не найден: {image}")
    extractor = source / "recomp/tools/extract_disc.py"
    with tempfile.TemporaryDirectory(prefix="extraction-", dir=work) as temp:
        temp = Path(temp)
        if image.suffix.lower() == ".7z":
            require("bsdtar")
            run("bsdtar", "-xf", image, "-C", temp, WBFS_MEMBER)
            image = temp / WBFS_MEMBER
        extracted = temp / "disc"
        if allow_unverified:
            print("Внимание: извлечение без проверки хешей раздела Wii.", flush=True)
            # Use upstream's pinned, checksummed downloader.
            get_nodtool = (
                "import runpy, sys; "
                "ns = runpy.run_path(sys.argv[1]); "
                "print(ns['find_nodtool']())"
            )
            result = subprocess.run([sys.executable, "-c", get_nodtool, extractor],
                                    stdout=subprocess.PIPE, text=True, check=True)
            nodtool = result.stdout.splitlines()[-1]
            run(nodtool, "extract", image, extracted)
            (extracted / ".unverified").touch()
        else:
            run(sys.executable, extractor, image, "--into", extracted)
        check_disc(extracted)
        extracted.rename(disc)
    return disc / "sys"


def build(args):
    require("git", "clang", "ninja")
    args.work.mkdir(parents=True, exist_ok=True)
    source = get_runtime(args.work)
    sysfiles = prepare_disc(args.work, source, args.image, args.allow_unverified)
    recomp = source / "recomp"
    output = recomp / "build-rzsegj"
    (output / "obj").mkdir(parents=True, exist_ok=True)
    # Do not reuse a partial translation from an interrupted run.
    generated = output / "generated"
    if not (generated / ".complete").exists():
        if generated.exists():
            raise ValueError(f"Незавершённый перевод: {generated}. Переименуйте папку "
                             "или выберите новый --work.")
        with tempfile.TemporaryDirectory(dir=output) as temp:
            staging = Path(temp) / "generated"
            run(sys.executable, recomp / "translate/emit.py", sysfiles / "main.dol",
                staging, "--all-code", "--virtual-bluetooth")
            (staging / ".complete").touch()
            staging.rename(generated)
    install_hooks(generated)
    install_camera_hooks(generated)
    env = os.environ.copy()
    if args.with_vulkan and "SPEEDZONE_SHADERC" not in env and shutil.which("pkg-config"):
        libraries = subprocess.run(["pkg-config", "--libs-only-l", "shaderc"], capture_output=True, text=True)
        if "-lshaderc_shared" in libraries.stdout.split():
            env["SPEEDZONE_SHADERC"] = "shaderc_shared"
    renderers = "opengl,vulkan" if args.with_vulkan else "opengl"
    run(sys.executable, recomp / "translate/build_file.py", output, renderers, env=env)
    run("ninja", "-C", output, "-j", str(args.jobs))
    (output / "renderers.txt").write_text(renderers + "\n")
    default_input = DEFAULT_INPUT.read_bytes()
    try:
        with (output / "controllers.ini").open("xb") as target:
            target.write(default_input)
    except FileExistsError:
        pass  # Keep the player's bindings on rebuild.
    print("Сборка готова для проверки: python3 speedzone.py run")


def play(args):
    disc = args.work / "disc"
    check_disc(disc)
    output = args.work / "wii-recomp/recomp/build-rzsegj"
    program = output / "wii-recomp"
    if not program.is_file() or not (output / "title.so").is_file():
        raise ValueError("Сначала запустите python3 speedzone.py build.")
    env = os.environ.copy()
    try:
        env.update(gameplay_env(args.gameplay or DEFAULT_GAMEPLAY))
    except configparser.Error as error:
        raise ValueError(f"{args.gameplay or DEFAULT_GAMEPLAY}: {error}") from error
    local_glfw = args.work / "lib/libglfw.so.3"
    if local_glfw.is_file():
        existing = env.get("LD_LIBRARY_PATH")
        env["LD_LIBRARY_PATH"] = str(local_glfw.parent) + (f":{existing}" if existing else "")
    env.setdefault("WII_RECOMP_REMOTES", "simulated")
    env.setdefault("WII_RECOMP_ATTACHMENT", "none" if args.layout == "tilt" else "classic")
    if args.layout == "tilt":
        env["SPEEDZONE_TILT_CAMERA"] = "1"
    env.setdefault("WII_RECOMP_SHOP_SERVER", "off")
    env.setdefault("WII_RECOMP_SCALE", "1")
    if args.controls is not None:
        controls = args.controls.resolve()
        if not controls.is_file():
            raise ValueError(f"Файл управления не найден: {controls}")
        env["WII_RECOMP_CONTROLLERS"] = str(controls)
    elif args.layout in LAYOUTS:
        env["WII_RECOMP_CONTROLLERS"] = str(LAYOUTS[args.layout])
    elif args.layout == "legacy":
        env["WII_RECOMP_CONTROLLERS"] = str(output / "controllers.ini")
    else:
        env.setdefault("WII_RECOMP_CONTROLLERS", str(LAYOUTS["wasd"]))
    if args.fps:
        env["WII_RECOMP_FPS_LOG"] = "1"
    if args.renderer:
        env["WII_RECOMP_RENDERER"] = args.renderer
    requested = env.get("WII_RECOMP_RENDERER", "opengl")
    supported = output / "renderers.txt"
    if requested == "vulkan" and (not supported.is_file() or "vulkan" not in supported.read_text().strip().split(",")):
        raise ValueError("Эта сборка без Vulkan. Пересоберите с флагом build --with-vulkan.")
    local_icd = args.work / "lib/radeon_icd.json"
    if requested == "vulkan" and local_icd.is_file():
        env.setdefault("VK_ADD_DRIVER_FILES", str(local_icd))
    if args.low_latency:
        env["SPEEDZONE_FAST_INPUT"] = "1"
        if requested == "vulkan":
            env.setdefault("WII_RECOMP_SHOW_AT_ONCE", "1")
            env.setdefault("WII_RECOMP_PRESENT", "mailbox")
    if args.fullscreen:
        env["WII_RECOMP_FULLSCREEN"] = "1"
    sysfiles = garage_disc(disc)
    os.execve(program, [str(program), str(sysfiles)], env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=ROOT / ".speedzone",
                        help="каталог сборки и данных (по умолчанию .speedzone)")
    commands = parser.add_subparsers(dest="action", required=True)
    builder = commands.add_parser("build", help="извлечь образ и собрать Linux-бинарники")
    builder.add_argument("image", nargs="?", type=Path, default=ARCHIVE)
    builder.add_argument("--allow-unverified", action="store_true",
                         help="извлечь образ даже без проверки хешей раздела Wii")
    builder.add_argument("-j", "--jobs", type=int, default=min(os.cpu_count() or 1, 8))
    builder.add_argument("--with-vulkan", action="store_true", help="собрать также рендерер Vulkan")
    player = commands.add_parser("run", help="запустить локальную сборку")
    player.add_argument("--fullscreen", action="store_true")
    player.add_argument("--gameplay", type=Path, help="использовать другой INI для Battle и ботов")
    layout = player.add_mutually_exclusive_group()
    layout.add_argument("--layout", choices=(*LAYOUTS, "legacy"),
                        help="раскладка: WASD, стрелки, наклон геймпада или старые настройки")
    layout.add_argument("--controls", type=Path, help="использовать свой INI-файл управления")
    player.add_argument("--fps", action="store_true", help="печатать частоту кадров в терминал")
    player.add_argument("--renderer", choices=("opengl", "vulkan"), help="выбрать графический бэкенд")
    player.add_argument("--low-latency", action="store_true",
                        help="чаще передавать ввод виртуального Classic Controller")
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("Этот сценарий предназначен для Linux.")
    args.work = args.work.resolve()
    try:
        if args.action == "build":
            if args.jobs < 1:
                parser.error("--jobs должен быть положительным")
            if any(char.isspace() for char in str(args.work)):
                parser.error("Укажите --work без пробелов: генератор Ninja этого требует.")
            build(args)
        else:
            play(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"Speed Zone: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
