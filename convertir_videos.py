"""
Script de conversión de vídeos para VideoExplorer
Convierte automáticamente los vídeos con códecs antiguos o incompatibles a MP4 estándar (H.264 + AAC)
y organiza los archivos:
  - Vídeos convertidos optimizados -> Carpeta 'Videos/'
  - Vídeos originales de respaldo -> Carpeta 'ConvertedVideos/'
"""

import sys
import os
import shutil
import subprocess
import time
from pathlib import Path

# Raíz del proyecto
ROOT = Path(__file__).resolve().parent
VIDEOS_DIR = ROOT / "Videos"
CONVERTED_DIR = ROOT / "ConvertedVideos"
MPEG4_BACKUP = CONVERTED_DIR / "MPEG4-originals"
ORIGINALS_BACKUP = CONVERTED_DIR / "Originals"
AVI_BACKUP = CONVERTED_DIR / "AVI-originals"
LIST_FILE = ROOT / "videos_para_convertir.txt"

def find_tool(name):
    """Localiza ffmpeg o ffprobe en el sistema."""
    found = shutil.which(name)
    if found:
        return found
    link = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / f"{name}.exe"
    if link.is_file():
        return str(link)
    package_root = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    if package_root.is_dir():
        candidates = sorted(package_root.glob(f"Gyan.FFmpeg*/*/bin/{name}.exe"))
        if candidates:
            return str(candidates[-1])
    return None

FFMPEG = find_tool("ffmpeg")
FFPROBE = find_tool("ffprobe")

def plan_conversions():
    """Identifica qué archivos requieren conversión basándose en la lista analizada."""
    tasks = []

    # Leemos la lista de vídeos para convertir si existe
    if LIST_FILE.is_file():
        lines = [line.strip() for line in LIST_FILE.read_text(encoding="utf-8").splitlines()]
        for line in lines:
            if not line or line.startswith("#") or line.startswith("="):
                continue
            src = ROOT / line
            if not src.is_file():
                continue

            ext = src.suffix.lower()

            # Caso 1: Archivo AVI huérfano en ConvertedVideos
            if "AVI-originals" in line:
                dst = VIDEOS_DIR / f"{src.stem}.mp4"
                if not dst.is_file():
                    tasks.append({
                        "src": src,
                        "dst": dst,
                        "backup": None, # Ya está en ConvertedVideos/AVI-originals
                        "type": "AVI huérfano"
                    })

            # Caso 2: Formatos no web (.mts, .m2ts, .mxf, .wmv, .mov)
            elif ext in [".mts", ".m2ts", ".mxf", ".wmv", ".mov"]:
                rel = src.relative_to(VIDEOS_DIR)
                dst = VIDEOS_DIR / rel.with_suffix(".mp4")
                backup = ORIGINALS_BACKUP / rel
                tasks.append({
                    "src": src,
                    "dst": dst,
                    "backup": backup,
                    "type": f"Formato {ext.upper()}"
                })

            # Caso 3: .mp4 con códec MPEG-4 antiguo
            elif ext == ".mp4":
                rel = src.relative_to(VIDEOS_DIR)
                backup = MPEG4_BACKUP / rel
                tasks.append({
                    "src": src,
                    "dst": src, # Reemplazará al archivo tras convertirlo
                    "backup": backup,
                    "type": "MP4 (MPEG-4 antiguo)"
                })
    return tasks

def format_size(bytes_num):
    for unit in ['B', 'KB', 'MB', 'GB']:
        if bytes_num < 1024.0:
            return f"{bytes_num:.1f} {unit}"
        bytes_num /= 1024.0
    return f"{bytes_num:.1f} TB"

def convert_file(src, dst_final, backup_dest):
    """Ejecuta la conversión segura con FFmpeg."""
    temp_dst = dst_final.parent / f"{dst_final.stem}.tmp_conv.mp4"
    temp_dst.parent.mkdir(parents=True, exist_ok=True)

    if temp_dst.is_file():
        try: temp_dst.unlink()
        except OSError: pass

    cmd = [
        FFMPEG, "-y",
        "-i", str(src),
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "20",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        str(temp_dst)
    ]

    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0 or not temp_dst.is_file() or temp_dst.stat().st_size == 0:
        if temp_dst.is_file():
            try: temp_dst.unlink()
            except OSError: pass
        err_msg = proc.stderr[-300:] if proc.stderr else "Salida vacía"
        return False, err_msg.replace("\n", " ").strip()

    # Copiamos la fecha de modificación original
    try:
        stat = src.stat()
        os.utime(temp_dst, (stat.st_atime, stat.st_mtime))
    except OSError:
        pass

    # Respaldamos el original en ConvertedVideos
    if backup_dest:
        backup_dest.parent.mkdir(parents=True, exist_ok=True)
        if backup_dest.is_file():
            try: src.unlink()
            except OSError: pass
        else:
            shutil.move(str(src), str(backup_dest))

    # Ubicamos el nuevo archivo convertido
    if temp_dst != dst_final:
        if dst_final.is_file():
            try: dst_final.unlink()
            except OSError: pass
        shutil.move(str(temp_dst), str(dst_final))

    return True, "OK"

def main():
    print("=" * 70)
    print("  VideoExplorer · Conversor y Organizador Automatizado")
    print("=" * 70)

    if not FFMPEG:
        print("\n[ERROR] No se encontró ffmpeg.exe en el sistema.")
        input("\nPresiona Enter para salir...")
        sys.exit(1)

    print(f"\n[OK] FFmpeg detectado: {FFMPEG}")
    print("\nLeyendo lista de vídeos a convertir...")
    tasks = plan_conversions()

    if not tasks:
        print("\n¡Excelente! Todos los vídeos ya están convertidos o no hay tareas pendientes.")
        input("\nPresiona Enter para salir...")
        return

    print(f"\nSe han detectado {len(tasks)} vídeos para convertir.")
    types = {}
    for t in tasks:
        types[t['type']] = types.get(t['type'], 0) + 1
    for k, v in types.items():
        print(f"  - {k}: {v} archivos")

    print("\nEl proceso realizará:")
    print("  1. Conversión de cada vídeo a MP4 (H.264 + AAC) con calidad óptima.")
    print("  2. Colocación del nuevo vídeo en 'Videos/'.")
    print("  3. Respaldo seguro del original en 'ConvertedVideos/'.")
    print("  4. Si detienes el script (Ctrl+C), podrás reanudarlo sin perder el progreso.")

    res = input("\n¿Deseas iniciar la conversión ahora? (S/N): ").strip().lower()
    if res not in ['s', 'si', 'y', 'yes']:
        print("Operación cancelada por el usuario.")
        return

    start_time = time.time()
    success_count = 0
    error_count = 0

    print("\n" + "-" * 70)

    for idx, t in enumerate(tasks, 1):
        src = t['src']
        dst = t['dst']
        backup = t['backup']

        src_size = src.stat().st_size
        print(f"[{idx}/{len(tasks)}] {src.name} ({format_size(src_size)})...", end="", flush=True)

        t_start = time.time()
        ok, msg = convert_file(src, dst, backup)
        elapsed = time.time() - t_start

        if ok:
            success_count += 1
            new_size = dst.stat().st_size if dst.is_file() else 0
            print(f" OK en {elapsed:.1f}s -> {format_size(new_size)}")
        else:
            error_count += 1
            print(f" ERROR: {msg}")

    total_time = time.time() - start_time
    print("-" * 70)
    print(f"\nProceso finalizado en {total_time/60:.1f} minutos.")
    print(f"  - Convertidos con éxito: {success_count}")
    print(f"  - Errores/Omitidos:     {error_count}")
    print("\nTodos los vídeos convertidos están ahora en 'Videos/'")
    print("y los originales archivados en 'ConvertedVideos/'.")
    input("\nPresiona Enter para finalizar...")

if __name__ == "__main__":
    main()
