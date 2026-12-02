"""Source repositories: the configured ones, and their merged indexes."""
import json
import time
import urllib.request
import urllib.error
from dataclasses import dataclass
from urllib.parse import urlparse

from tavern_shared.mods.base import ModManagerError, _parse_version, _warn, save_cfg
from tavern_shared.mods.manifest import _summary_from_dict


# The Modding Tavern's own sources, highest priority first: the mod site, then
# the TavernMods repo it took over from. Always on, can't be removed, and their
# mods are reviewed by the Modding Tavern. TavernLib's OfficialRepos is the same list.
OFFICIAL_REPOS = (
    "https://mods.townshiptale.dev",
    "https://raw.githubusercontent.com/ModdingTavern/TavernMods/main",
)
OFFICIAL_OWNER = "ModdingTavern"
# {"Author/Repo": base url} of user-added repos; OFFICIAL_REPOS are implicit.
CFG_REPOS_KEY = "mod_repos"
SUPPORTED_INDEX_MAJOR = 2
_INDEX_TTL_SECONDS = 300
_MAX_JSON_BYTES = 8 * 1024 * 1024    # TavernLib's MaxJsonBytes


def _get_json(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "TavernLauncher/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(_MAX_JSON_BYTES + 1)
        if len(body) > _MAX_JSON_BYTES:
            raise ModManagerError(f"{url} is over {_MAX_JSON_BYTES // (1024 * 1024)} MB; refusing it.")
        return json.loads(body.decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise ModManagerError(f"{urlparse(url).netloc} returned HTTP {e.code} for {url}")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ModManagerError(
            f"Couldn't reach {urlparse(url).netloc}: {getattr(e, 'reason', e)}")
    except ValueError:
        raise ModManagerError(f"{url} did not return valid JSON.")


def _norm(url):
    return (url or "").rstrip("/")


def _official_rank(url):
    """A source's priority: its place in OFFICIAL_REPOS, or len(OFFICIAL_REPOS)
    for any other source. Lower wins."""
    n = _norm(url)
    return next((i for i, u in enumerate(OFFICIAL_REPOS) if _norm(u) == n), len(OFFICIAL_REPOS))


def _is_official(url):
    return _official_rank(url) < len(OFFICIAL_REPOS)


def _repo_shorthand(url):
    """"Author/Repo" from a base URL's first two path segments. Never turned
    back into a URL except by looking up a repo already added under it."""
    path = urlparse(_norm(url)).path.strip("/").split("/")
    return "/".join(path[:2]) if len(path) >= 2 else _norm(url)


def _repo_owner(url):
    """Who a source belongs to: OFFICIAL_OWNER for an official source, else its
    GitHub owner, or None off GitHub."""
    if _is_official(url):
        return OFFICIAL_OWNER
    if urlparse(_norm(url)).netloc.lower() not in ("raw.githubusercontent.com", "github.com"):
        return None
    path = urlparse(_norm(url)).path.strip("/").split("/")
    return path[0] if path and path[0] else None


def is_own_mod(mod_id, source_repo):
    """Whether a mod is by the owner of the source it comes from: its id's
    owner part ("ModdingTavern.TavernEssentials") is the source's owner."""
    owner = _repo_owner(source_repo)
    return bool(owner) and mod_id.split(".", 1)[0].lower() == owner.lower()


def mod_repo_url(mod_id):
    """A mod's GitHub repository: ids are <github-user>.<github-repo>, as the TavernMods site links them."""
    owner, _, repo = (mod_id or "").partition(".")
    return f"https://github.com/{owner}/{repo}" if owner and repo else None


def _source_display(url):
    """"Author/Repo" on a GitHub host, the full URL anywhere else."""
    if urlparse(_norm(url)).netloc.lower() in ("raw.githubusercontent.com", "github.com"):
        return _repo_shorthand(url)
    return _norm(url)


def _user_repos(cfg):
    return {k: v for k, v in (cfg.get(CFG_REPOS_KEY) or {}).items() if not _is_official(v)}


def list_repos(cfg):
    """Configured repo base URLs: OFFICIAL_REPOS in priority order, then the user's."""
    return list(OFFICIAL_REPOS) + list(_user_repos(cfg).values())


def add_repo(cfg, url):
    """Adds a source after checking it serves a v2 index: the only way a URL
    becomes pullable."""
    url = _norm(url)
    if not url:
        raise ModManagerError("Enter a repository URL.")
    if not (url.startswith("http://") or url.startswith("https://")):
        raise ModManagerError("A repository URL must start with http:// or https://.")
    if url in [_norm(u) for u in list_repos(cfg)]:
        raise ModManagerError("That repository is already in your sources.")

    index = _get_json(f"{url}/repository.json")
    if not isinstance(index, dict) or not isinstance(index.get("mods"), dict):
        raise ModManagerError(
            "That URL didn't serve a valid mod index (no 'mods' object in "
            "repository.json). Double-check it's the raw-content base URL of a "
            "correctly structured repo.")
    if not _is_supported(index):
        raise ModManagerError(
            f"That repository's index is schema v{index.get('index_version')}, and "
            f"this launcher reads v{SUPPORTED_INDEX_MAJOR} only, so it would list "
            f"nothing from it.")

    shorthand = _repo_shorthand(url)
    named = dict(cfg.get(CFG_REPOS_KEY) or {})
    if shorthand in named and _norm(named[shorthand]) != url:
        raise ModManagerError(
            f"'{shorthand}' is already registered pointing at a different URL "
            f"({named[shorthand]}); remove it first if you want to repoint it.")
    named[shorthand] = url
    cfg[CFG_REPOS_KEY] = named
    save_cfg(cfg)


def remove_repo(cfg, ref):
    """By shorthand or URL; OFFICIAL_REPOS can't be removed."""
    if _is_official(ref) or any(_repo_shorthand(ref) == _repo_shorthand(u) for u in OFFICIAL_REPOS):
        raise ModManagerError("The Modding Tavern's own sources can't be removed.")
    cfg[CFG_REPOS_KEY] = {k: v for k, v in (cfg.get(CFG_REPOS_KEY) or {}).items()
                          if k != ref and _norm(v) != _norm(ref)}
    save_cfg(cfg)


def _is_supported(index):
    # An int, as TavernLib reads it: 2.0 == 2 in Python.
    iv = index.get("index_version")
    return isinstance(iv, int) and iv == SUPPORTED_INDEX_MAJOR


@dataclass
class Replacement:
    """One entry of a source's `replaced`: old_id is retired in favour of by."""
    old_id: str
    by: str
    note: str
    source_repo: str


@dataclass
class Incompatibility:
    """One entry of a source's `incompatible`: two mods that don't work
    together while each is below its `below` (None: at every version)."""
    below: dict                     # {mod id: first version that works, or None}
    note: str
    source_repo: str

    def other(self, mod_id):
        return next(i for i in self.below if i != mod_id)


@dataclass
class Withdrawal:
    """One entry of a source's `withdrawn`: a version nothing should install."""
    mod_id: str
    version: str
    reason: str
    source_repo: str


class ModIndex(list):
    """fetch_indexes' ModSummaries, with every source's replacements,
    incompatible pairs and withdrawn versions."""

    def __init__(self, summaries=(), replaced=(), incompatible=(), withdrawn=()):
        super().__init__(summaries)
        self.replaced = list(replaced)
        self.incompatible = list(incompatible)
        self.withdrawn = list(withdrawn)


def _whose_word(entries, source_repo):
    """The entry that counts among a mod's replacements or withdrawals. With
    source_repo, only that source's count: a source can retire only what it
    served, and the official sources count as one. Then the official sources'
    win in priority order, then the first source's."""
    if source_repo is not None:
        entries = [e for e in entries if _norm(e.source_repo) == _norm(source_repo)
                   or (_is_official(e.source_repo) and _is_official(source_repo))]
    return min(entries, key=lambda e: _official_rank(e.source_repo), default=None)


def replacement_for(index, mod_id, source_repo=None):
    """The Replacement of mod_id, whose word counting as in _whose_word."""
    return _whose_word([r for r in getattr(index, "replaced", ()) if r.old_id == mod_id], source_repo)


def replacement_of_unlisted(index, mod_id):
    """The Replacement to use for an id named without a source (a dependency,
    a pin, a modlist entry): only when no source lists the id and one lists
    its replacement."""
    listed = {s.id for s in index}
    if mod_id in listed:
        return None
    rep = replacement_for(index, mod_id)
    return rep if rep and rep.by in listed else None


def withdrawal_for(index, mod_id, version, source_repo=None):
    """The Withdrawal of mod_id at version, whose word counting as in _whose_word."""
    return _whose_word([w for w in getattr(index, "withdrawn", ())
                        if w.mod_id == mod_id and w.version == version], source_repo)


def unwithdrawn(index, mod_id, version):
    """What a pin on a withdrawn version means: its major's highest listed
    version, else None for the mod's latest. Withdrawn versions are never
    listed, so neither is one. Twin of TavernLib's ModReconciler.Unwithdraw."""
    try:
        major = _parse_version(version)[0]
    except ModManagerError:
        return None
    return max((s.highest() for s in index if s.id == mod_id and s.major == major),
               key=_parse_version, default=None)


def _below(version, first_working):
    try:
        return first_working is None or _parse_version(version) < _parse_version(first_working)
    except ModManagerError:
        return True         # an unreadable installed version: assume the worst


def clashes(index, versions):
    """The Incompatibilities that apply among `versions` ({mod id: version}),
    each pair once, whichever sources list it."""
    out, seen = [], set()
    for inc in getattr(index, "incompatible", ()):
        key = frozenset(inc.below)
        if key not in seen and all(i in versions and _below(versions[i], b) for i, b in inc.below.items()):
            seen.add(key)
            out.append(inc)
    return out


def _incompatibilities_from(index, base):
    raw = index.get("incompatible")
    out = []
    for entry in raw if isinstance(raw, list) else ():
        mods = entry.get("mods") if isinstance(entry, dict) else None
        if not (isinstance(mods, dict) and len({k.casefold() for k in mods}) == 2 == len(mods)
                and all(isinstance(side, dict) for side in mods.values())
                and isinstance(entry.get("note"), str)):
            continue
        below = {}
        for mod_id, side in mods.items():
            try:
                below[mod_id] = side["below"] if _parse_version(side.get("below")) else None
            except ModManagerError:
                below[mod_id] = None    # absent or unreadable: every version
        out.append(Incompatibility(below, entry["note"], base))
    return out


def _withdrawals_from(index, base):
    raw = index.get("withdrawn")
    return [Withdrawal(mod_id, version, reason, base)
            for mod_id, versions in (raw.items() if isinstance(raw, dict) else ())
            for version, reason in (versions.items() if isinstance(versions, dict) else ())
            if isinstance(reason, str)]


def _replacements_from(index, base):
    raw = index.get("replaced")
    out = []
    for old_id, entry in (raw.items() if isinstance(raw, dict) else ()):
        if isinstance(entry, dict) and isinstance(entry.get("by"), str) and entry["by"] != old_id:
            note = entry.get("note")
            out.append(Replacement(old_id, entry["by"], note if isinstance(note, str) else "", base))
    return out


_index_cache = {}   # base -> (fetched_at, (summaries, replacements, incompatibilities, withdrawals))


def _fetch_repo_index(base, force):
    """One repo's (ModSummaries, Replacements, Incompatibilities, Withdrawals),
    cached for _INDEX_TTL_SECONDS.
    A failed fetch or unsupported index warns and yields the stale cache or
    nothing."""
    base = _norm(base)
    now = time.time()
    hit = _index_cache.get(base)
    if not force and hit and now - hit[0] < _INDEX_TTL_SECONDS:
        return hit[1]
    try:
        index = _get_json(f"{base}/repository.json")
        if not isinstance(index, dict) or not _is_supported(index):
            iv = index.get("index_version") if isinstance(index, dict) else None
            raise ModManagerError(f"index schema v{iv}, this build supports "
                                  f"v{SUPPORTED_INDEX_MAJOR}")
    except ModManagerError as e:
        _warn(f"skipping repo {base}: {e}")
        return hit[1] if hit else ([], [], [], [])

    out = []
    mods = index.get("mods")
    for mod_id, by_major in (mods.items() if isinstance(mods, dict) else ()):
        if isinstance(by_major, dict):
            out += [s for s in (_summary_from_dict(e, mod_id, base)
                                for e in by_major.values() if isinstance(e, dict))
                    if s is not None]
    _index_cache[base] = (now, (out, _replacements_from(index, base),
                                _incompatibilities_from(index, base), _withdrawals_from(index, base)))
    return _index_cache[base][1]


def fetch_indexes(repo_bases, force=False):
    """Every repo's index merged to one entry per (id, major). An official
    source beats any other, and an earlier one in OFFICIAL_REPOS a later one,
    whatever the versions. Between other sources the highest version wins, and
    on a tie the first source. Carries every repo's replacements, incompatible
    pairs and withdrawn versions."""
    merged = {}   # (id, major) -> (ModSummary, rank)
    replaced, incompatible, withdrawn = [], [], []
    for base in repo_bases:
        rank = _official_rank(base)
        summaries, reps, incs, wds = _fetch_repo_index(base, force)
        replaced += reps
        incompatible += incs
        withdrawn += wds
        for s in summaries:
            key = (s.id, s.major)
            cur = merged.get(key)
            if (cur is None or rank < cur[1]
                    or (rank == cur[1]
                        and _parse_version(s.highest()) > _parse_version(cur[0].highest()))):
                merged[key] = (s, rank)
    return ModIndex((s for s, _rank in merged.values()), replaced, incompatible, withdrawn)
