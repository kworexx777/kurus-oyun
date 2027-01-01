"""robots.txt denetimi (RFC 9309): her sunucunun kuralları bir kez indirilir, yasak adrese hiç istek atılmaz.

- En uzun eşleşen kural geçerlidir, eşitlikte Allow kazanır; `*` ve `$` desteklenir (urllib.robotparser joker desteklemez).
- 4xx: dosya yok sayılır, kısıtlama yoktur. 5xx / ağ hatası: bu çalıştırmada erişim izni verilmiş sayılmaz (kısa süre sonra yeniden denenir).
- Crawl-delay varsa çağıran taraf istek aralığını ona yükseltir (WebHttp).
"""
from __future__ import annotations

import re
import threading
import time
import urllib.error
import urllib.request
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

AGENT = "kurusoyun"
TTL = 24 * 3600.0
ERROR_TTL = 300.0


class Rules:
    def __init__(self, rules: List[Tuple[bool, str]], delay: float = 0.0, reachable: bool = True) -> None:
        self.delay, self.reachable = delay, reachable
        self.rules = [(allow, len(path), self._compile(path)) for allow, path in rules if path]

    @staticmethod
    def _compile(path: str) -> "re.Pattern[str]":
        end = path.endswith("$")
        body = ".*".join(re.escape(p) for p in (path[:-1] if end else path).split("*"))
        return re.compile(body + ("$" if end else ""))

    def allowed(self, target: str) -> bool:
        if not self.reachable:
            return False
        best = (-1, True)
        for allow, size, rx in self.rules:
            if rx.match(target) and (size, allow) > best:
                best = (size, allow)
        return best[1]


def parse(text: str, agent: str = AGENT) -> Rules:
    """Bize adıyla yazılmış grup varsa o, yoksa `*` grubu uygulanır."""
    groups: List[Tuple[List[str], List[Tuple[bool, str]], List[float]]] = []
    in_agents = False
    for raw in text.lstrip("\ufeff").splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, value = (x.strip() for x in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if not in_agents:
                groups.append(([], [], []))
            groups[-1][0].append(value.lower())
            in_agents = True
        elif groups:
            if key in ("allow", "disallow"):
                in_agents = False
                groups[-1][1].append((key == "allow", value))
            elif key == "crawl-delay":
                in_agents = False
                try:
                    groups[-1][2].append(float(value))
                except ValueError:
                    pass
    mine = [g for g in groups if any(a != "*" and a and a in agent for a in g[0])] or [g for g in groups if "*" in g[0]]
    return Rules([r for g in mine for r in g[1]], max((d for g in mine for d in g[2]), default=0.0))


def _download(url: str, user_agent: str) -> Tuple[int, str]:
    req = urllib.request.Request(url, headers={"User-Agent": user_agent})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, r.read(512_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        exc.close()
        return exc.code, ""


class RobotsCache:
    def __init__(self, fetch: Callable[[str, str], Tuple[int, str]] = _download, clock: Callable[[], float] = time.monotonic) -> None:
        self._fetch, self._clock = fetch, clock
        self._lock = threading.Lock()
        self._hosts: Dict[str, threading.Lock] = {}
        self._cache: Dict[str, Tuple[float, Rules]] = {}

    def rules(self, url: str, user_agent: str) -> Rules:
        p = urlsplit(url)
        origin = f"{p.scheme}://{p.netloc}"
        with self._lock:
            gate = self._hosts.setdefault(origin, threading.Lock())
        with gate:
            hit = self._cache.get(origin)
            if hit and hit[0] > self._clock():
                return hit[1]
            try:
                status, text = self._fetch(origin + "/robots.txt", user_agent)
                ok = status < 500
                rules = parse(text) if status < 400 else Rules([], reachable=ok)
            except Exception:  # noqa: BLE001 - ağ hatası: izin varsayma
                ok, rules = False, Rules([], reachable=False)
            self._cache[origin] = (self._clock() + (TTL if ok else ERROR_TTL), rules)
            return rules


SHARED = RobotsCache()


def target_of(url: str) -> str:
    p = urlsplit(url)
    return (p.path or "/") + (f"?{p.query}" if p.query else "")


def check(url: str, user_agent: str, cache: Optional[RobotsCache] = None) -> Rules:
    return (cache or SHARED).rules(url, user_agent)
