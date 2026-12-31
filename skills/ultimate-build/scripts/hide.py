"""Takes passwords, tokens, keys, emails and home folders out of text before it is saved."""
import json
import re

EDGE = r"(?:\b|(?<=\\[nrt]))"  # in JSON text a new line is the two characters \n, which glue to the next word
# A name for a secret is not one: $TOKEN, $(cmd), os.environ[...], request.cookies.get(...)
NAME = r"(?!\$\(|(?-i:\$\{?[A-Z_][A-Z0-9_]*\b)|\(hidden|(?:os|process|request)\.\w|[A-Za-z_][\w.]*(?:\(|\[\w+\]))"
KEYS = (r"(?:password|passwd|passphrase|pwd(?!\s*[=:]\s*/)|(?<![a-z])pass(?==\S)|(?<![a-z])session(?==[\w%.-]{16,})|secret(?:[_-]?key(?:_base)?)?|session[_-]?id|token|api[_-]?key"
        r"|access[_-]?key|private[_-]?key|passcode|credentials?(?!\s*[=:]\s*(?:include|omit|same-origin)\b)|(?<![a-z])(?:otp|pin|jwt))")
IS = r"\s*(?:=>|[=:](?!>))\s*"
PLAIN = r"(?:[^\s\"'\\,;&{\[]|,(?![\s\"'\\]|$|[\w-]+\s*[=:]))+"  # a comma belongs to it unless a new name follows
HIDE = [
    # a quote or a backslash ends every match, so JSON text stays valid JSON
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----(?:(?:(?!-----BEGIN)[^\"])*?-----END [A-Z ]*PRIVATE KEY-----|(?:\\n|[\sA-Za-z0-9+/=])*)"), "(hidden key)"),
    (re.compile(EDGE + r"eyJ[\w-]{5,}\.[\w-]{5,}(?:\.[\w-]*)?"), "(hidden token)"),
    (re.compile(r"(\b[a-z][a-z0-9+.-]{1,20}://)[^\s/\"'\\@]*:[^\s/\"'\\]*@", re.I), r"\1(hidden)@"),
    (re.compile(r"(" + EDGE + r"(?:set-)?cookie\\?\"?\s*:\s*\\?\"?)[^\"\\\r\n]+", re.I), r"\1(hidden)"),
    (re.compile(r"(" + EDGE + r"authorization\\?\"?\s*[=:]\s*\\?\"?)(?:(?:bearer|basic|token|digest)\s+|[a-z][\w-]*\s+(?=[^\s\"']*\d)|(?!(?:bearer|basic|token|digest)\s))" + NAME + r"[^\s\"'\\,;&]+", re.I), r"\1(hidden)"),
    (re.compile(r"(" + EDGE + r"bearer\s+)" + NAME + r"[\w.~+/=-]{8,}", re.I), r"\1(hidden)"),
    (re.compile(r"((?:password|passwd|passphrase|pwd|(?<![a-z])pass|(?<![a-z])session(?=\\*[\"']?\s*[=:]\s*\\*[\"'][^\"'\\]{16})|secret(?:[_-]?key(?:_base)?)?|session[_-]?id|token|api[_-]?key|access[_-]?key|private[_-]?key|credentials?|passcode|(?<![a-z])(?:otp|pin|jwt))\\*[\"']?" + IS + r")"
                r"(?:((?<!\\)(?:\\\\)*\\[\"'])" + NAME + r"[^\"'\\\r\n]+|(\")" + NAME + r"(?![\s,}\]])(?:[^\"\\\r\n]|\\.)+|(')" + NAME + r"(?!(?:include|omit|same-origin)')(?:[^'\"\\\r\n]|\\.)+)", re.I), r"\1\2\3\4(hidden)"),
    (re.compile(r"(" + KEYS + IS + r")(?!(?:\d+(?:\.\d+)?|null|true|false|undefined|None|required|Optional|str|string)(?=[\s\"'\\,;&}\])\[]|$))" + NAME + PLAIN, re.I), r"\1(hidden)"),
    (re.compile(r"((?:password|passwd|passphrase|pwd|secret|passcode|(?<![a-z])(?:otp|pin)(?=\s*[=:]\s*\d{4}))" + IS + r")\d" + PLAIN[:-1] + "*", re.I), r"\1(hidden)"),
    (re.compile(r"((?:(?<![\w-])|(?<=\\[nrt]))(?:--(?:\w+[-_]){0,2}(?:password|passwd|passcode|otp|pin|secret|secret[-_]key|private[-_]key)(?:=|\s+)|--(?:(?!max)\w+[-_]){0,2}(?:token|api[-_]key)(?:=|\s+)(?!\d{1,6}\b)"
                r"|curl\b[^\n|;&\"\\]{0,200}?\s(?:(?:-b|--cookie)\s+|(?:-u|--user)\s+(?:\\?[\"'])?[^\s:\"'\\]+:)|(?:mysql|mariadb)(?:dump|admin)?\b[^\n|;&\"\\]{0,200}?\s-p(?!ort\b)))"
                r"(?:(\\?[\"'])(?![\s,}\]:])" + NAME + r"[^\"'\\\r\n]+|" + NAME + r"[^\s\"'\\]+)"), r"\1\2(hidden)"),  # command lines
    (re.compile(EDGE + r"(?:(?:sk|pk|rk)[-_](?=[\w-]*\d)[\w-]{12,}|gh[opusr]_\w{12,}|github_pat_\w{12,}|glpat-[\w-]{12,}|xox[a-z]-[\w-]{10,}|(?:AKIA|ASIA)[A-Z0-9]{12,}"
                r"|AIza[\w-]{20,}|GOCSPX-[\w-]{10,}|npm_\w{20,}|hf_\w{20,})"), "(hidden)"),
    (re.compile(r"(?<![\w.+-])[\w.+-]{1,64}@(?!\d)(?!(?:[\w-]+\.)*(?:example\.(?:com|org|net)|example|test|invalid|localhost)\b)"
                r"(?:[\w-]{1,63}\.){1,6}(?!(?:png|jpe?g|gif|svg|webp|avif|js|ts|css)\b)[a-z]{2,24}\b", re.I), "(email)"),
    (re.compile(r"(?:/Users|/home)/(?!Shared\b)[^/\s\"'\\:]+|(?:\b|(?<=\\[nrt]))[A-Z]:(?:\\{1,2}|/)Users(?:\\{1,2}|/)[^/\s\"'\\:]+", re.I), "~"),
]


def hide(s):
    """Take out passwords, tokens, keys, emails and home folders. JSON is read and cleaned value by value, so it stays JSON."""
    if s[:1] in ("{", "["):
        try:
            v = json.loads(s)
            new = clean(v)
            return s if new == v else json.dumps(new)
        except (ValueError, RecursionError):
            pass
    for rx, to in HIDE:
        s = rx.sub(to, s)
    return s


def clean(v, key=""):
    if isinstance(v, dict):
        return {hide(k): clean(x, k) for k, x in v.items()}
    if isinstance(v, list):
        return [clean(x, key) for x in v]
    if not isinstance(v, str) or not v:
        return v
    new = hide(v)
    if new != v or not re.search("pass|pwd|secret|token|key|auth|cookie|session|credential|(?<![a-z])(?:otp|pin|jwt)(?![a-z])", key, re.I):
        return new
    pair = '"%s": "%s"' % (key, re.sub(r"[\"'\\\s]", "_", v))
    return "(hidden)" if hide(pair) != pair and hide(pair).endswith('(hidden)"') else v


def hide_cmd(cmd):
    """The same for a list of arguments, where a flag and its secret are two items."""
    out = []
    for i, x in enumerate(cmd):
        h = hide(x)
        out.append("(hidden)" if h == x and i and hide(" ".join(cmd[:i + 1])).endswith("(hidden)") else h)
    return out
