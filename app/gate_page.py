"""The page a refused device sees. It carries its own style and font, because
the gate also refuses it every file."""
import base64
import hashlib
from pathlib import Path

from . import clock, words

STATIC = Path(__file__).parent / "static"
_FONT = base64.b64encode(
    (STATIC / "fonts" / "anek-latin-latin-standard-normal.woff2").read_bytes()).decode()
_STYLE = (
    "@font-face{font-family:Anek;font-weight:100 800;font-stretch:75% 125%;"
    f"src:url(data:font/woff2;base64,{_FONT}) format('woff2')}}"
    + (STATIC / "tokens.css").read_text(encoding="utf-8").partition("/* fonts */")[0]
    + "body{margin:0;background:var(--page);color:var(--ink);font:400 15px/20px Anek,sans-serif;"
      "font-variant-numeric:tabular-nums}"
      "header{background:var(--sheet);border-bottom:1px solid var(--rule);padding:12px 24px;"
      "font-weight:600;color:var(--green)}"
      "main{max-width:640px;margin:96px auto;background:var(--sheet);display:grid;"
      "grid-template-columns:92px 1fr}"
      ".margin{padding:24px 12px 24px 16px;font-stretch:88%;color:var(--red);"
      "border-right:2px solid var(--red)}"
      ".text{padding:24px}h1{font-size:26px;line-height:32px;font-stretch:92%;margin:0 0 8px}"
      "p{margin:0 0 16px}dl{display:grid;grid-template-columns:92px 1fr;gap:4px;margin:0;"
      "padding-top:16px;border-top:1px solid var(--rule)}dt{color:var(--muted)}dd{margin:0}")
_HASH = base64.b64encode(hashlib.sha256(_STYLE.encode()).digest()).decode()
POLICY = (f"default-src 'none'; style-src 'sha256-{_HASH}'; font-src data:; "
          "frame-ancestors 'none'; form-action 'none'")


def render(title: str, help_text: str, reference: int | None) -> str:
    # Fixed text only: nothing from the request, no student data, no links.
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>EduCRM: not opened</title><style>{_STYLE}</style></head><body>"
        '<header>EduCRM</header><main><div class="margin">Blocked</div><div class="text">'
        f"<h1>{title}</h1><p>{help_text}</p>"
        f"<dl><dt>Time</dt><dd>{words.when(clock.now())}</dd>"
        f"<dt>Reference</dt><dd>{reference or 'not recorded'}</dd></dl>"
        "</div></main></body></html>")
