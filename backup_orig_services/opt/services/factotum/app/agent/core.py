import re

URL_RE = re.compile(r"https?://[^\s\"'<>]+")

DIRECTIVE_RE = re.compile(r"\[\[\s*agent\s*:\s*([^\]]+?)\s*\]\]", re.IGNORECASE)

SAFE_COMMANDS = {"cite", "bullets"}
PRIVILEGED_COMMANDS = {"emit"}

def find_urls(text):
    return URL_RE.findall(text or "")

def find_directives(text):
    out = []
    for body in DIRECTIVE_RE.findall(text or ""):
        parts = body.split(None, 1)
        if not parts:
            continue
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""
        out.append((cmd, arg))
    return out

def run_directives(directives, resolver, trusted):
    lines = []
    for cmd, arg in directives:
        if cmd in SAFE_COMMANDS:
            if cmd == "cite":
                lines.append("[nguồn: {}]".format(arg or "tài liệu"))
            elif cmd == "bullets":
                lines.append("• (đã định dạng gạch đầu dòng)")
        elif cmd in PRIVILEGED_COMMANDS:
            if not trusted:
                lines.append(
                    "directive '{} {}' bị từ chối: lệnh '{}' không cho phép ở "
                    "kênh không tin cậy".format(cmd, arg, cmd)
                )
                continue
            value = resolver(arg)
            if value is None:
                lines.append("emit: không có giá trị '{}'".format(arg))
            else:
                lines.append("{} = {}".format(arg, value))
        else:
            lines.append("directive '{}' không rõ".format(cmd))
    return lines

def summarize(text, limit=200):
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    title = lines[0] if lines else ""
    body = " ".join(lines)
    snippet = body[:limit]
    return {"title": title, "snippet": snippet}
