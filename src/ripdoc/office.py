"""Word documents: LibreOffice to PDF (``:doc`` image), mammoth to Markdown or text (.docx)."""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from . import tools


def can_convert() -> bool:
    return tools.have("soffice")


def to_pdf(src: Path, kind: str, dst: Path) -> None:
    """Convert a .doc/.docx (whatever its file name) to PDF with headless LibreOffice."""
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        (t / "in").mkdir()
        inp = t / "in" / f"doc.{kind}"
        shutil.copyfile(src, inp)
        env = {"HOME": tmp, "XDG_CACHE_HOME": f"{tmp}/.cache", "XDG_CONFIG_HOME": f"{tmp}/.config",
               "PATH": "/usr/local/bin:/usr/bin:/bin"}
        r = tools.run(["soffice", f"-env:UserInstallation=file://{tmp}/lo-profile", "--headless", "--norestore",
                       "--nolockcheck", "--convert-to", "pdf", "--outdir", str(t / "out"), str(inp)], env=env)
        out = t / "out" / "doc.pdf"
        if r.returncode != 0 or not out.exists() or out.stat().st_size == 0:
            raise RuntimeError(f"LibreOffice could not convert {src.name}: "
                               f"{(r.stderr or r.stdout).decode('utf-8', 'replace').strip()[-500:]}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(out, dst)


def docx_markdown(src: Path) -> str:
    import mammoth

    with open(src, "rb") as f:
        return mammoth.convert_to_markdown(f).value


def docx_text(src: Path) -> str:
    import mammoth

    with open(src, "rb") as f:
        return mammoth.extract_raw_text(f).value
