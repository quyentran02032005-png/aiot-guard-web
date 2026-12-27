"""
Script đóng gói toàn bộ hệ thống AIoT Guard để phân phối & cho phép tải về từ Web (/download).
- Tạo gói Portable ZIP sạch (AIoT_Guard_Portable.zip) trong thư mục dist/
- Tạo gói Firmware ESP32 (AIoT_Guard_ESP32_Firmware.zip) trong thư mục dist/
- Tùy chọn: python build_package.py --exe (nếu máy đã cài PyInstaller để build file .exe)
"""
import argparse
import os
import subprocess
import sys
import zipfile

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
DIST_DIR = os.path.join(ROOT_DIR, "dist")

EXCLUDE_DIRS = {
    ".git", ".venv", ".pio", ".vscode", "__pycache__", "dist", "build", "captured_proofs", "cloud_data"
}
EXCLUDE_EXTS = {".pyc", ".pyo", ".db", ".log", ".pptx"}


def build_zip(output_path: str, include_roots=None):
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    count = 0
    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zf:
        if include_roots:
            for rel_root in include_roots:
                abs_root = os.path.join(ROOT_DIR, rel_root)
                if os.path.isfile(abs_root):
                    zf.write(abs_root, rel_root)
                    count += 1
                elif os.path.isdir(abs_root):
                    for cur_root, dirs, files in os.walk(abs_root):
                        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
                        for fn in files:
                            if any(fn.lower().endswith(ext) for ext in EXCLUDE_EXTS):
                                continue
                            full_p = os.path.join(cur_root, fn)
                            zf.write(full_p, os.path.relpath(full_p, ROOT_DIR))
                            count += 1
        else:
            for cur_root, dirs, files in os.walk(ROOT_DIR):
                dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
                for fn in files:
                    if any(fn.lower().endswith(ext) for ext in EXCLUDE_EXTS):
                        continue
                    full_p = os.path.join(cur_root, fn)
                    zf.write(full_p, os.path.relpath(full_p, ROOT_DIR))
                    count += 1

    size_mb = os.path.getsize(output_path) / (1024 * 1024)
    print(f"[Packager] Da tao {os.path.basename(output_path)} ({count} files, {size_mb:.2f} MB)")


def build_exe():
    print("[Packager] Dang kiem tra PyInstaller de dong goi .exe...")
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("[Packager] Chua cai PyInstaller. Chay: pip install pyinstaller")
        return False

    sep = ";" if os.name == "nt" else ":"
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onedir",
        "--name", "AIoT_Guard",
        "--add-data", f"templates{sep}templates",
        "--add-data", f"static{sep}static",
        "--add-data", f"face_id_system{sep}face_id_system",
        "--hidden-import", "engineio.async_drivers.threading",
        "--hidden-import", "simple_websocket",
        "app.py"
    ]
    subprocess.run(cmd, cwd=ROOT_DIR, check=True)
    print("[Packager] Build .exe hoan tat trong dist/AIoT_Guard/")
    return True


def main():
    parser = argparse.ArgumentParser(description="Đóng gói hệ thống AIoT Guard")
    parser.add_argument("--exe", action="store_true", help="Build them ban .exe bang PyInstaller")
    args = parser.parse_args()

    build_zip(os.path.join(DIST_DIR, "AIoT_Guard_Portable.zip"))
    build_zip(
        os.path.join(DIST_DIR, "AIoT_Guard_ESP32_Firmware.zip"),
        include_roots=["src", "include", "platformio.ini"]
    )
    if args.exe:
        build_exe()


if __name__ == "__main__":
    main()
