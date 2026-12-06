#!/usr/bin/env python3
"""公開頁面不得出現內部指令、裁決編號與表情符號（管理者 2026/12/06）。

掃描組裝後的公開頁（預設 _site；不含 admin*.html 後台頁），範圍是訪客看得到或會被畫到畫面上的文字：
  1. 可見文字（去掉 <script>、<style>）
  2. title、aria-label、alt、placeholder、data-toc、meta content 等屬性，以及帶中文的 data-* 屬性（流程圖、時間軸文字）
  3. 前端程式的字串常值（先去掉 /* */ 與 // 註解；註解只在原始碼裡，不會顯示）
命中任何一項就以結束碼 1 擋下部署。

用法：python scripts/audit_no_prompt_leak.py [_site]
      python scripts/audit_no_prompt_leak.py --self-test
"""
import pathlib
import re
import sys

from bs4 import BeautifulSoup

# 出現在任何地方都不該公開的內部字樣
ALWAYS = [
    r"AGENTS\.md",
    r"CLAUDE\.md",
    r"SKILL\.md",
    r"stock-(?:site-design|release-check|scroll-story|collaboration|content-audit|cloud-sync)",
    r"\.dcode-row",
    r"lookup\s*主題",
    r"實作依此節",
    r"定案摘要",
    r"動工前必做",
    r"請先閱讀",
    r"毛玻璃\s*Popover",
    r"Bottom\s*Sheet",
    r"給接手\s*AI",
    r"system\s*prompt",
]
# 裁決編號（Q1–Q12、T1–T3、R1）：只在後面緊接中文或標點時算，避免誤判 SVG 路徑（Q10 34）或股票代號。
CODE_TAIL = r"(?=\s*[一-鿿（）()、，。：:；–\-]|$)"
CODES = [
    r"(?<![A-Za-z0-9])Q(?:1[0-2]|[1-9])" + CODE_TAIL,
    r"(?<![A-Za-z0-9])T[1-3]" + CODE_TAIL,
    r"(?<![A-Za-z0-9])R1" + CODE_TAIL,
]
EMOJI = re.compile(r"[\U0001F300-\U0001FAFF☀-➿️]")
ATTRS = ("title", "aria-label", "alt", "placeholder", "data-toc", "content")
CJK = re.compile(r"[一-鿿]")


# 字串與註解一起切：誰先出現就算誰，字串不跨行（模板字串除外），正規式裡的引號最多只影響同一行。
TOKEN = re.compile(r"""('(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"|`(?:\\.|[^`\\])*`)|/\*.*?\*/|//[^\n]*""", re.S)


def js_strings(code):
    return [m.group(1)[1:-1] for m in TOKEN.finditer(code) if m.group(1)]


def surfaces(html):
    soup = BeautifulSoup(html, "html.parser")
    scripts = [t.get_text() for t in soup.find_all("script") if (t.get("type") or "text/javascript").endswith("javascript")]
    for t in soup(["script", "style"]):
        t.decompose()
    yield "可見文字", soup.get_text(" ")
    for el in soup.find_all(True):
        for k, v in el.attrs.items():
            v = " ".join(v) if isinstance(v, list) else str(v)
            if k in ATTRS or (k.startswith("data-") and CJK.search(v)):
                yield "屬性 " + k, v
    for code in scripts:
        for s in js_strings(code):
            if CJK.search(s) or EMOJI.search(s) or any(re.search(p, s) for p in ALWAYS):
                yield "程式字串", s


def audit_text(html):
    hits = []
    for where, text in surfaces(html):
        for p in ALWAYS + CODES:
            m = re.search(p, text)
            if m:
                hits.append(f"[LEAK] {where}：{text[max(0, m.start() - 30):m.end() + 30].strip()}")
        e = EMOJI.findall(text)
        if e:
            hits.append(f"[EMOJI] {where}：{''.join(e[:5])}")
    return hits


def self_test():
    ok = "<p>布林通道六種形態</p><svg><path d='M4 48 Q10 34 16 48'/></svg><script>/* Q9 口訣 AGENTS.md */ var a='三線齊上';</script>"
    assert audit_text(ok) == [], audit_text(ok)
    for bad in ["<p>依 Q9 對照表</p>", "<p>請先閱讀 AGENTS.md</p>", "<button title='T3 啟動日'>x</button>",
                "<script>var a='實作依此節';</script>", "<p>好消息 \U0001F680</p>", "<div data-steps='[\"R1 放寬\"]'></div>"]:
        assert audit_text(bad), bad
    print("audit_no_prompt_leak 自我測試通過")


def main():
    if "--self-test" in sys.argv:
        return self_test()
    root = pathlib.Path(next((a for a in sys.argv[1:] if not a.startswith("-")), "_site"))
    pages = sorted(p for p in root.rglob("*.html") if not p.name.startswith("admin"))
    if not pages:
        print(f"找不到公開頁面：{root}"); sys.exit(1)
    errors = []
    for page in pages:
        errors += [f"{page}: {h}" for h in audit_text(page.read_text(encoding="utf-8", errors="ignore"))]
    if errors:
        print("\n".join(errors)); sys.exit(1)
    print(f"OK：{len(pages)} 個公開頁面沒有內部指令、裁決編號與表情符號。")


if __name__ == "__main__":
    main()
