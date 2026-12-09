"""Generate a custom Studio .ico icon and create a Windows Desktop Shortcut for VideoClipModel Studio (05)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def generate_studio_icon(icon_path: Path) -> Path:
    """Create a crisp multi-size Windows .ico (gradient indigo-pink rounded badge with play triangle)."""
    icon_path.parent.mkdir(parents=True, exist_ok=True)
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded gradient background
    mask = Image.new("L", (size, size), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.rounded_rectangle([12, 12, size - 12, size - 12], radius=52, fill=255)

    grad = Image.new("RGBA", (size, size), (0, 0, 0, 255))
    g_px = grad.load()
    for y in range(size):
        for x in range(size):
            t = (x + y) / (2.0 * size)
            r = int(79 + (236 - 79) * t)
            g = int(70 + (72 - 70) * t)
            b = int(229 + (153 - 229) * t)
            g_px[x, y] = (r, g, b, 255)

    img.paste(grad, (0, 0), mask)
    draw = ImageDraw.Draw(img)

    # Subtle inner border
    draw.rounded_rectangle([18, 18, size - 18, size - 18], radius=48, outline=(255, 255, 255, 95), width=4)

    # Film-strip side notches
    for y_pos in (52, 92, 132, 172):
        draw.rounded_rectangle([32, y_pos, 48, y_pos + 22], radius=4, fill=(255, 255, 255, 165))
        draw.rounded_rectangle([208, y_pos, 224, y_pos + 22], radius=4, fill=(255, 255, 255, 165))

    # Play button triangle in center
    draw.polygon([(98, 76), (98, 180), (182, 128)], fill=(255, 255, 255, 245))

    # Small "05" badge bottom-right
    draw.rounded_rectangle([156, 174, 228, 224], radius=14, fill=(15, 23, 42, 235), outline=(255, 255, 255, 180), width=3)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 30)
    except Exception:
        font = ImageFont.load_default()
    draw.text((174, 180), "05", fill=(255, 255, 255, 255), font=font)

    img.save(icon_path, format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    return icon_path


def _get_real_desktop() -> Path:
    """Resolve the active Windows Desktop folder (supports redirected paths like D:\\Desktop or OneDrive)."""
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"],
            capture_output=True,
            text=True,
            check=True,
        )
        p = res.stdout.strip()
        if p:
            return Path(p)
    except Exception:
        pass
    return Path.home() / "Desktop"


def create_shortcut() -> tuple[Path, Path]:
    project_dir = Path(__file__).resolve().parent
    bat_path = project_dir / "start_videoclipmodel.bat"
    icon_path = generate_studio_icon(project_dir / "assets" / "icon.ico")

    desktop = _get_real_desktop()
    desktop.mkdir(parents=True, exist_ok=True)
    shortcut_path = desktop / "VideoClipModel Studio (05).lnk"
    web_shortcut_path = desktop / "VideoClipModel Studio Web (05).url"

    ps_script = f"""
$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut('{shortcut_path}')
$Shortcut.TargetPath = '{bat_path}'
$Shortcut.WorkingDirectory = '{project_dir}'
$Shortcut.Description = '05 VideoClipModel Studio - Start Server & Open Studio (Port 8795)'
$Shortcut.IconLocation = '{icon_path},0'
$Shortcut.Save()
"""
    subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], check=True)

    url_content = (
        "[InternetShortcut]\n"
        "URL=http://127.0.0.1:8795\n"
        f"IconFile={icon_path}\n"
        "IconIndex=0\n"
    )
    web_shortcut_path.write_text(url_content, encoding="utf-8")

    return shortcut_path, web_shortcut_path


if __name__ == "__main__":
    lnk, web_url = create_shortcut()
    print(f"Created Launcher shortcut: {lnk}")
    print(f"Created Website shortcut : {web_url}")
