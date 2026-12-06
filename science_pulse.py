#!/usr/bin/env python3
"""Science Pulse v2: crawl ~30 science feeds -> analyze -> docs/index.html.
Usage: python science_pulse.py [--serve] [--schedule] [--quiet]"""
import json, re, os, sys, math, difflib, hashlib, pathlib, argparse, subprocess, webbrowser
import datetime as dt
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
try:
    import feedparser, requests
except ImportError:
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "feedparser", "requests"])
    import feedparser, requests

ROOT = pathlib.Path(__file__).resolve().parent
OUT = ROOT / "docs"; OUT.mkdir(exist_ok=True)
KEEP_DAYS, RECENT_DAYS, PER_FEED, PER_PREPRINT = 60, 2, 60, 25
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36", "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/xml;q=0.8, */*;q=0.5", "Accept-Language": "en-US,en;q=0.9"}
FEEDS = {
 "Nature": "https://www.nature.com/nature.rss",
 "Science": "https://www.science.org/rss/news_current.xml",
 "Science News": "https://www.sciencenews.org/feed",
 "Scientific American": "http://rss.sciam.com/ScientificAmerican-Global",
 "ScienceDaily": "https://www.sciencedaily.com/rss/top/science.xml",
 "Phys.org": "https://phys.org/rss-feed/",
 "Medical Xpress": "https://medicalxpress.com/rss-feed/",
 "Tech Xplore": "https://techxplore.com/rss-feed/",
 "NASA": "https://www.nasa.gov/news-release/feed/",
 "ESA": "https://www.esa.int/rssfeed/Our_Activities/Space_Science",
 "MIT News": "https://news.mit.edu/rss/research",
 "Quanta": "https://api.quantamagazine.org/feed/",
 "New Scientist": "https://www.newscientist.com/feed/home/",
 "Live Science": "https://www.livescience.com/feeds/all",
 "EurekAlert": "https://www.eurekalert.org/rss.xml",
 "Ars Technica": "https://feeds.arstechnica.com/arstechnica/science",
 "Guardian Science": "https://www.theguardian.com/science/rss",
 "BBC Science": "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml",
 "NPR Science": "https://feeds.npr.org/1007/rss.xml",
 "NYT Science": "https://rss.nytimes.com/services/xml/rss/nyt/Science.xml",
 "Wired Science": "https://www.wired.com/feed/category/science/latest/rss",
 "Popular Science": "https://www.popsci.com/feed/",
 "ScienceAlert": "https://www.sciencealert.com/feed",
 "The Conversation": "https://theconversation.com/us/science/articles.atom",
 "Space.com": "https://www.space.com/feeds/all",
 "arXiv AI": "https://rss.arxiv.org/rss/cs.AI",
 "arXiv ML": "https://rss.arxiv.org/rss/cs.LG",
 "arXiv Astro": "https://rss.arxiv.org/rss/astro-ph",
 "arXiv Quantum": "https://rss.arxiv.org/rss/quant-ph",
 "arXiv Bio": "https://rss.arxiv.org/rss/q-bio",
 "bioRxiv": "https://connect.biorxiv.org/biorxiv_xml.php?subject=all",
}
CATS = {
 "Space": "space nasa planet mars moon lunar galaxy telescope star black hole asteroid comet orbit rocket satellite cosmic universe exoplanet webb solar astronomers".split(),
 "AI & Computing": "ai artificial intelligence machine learning neural llm algorithm computing computer robot chip software language model".split(),
 "Physics": "physics particle quantum photon laser superconductor fusion relativity dark matter boson neutrino magnetic".split(),
 "Biology & Genetics": "gene genetic dna rna cell species evolution protein crispr genome bacteria virus fossil animal plant microbiome".split(),
 "Medicine & Health": "cancer disease patients clinical trial drug vaccine treatment therapy health heart diabetes infection obesity".split(),
 "Neuroscience": "brain neuron neural cognitive memory sleep consciousness".split(),
 "Climate & Environment": "climate warming carbon emissions ocean ice sea ecosystem biodiversity pollution wildfire drought".split(),
 "Chemistry & Materials": "chemistry molecule material polymer catalyst battery graphene compound synthesis crystal".split(),
 "Earth Science": "earthquake volcano geology tectonic glacier atmosphere weather storm mineral".split(),
 "Energy": "energy solar battery nuclear fusion hydrogen grid renewable wind fuel".split(),
 "Math": "mathematics theorem proof prime equation conjecture".split(),
}
POS = set("breakthrough discover discovery cure novel promising improve success unlock record first better advance solves".split())
NEG = set("threat risk crisis decline danger warning harm death loss extinct fail collapse worst shrink disease outbreak".split())
STOP = set("""a about above after again all also an and any are as at be because been before being between both but by can could did do does down during each few for from further had has have having he her here his how i if in into is it its just more most my no nor not now of off on once only or other our out over own same she should so some such than that the their them then there these they this those through to too under until up very was we were what when where which while who why will with would you your new study scientists researchers found finds show shows say says reveals may one two first using used use via based research science news year years time people world way get make made like says could university according story led generated team scientists study published journal press release today findings results work among called many million billion per percent including around however often even much also found help helps may might new latest report reports reported suggests suggest part ago""".split())

import html as _html
BOILER = [r"ScienceAlert stories are written.*?subscribe here\.?", r"The post .*? appeared first on .*", r"Continue reading.*", r"Read more.*", r"Don.t miss a story.*", r"Sign up for .*newsletter.*"]
def clean(s):
    s = _html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    for b in BOILER: s = re.sub(b, " ", s, flags=re.I | re.S)
    return re.sub(r"\s+", " ", s).strip()

def words(text): return [t for t in re.findall(r"[a-z][a-z0-9\-]{2,}", text.lower()) if t not in STOP]
def toks(text):
    w = words(text); return set(w) | {f"{a} {b}" for a, b in zip(w, w[1:])}

def get_feed(item):
    src, url = item; err = "unknown"
    for _ in range(2):
        try:
            r = requests.get(url, timeout=20, headers=UA); r.raise_for_status()
            f = feedparser.parse(r.content); out = []
            kind = "preprint" if src.startswith(("arXiv", "bioRxiv")) else "news"
            for e in f.entries[:PER_PREPRINT if kind == "preprint" else PER_FEED]:
                t = clean(e.get("title"))
                if not t or not e.get("link"): continue
                p = e.get("published_parsed") or e.get("updated_parsed")
                d = dt.datetime(*p[:6], tzinfo=dt.timezone.utc) if p else dt.datetime.now(dt.timezone.utc)
                img = ""
                for k in ("media_content", "media_thumbnail"):
                    if e.get(k) and e[k][0].get("url"): img = e[k][0]["url"]; break
                if not img and e.get("enclosures") and "image" in e.enclosures[0].get("type", ""): img = e.enclosures[0].get("href", "")
                out.append(dict(id=hashlib.md5(e.link.encode()).hexdigest()[:12], title=t, url=e.link, source=src,
                                kind=kind, date=d.isoformat(), summary=clean(e.get("summary"))[:420], img=img))
            return src, out, len(out)
        except requests.HTTPError as ex: err = f"HTTP {ex.response.status_code}"
        except Exception as ex: err = f"{type(ex).__name__}"
    return src, [], f"error: {err}"

def categorize(a):
    low = a["title"].lower(); text = set(re.findall(r"[a-z]+", low + " " + a["summary"].lower()))
    sc = {c: sum(2 if w in low else 1 for w in ws if w in text) for c, ws in CATS.items()}
    if a["source"] in ("NASA", "ESA", "Space.com", "arXiv Astro"): sc["Space"] += 3
    if a["source"] in ("arXiv AI", "arXiv ML", "Tech Xplore"): sc["AI & Computing"] += 2
    if a["source"] in ("arXiv Quantum",): sc["Physics"] += 3
    if a["source"] in ("arXiv Bio", "bioRxiv"): sc["Biology & Genetics"] += 2
    if a["source"] == "Medical Xpress": sc["Medicine & Health"] += 2
    b = max(sc, key=sc.get); return b if sc[b] else "General Science"

def tone(a):
    w = set(words(a["title"] + " " + a["summary"])); s = len(w & POS) - len(w & NEG)
    return "positive" if s > 0 else "negative" if s < 0 else "neutral"

def main(open_browser=True):
    now = dt.datetime.now(dt.timezone.utc)
    hf = OUT / "history.json"
    hist = {a["id"]: a for a in json.loads(hf.read_text(encoding="utf-8"))} if hf.exists() else {}
    for a in hist.values(): a["title"] = clean(a["title"]); a["summary"] = clean(a["summary"])
    status = {}
    print(f"Fetching {len(FEEDS)} feeds in parallel (usually 20-60 seconds)...", flush=True)
    with ThreadPoolExecutor(10) as ex:
        for src, items, st in ex.map(get_feed, FEEDS.items()):
            status[src] = st
            print(f"  {'OK  ' if isinstance(st, int) else 'FAIL'} {src}: {st}", flush=True)
            for a in items:
                if a["id"] not in hist: a["first_seen"] = now.isoformat(); hist[a["id"]] = a
    cutoff = (now - dt.timedelta(days=KEEP_DAYS)).isoformat()
    arts = sorted((a for a in hist.values() if a["date"] >= cutoff), key=lambda a: a["date"], reverse=True)
    uniq, seen = [], []
    for a in arts:
        k = a["title"].lower()
        if any(difflib.SequenceMatcher(None, k, s).ratio() > .9 for s in seen[:300]): continue
        seen.append(k); uniq.append(a)
    arts = uniq; T = {}
    for a in arts:
        a["category"] = categorize(a); a["tone"] = tone(a)
        T[a["id"]] = toks(a["title"] + " " + a["title"] + " " + a["summary"])
    rc = (now - dt.timedelta(days=RECENT_DAYS)).isoformat()
    recent = [a for a in arts if a["date"] >= rc]; base = [a for a in arts if a["date"] < rc]
    df_r, df_b, srcs, rel = Counter(), Counter(), defaultdict(set), defaultdict(Counter)
    for a in recent:
        ts = T[a["id"]]
        for t in ts: df_r[t] += 1; srcs[t].add(a["source"])
    for a in base:
        for t in T[a["id"]]: df_b[t] += 1
    nr, nb = max(len(recent), 1), max(len(base), 1); kws = []
    for t, c in df_r.items():
        if c < 3 or len(srcs[t]) < 2: continue
        ratio = ((c + 1) / nr) / ((df_b[t] + 1) / nb)
        kws.append(dict(term=t, count=c, sources=len(srcs[t]), trend=round(ratio, 2),
                        score=round(c * math.log(1 + len(srcs[t])) * (2 if " " in t else 1) * min(ratio, 5), 2)))
    kws.sort(key=lambda k: -k["score"]); top, cov = [], set()
    for k in kws:
        if k["term"] in cov: continue
        top.append(k); cov |= set(k["term"].split())
        if len(top) >= 40: break
    days = [(now - dt.timedelta(days=i)).date().isoformat() for i in range(13, -1, -1)]
    for k in top:
        sp = Counter(); rl = Counter()
        for a in arts:
            if k["term"] in T[a["id"]]:
                if a["date"][:10] in days: sp[a["date"][:10]] += 1
                if a["date"] >= rc: rl.update(t for t in T[a["id"]] if " " not in t and t not in k["term"].split())
        k["spark"] = [sp[d] for d in days]
        k["related"] = [t for t, _ in rl.most_common(4)]
    ts_ = {k["term"]: k["score"] for k in kws[:300]}
    for a in arts:
        age = (now - dt.datetime.fromisoformat(a["date"])).total_seconds() / 86400
        a["heat"] = round(sum(ts_.get(t, 0) for t in T[a["id"]]) * math.exp(-age / 3), 1)
    # cross-source stories
    stories, used = [], set()
    rt = [(a, {w for w in words(a["title"])}) for a in recent]
    for i, (a, wa) in enumerate(rt):
        if a["id"] in used: continue
        grp = [a]
        for b, wb in rt[i + 1:]:
            if b["id"] in used or b["source"] in {g["source"] for g in grp}: continue
            if len(wa & wb) >= 2 and len(wa & wb) / max(len(wa | wb), 1) >= .25: grp.append(b)
        if len({g["source"] for g in grp}) >= 2:
            used |= {g["id"] for g in grp}
            stories.append(dict(title=a["title"], n=len(grp), items=[g["id"] for g in grp]))
    stories.sort(key=lambda s: -s["n"])
    ents = Counter(); ER = re.compile(r"\b(?:[A-Z][a-z]+(?:\s[A-Z][a-z]+)+|[A-Z]{2,}[a-z]*)\b"); bad = {s.lower() for s in FEEDS}
    for a in recent:
        for e in set(ER.findall(a["title"] + ". " + a["summary"])):
            if e.lower() not in bad and e.lower() not in STOP and e not in ("The", "NASA News"): ents[e] += 1
    cat_day = defaultdict(Counter)
    for a in arts: cat_day[a["category"]][a["date"][:10]] += 1
    brief = {}
    for a in sorted(recent, key=lambda x: -x["heat"]):
        brief.setdefault(a["category"], a["id"])
    ss = defaultdict(list)
    for a in arts: ss[a["source"]].append(a["heat"])
    data = dict(generated=now.isoformat(), days=days, feed_status=status, total=len(arts), recent=len(recent),
                keywords=top, stories=stories[:12], entities=[[e, c] for e, c in ents.most_common(20) if c >= 3],
                brief=brief, sources={s: dict(n=len(h), heat=round(sum(h) / len(h), 1)) for s, h in ss.items()},
                articles=arts[:1800], by_day=dict(sorted(Counter(a["date"][:10] for a in arts).items())),
                cat_day={c: dict(v) for c, v in cat_day.items()})
    hf.write_text(encoding="utf-8", data=json.dumps([{k: v for k, v in a.items() if k not in ("category", "heat", "tone")} for a in hist.values() if a["date"] >= cutoff]))
    (OUT / "data.json").write_text(json.dumps(data), encoding="utf-8")
    tpl = (ROOT / "template.html").read_text(encoding="utf-8")
    (OUT / "index.html").write_text(tpl.replace("__DATA__", json.dumps(data).replace("</", "<\\/")), encoding="utf-8")
    ok = sum(isinstance(v, int) for v in status.values())
    print(f"Done: {len(arts)} articles, {ok}/{len(FEEDS)} feeds OK -> {OUT/'index.html'}")
    if ok == 0: print("WARNING: no feed could be fetched. Check your internet connection / firewall / VPN.")
    if open_browser:
        try: os.startfile(str(OUT / "index.html"))
        except AttributeError: webbrowser.open((OUT / "index.html").as_uri())

def schedule():
    py, me = sys.executable, str(pathlib.Path(__file__).resolve())
    if os.name == "nt":
        subprocess.run(["schtasks", "/create", "/f", "/sc", "hourly", "/mo", "6", "/tn", "SciencePulse", "/tr", f'"{py}" "{me}" --quiet'])
    else:
        cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout
        cur = "\n".join(l for l in cur.splitlines() if "science_pulse" not in l)
        subprocess.run(["crontab", "-"], input=f'{cur}\n0 */6 * * * "{py}" "{me}" --quiet\n', text=True)
    print("Scheduled: runs every 6 hours.")

def serve(port=8000, hours=3):
    import http.server, threading, functools, time
    def loop():
        while True: time.sleep(hours * 3600); main(False)
    threading.Thread(target=loop, daemon=True).start()
    webbrowser.open(f"http://localhost:{port}")
    print(f"Serving on http://localhost:{port} (auto-refresh every {hours}h). Ctrl+C to stop.")
    http.server.ThreadingHTTPServer(("", port), functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(OUT))).serve_forever()

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--serve", action="store_true")
    ap.add_argument("--schedule", action="store_true"); ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    try:
        print("Science Pulse starting...", flush=True)
        if a.schedule: schedule()
        main(open_browser=not a.quiet and not a.serve)
        if a.serve: serve()
    except Exception:
        import traceback; traceback.print_exc()
        print("\nSomething went wrong - please copy the text above and send it to get help.")
        sys.exit(1)
