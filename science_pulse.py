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
KEEP_DAYS, RECENT_DAYS = 60, 2
LIMIT = {"news": 40, "journal": 25, "preprint": 15}
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36", "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/xml;q=0.8, */*;q=0.5", "Accept-Language": "en-US,en;q=0.9"}
ALIAS = {"astro": "Astronomy & Cosmology", "space": "Space & Spaceflight", "particle": "Particle & Nuclear Physics",
 "condensed": "Condensed Matter", "quantum": "Quantum", "physics": "Physics", "chem": "Chemistry", "materials": "Materials & Nano",
 "bio": "Biology & Genetics", "neuro": "Neuroscience", "med": "Medicine & Health", "earth": "Earth Science",
 "climate": "Climate & Environment", "energy": "Energy", "robot": "Robotics", "ai": "AI & Machine Learning",
 "computing": "Computing", "math": "Math"}

def load_sources():
    f = ROOT / "sources.txt"
    if not f.exists(): sys.exit("sources.txt not found next to science_pulse.py")
    out = {}
    for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"): continue
        p = [x.strip() for x in line.split("|")]
        if len(p) < 2 or not p[1].startswith("http"): print(f"  skipped sources.txt line {n}: {line[:60]}"); continue
        kind = p[3].lower() if len(p) > 3 and p[3] else "news"
        out[p[0]] = dict(url=p[1], field=ALIAS.get(p[2].lower(), "") if len(p) > 2 else "", kind=kind if kind in LIMIT else "news", tier=int(p[4]) if len(p) > 4 and p[4].isdigit() else 1)
    return out
SRC = load_sources()
CATS = {
 "Astronomy & Cosmology": "galaxy galaxies telescope star stars stellar cosmic cosmology universe exoplanet exoplanets webb hubble supernova pulsar nebula astronomers astrophysics redshift quasar".split(),
 "Space & Spaceflight": "nasa spacex rocket launch satellite orbit orbiter lunar moon mars rover astronaut astronauts spacecraft mission esa artemis starship probe asteroid comet".split(),
 "Particle & Nuclear Physics": "collider cern lhc boson higgs neutrino neutrinos quark quarks hadron hadrons muon nuclear proton protons neutron neutrons accelerator detector antimatter gluon".split(),
 "Condensed Matter": "superconductor superconductors superconductivity superconducting topological lattice superfluid spintronics magnon skyrmion magnetism magnetic spin semiconductor crystal phonon moire insulator graphene".split(),
 "Quantum": "quantum qubit qubits entanglement superposition photon photons teleportation".split(),
 "Physics": "physics laser optics plasma relativity gravity fluid thermodynamics physicists".split(),
 "Chemistry": "chemistry chemical chemists molecule molecules reaction catalyst synthesis compound solvent organic enzyme".split(),
 "Materials & Nano": "material materials nanomaterial nanomaterials nanoparticle nanoparticles nanotechnology polymer alloy ceramic coating composite nanotube metamaterial perovskite".split(),
 "Biology & Genetics": "gene genes genetic dna rna cell cells species evolution protein proteins crispr genome bacteria virus fossil animal animals plant plants microbiome".split(),
 "Neuroscience": "brain neuron neurons cognitive memory sleep consciousness neuroscience".split(),
 "Medicine & Health": "cancer disease patients clinical trial drug vaccine treatment therapy health heart diabetes infection obesity carcinoma tumor tumors diagnosis hospital".split(),
 "Earth Science": "earthquake earthquakes volcano geology tectonic seismic mantle crust mineral glacier sediment".split(),
 "Climate & Environment": "climate warming carbon emissions ocean ice sea ecosystem biodiversity pollution wildfire drought".split(),
 "Energy": "energy solar battery batteries hydrogen grid renewable wind fuel fusion".split(),
 "Robotics": "robot robots robotic robotics humanoid drone drones autonomous actuator exoskeleton gripper".split(),
 "AI & Machine Learning": "ai artificial intelligence llm llms gpt chatbot neural transformer".split(),
 "Computing": "computing computer chip processor software algorithm algorithms cybersecurity".split(),
 "Math": "mathematics mathematician theorem proof prime equation conjecture".split(),
}
POS = set("breakthrough discover discovery cure novel promising improve success unlock record first better advance solves".split())
NEG = set("threat risk crisis decline danger warning harm death loss extinct fail collapse worst shrink disease outbreak".split())
STOP = set("""a about above after again all also an and any are as at be because been before being between both but by can could did do does down during each few for from further had has have having he her here his how i if in into is it its just more most my no nor not now of off on once only or other our out over own same she should so some such than that the their them then there these they this those through to too under until up very was we were what when where which while who why will with would you your new study scientists researchers found finds show shows say says reveals may one two first using used use via based research science news year years time people world way get make made like says could university according story led generated team scientists study published journal press release today findings results work among called many million billion per percent including around however often even much also found help helps may might new latest report reports reported suggests suggest part ago""".split())

import html as _html
BOILER = [r"arXiv:\S+\s+Announce Type:\s*\S+\s+Abstract:\s*", r"[^.;]{0,90}Published online: \d{1,2} \w+ \d{4};?\s*(?:doi:\S+)?", r"\bdoi:\S+", r"[^.]{0,80}, EarlyView\.?",
 r"^\s*by [A-Z][^.]{0,220}?(?=\s(?:Background|Abstract|Introduction|Objective|Purpose|Methods|Summary)\b)", r"ScienceAlert stories are written.*?subscribe here\.?", r"The post .*? appeared first on .*", r"Continue reading.*", r"Read more.*", r"Don.t miss a story.*", r"Sign up for .*newsletter.*"]
GENERIC = set("""model models data systems system present investigate introduce introduces recent existing known exact structure structures across remains number field theory observations observation constraints coupled functional advanced scientific results effect effects role analysis approach method methods demonstrate demonstrates propose proposed novel paper article studies high low large small several different important recently current various main key given general provide provides well using order terms case cases fundamental physical performance properties""".split())
STOP |= set("doi online authors december november january february march april may june july august september october published abstract announce type arxiv cross replace earlyview background methods conclusions objective".split())

def outlet(s): return s.split()[0].lower()

def clean(s):
    s = _html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    for b in BOILER: s = re.sub(b, " ", s, flags=re.I | re.S)
    return re.sub(r"\s+", " ", s).strip()

def words(text): return [t for t in re.findall(r"[a-z][a-z0-9\-]{2,}", text.lower()) if t not in STOP]
def toks(text):
    w = words(text); return set(w) | {f"{a} {b}" for a, b in zip(w, w[1:])}

def get_feed(item):
    src, cfg = item; url = cfg["url"]; err = "unknown"
    for i in range(2):
        try:
            r = requests.get(url, timeout=30, headers=UA if i == 0 else {"User-Agent": "Mozilla/5.0", "Accept": "*/*"}); r.raise_for_status()
            f = feedparser.parse(r.content); out = []
            kind = cfg["kind"]
            for e in f.entries[:LIMIT[kind]]:
                t = clean(e.get("title"))
                if not t or not e.get("link"): continue
                p = e.get("published_parsed") or e.get("updated_parsed")
                d = dt.datetime(*p[:6], tzinfo=dt.timezone.utc) if p else dt.datetime.now(dt.timezone.utc)
                img = ""
                for k in ("media_content", "media_thumbnail"):
                    if e.get(k) and e[k][0].get("url"): img = e[k][0]["url"]; break
                if not img and e.get("enclosures") and "image" in e.enclosures[0].get("type", ""): img = e.enclosures[0].get("href", "")
                out.append(dict(id=hashlib.md5(e.link.encode()).hexdigest()[:12], title=t, url=e.link, source=src,
                                kind=kind, date=d.isoformat(), summary=clean(e.get("summary"))[:420 if kind == "news" else 700], img=img))
            return src, out, len(out)
        except requests.HTTPError as ex: err = f"HTTP {ex.response.status_code}"
        except Exception as ex: err = f"{type(ex).__name__}"
    return src, [], f"error: {err}"

PHRASE = {"machine learning": "AI & Machine Learning", "neural network": "AI & Machine Learning", "language model": "AI & Machine Learning", "deep learning": "AI & Machine Learning",
 "black hole": "Astronomy & Cosmology", "dark matter": "Astronomy & Cosmology", "gravitational wave": "Astronomy & Cosmology", "quantum comput": "Quantum",
 "clinical trial": "Medicine & Health", "climate change": "Climate & Environment", "sea level": "Climate & Environment", "solar cell": "Energy", "stem cell": "Biology & Genetics"}

def categorize(a):
    low = a["title"].lower(); text = set(re.findall(r"[a-z]+", low + " " + a["summary"].lower()))
    sc = {c: sum(2 if w in low else 1 for w in ws if w in text) for c, ws in CATS.items()}
    full = low + " " + a["summary"].lower()
    for ph, c in PHRASE.items():
        if ph in full: sc[c] += 3
    hint = SRC.get(a["source"], {}).get("field")
    if hint: sc[hint] += 4
    b = max(sc, key=sc.get); return b if sc[b] else "General Science"

def tone(a):
    w = set(words(a["title"] + " " + a["summary"])); s = len(w & POS) - len(w & NEG)
    return "positive" if s > 0 else "negative" if s < 0 else "neutral"

WIN = {"news": 2, "journal": 7, "preprint": 5}
TIERW = {1: 1.0, 2: 1.25, 3: 1.6}
ER = re.compile(r"\b(?:[A-Z][a-z]+(?:\s[A-Z][a-z]+)+|[A-Z]{2,}[a-z]*)\b")

def analyze(kind, arts, T, now):
    """Rank one stream (news / journal / preprint) on its own terms."""
    pool = [a for a in arts if a["kind"] == kind]
    rc = (now - dt.timedelta(days=WIN[kind])).isoformat()
    recent = [a for a in pool if a["date"] >= rc]; base = [a for a in pool if a["date"] < rc]
    fam = outlet if kind == "news" else (lambda x: x)
    df_r, df_b, srcs = Counter(), Counter(), defaultdict(set)
    for a in recent:
        for t in T[a["id"]]: df_r[t] += 1; srcs[t].add(fam(a["source"]))
    for a in base:
        for t in T[a["id"]]: df_b[t] += 1
    nr, nb = max(len(recent), 1), max(len(base), 1); kws = []
    for t, c in df_r.items():
        if c < 3 or len(srcs[t]) < 2 or all(w in GENERIC for w in t.split()): continue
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
        sp, rl = Counter(), Counter()
        for a in pool:
            if k["term"] in T[a["id"]]:
                if a["date"][:10] in days: sp[a["date"][:10]] += 1
                if a["date"] >= rc: rl.update(t for t in T[a["id"]] if " " not in t and t not in k["term"].split() and t not in GENERIC)
        k["spark"] = [sp[d] for d in days]; k["related"] = [t for t, _ in rl.most_common(4)]
    ts_ = {k["term"]: k["score"] for k in kws[:300]}
    for a in pool:
        age = (now - dt.datetime.fromisoformat(a["date"])).total_seconds() / 86400
        raw = sum(ts_.get(t, 0) for t in T[a["id"]]) / math.sqrt(max(len(T[a["id"]]), 1))
        if kind == "news": h = raw * math.exp(-age / 3)
        elif kind == "journal": h = raw * TIERW.get(a["tier"], 1) * math.exp(-age / 10)
        else: h = raw * (1 + .3 * (a["xl"] - 1)) * math.exp(-age / 4)
        a["heat"] = round(h, 1)
    stories, used, ents = [], set(), Counter()
    if kind == "news":
        rt = [(a, set(words(a["title"]))) for a in recent]
        for i, (a, wa) in enumerate(rt):
            if a["id"] in used: continue
            grp = [a]
            for b, wb in rt[i + 1:]:
                if b["id"] in used or outlet(b["source"]) in {outlet(g["source"]) for g in grp}: continue
                if len(wa & wb) >= 3 and len(wa & wb) / max(len(wa | wb), 1) >= .3: grp.append(b)
            if len({outlet(g["source"]) for g in grp}) >= 2:
                used |= {g["id"] for g in grp}
                stories.append(dict(title=a["title"], n=len(grp), items=[g["id"] for g in grp]))
                for g in grp: g["heat"] = round(g["heat"] * (1 + .25 * (len(grp) - 1)), 1)
        stories.sort(key=lambda x: -x["n"]); bad = {x.lower() for x in SRC}
        for a in recent:
            for e in set(ER.findall(a["title"] + ". " + a["summary"])):
                if e.lower() not in bad and e.lower() not in STOP and e not in ("The", "NASA News"): ents[e] += 1
    ranked = sorted(recent, key=lambda x: -x["heat"]); brief = {}
    for a in ranked: brief.setdefault(a["category"], a["id"])
    cat_day = defaultdict(Counter)
    for a in pool: cat_day[a["category"]][a["date"][:10]] += 1
    return dict(keywords=top, stories=stories[:12], entities=[[e, c] for e, c in ents.most_common(20) if c >= 3],
                brief=brief, top=[a["id"] for a in ranked[:10]], n=len(pool), recent=len(recent),
                active=Counter(a["source"] for a in recent).most_common(15),
                by_day=dict(sorted(Counter(a["date"][:10] for a in pool).items())), cat_day={c: dict(v) for c, v in cat_day.items()})

def main(open_browser=True):
    now = dt.datetime.now(dt.timezone.utc)
    hf = OUT / "history.json"
    hist = {a["id"]: a for a in json.loads(hf.read_text(encoding="utf-8"))} if hf.exists() else {}
    for a in hist.values():
        a["title"] = clean(a["title"]); a["summary"] = clean(a["summary"]); a.setdefault("srcs", [a["source"]])
    status = {}
    print(f"Fetching {len(SRC)} sources in parallel (usually 30-90 seconds)...", flush=True)
    with ThreadPoolExecutor(16) as ex:
        for src, items, st in ex.map(get_feed, SRC.items()):
            status[src] = st
            print(f"  {'OK  ' if isinstance(st, int) else 'FAIL'} {src}: {st}", flush=True)
            for a in items:
                h = hist.get(a["id"])
                if h is None: a["first_seen"] = now.isoformat(); a["srcs"] = [src]; hist[a["id"]] = a
                elif src not in h["srcs"]: h["srcs"].append(src)
    cutoff = (now - dt.timedelta(days=KEEP_DAYS)).isoformat()
    arts = sorted((a for a in hist.values() if a["date"] >= cutoff), key=lambda a: a["date"], reverse=True)
    uniq, seen = [], []
    for a in arts:
        k = a["title"].lower()
        if any(difflib.SequenceMatcher(None, k, x).ratio() > .9 for x in seen[:300]): continue
        seen.append(k); uniq.append(a)
    arts = uniq; T = {}
    for a in arts:
        a["category"] = categorize(a); a["tone"] = tone(a)
        a["tier"] = SRC.get(a["source"], {}).get("tier", 1); a["xl"] = len(set(a.get("srcs", [])))
        T[a["id"]] = toks(a["title"] + " " + a["title"] + " " + a["summary"])
    streams = {k: analyze(k, arts, T, now) for k in LIMIT}
    keep = []
    for k, lim in (("news", 1500), ("journal", 1500), ("preprint", 1000)):
        keep += [a for a in arts if a["kind"] == k][:lim]
    ss = defaultdict(list)
    for a in arts: ss[a["source"]].append(a["heat"])
    data = dict(generated=now.isoformat(), win=WIN, feed_status=status, src_kind={n: v["kind"] for n, v in SRC.items()},
                total=len(arts), streams=streams, sources={x: dict(n=len(h), heat=round(sum(h) / len(h), 1)) for x, h in ss.items()},
                articles=[{k: v for k, v in a.items() if k != "srcs"} for a in keep])
    hf.write_text(json.dumps([{k: v for k, v in a.items() if k not in ("category", "heat", "tone", "tier", "xl")} for a in hist.values() if a["date"] >= cutoff]), encoding="utf-8")
    (OUT / "data.json").write_text(json.dumps(data), encoding="utf-8")
    tpl = (ROOT / "template.html").read_text(encoding="utf-8")
    (OUT / "index.html").write_text(tpl.replace("__DATA__", json.dumps(data).replace("</", "<\\/")), encoding="utf-8")
    ok = sum(isinstance(v, int) for v in status.values())
    counts = ", ".join(k + " " + str(v["n"]) for k, v in streams.items())
    print("Done: " + str(len(arts)) + " items (" + counts + "), " + str(ok) + "/" + str(len(SRC)) + " feeds OK -> " + str(OUT / "index.html"))
    if ok == 0: print("WARNING: no feed could be fetched. Check your internet connection / firewall / VPN.")
    if open_browser:
        try: os.startfile(str(OUT / "index.html"))
        except AttributeError: webbrowser.open((OUT / "index.html").as_uri())

def check():
    import time; t0 = time.time(); bad = []
    print(f"Testing {len(SRC)} sources...", flush=True)
    with ThreadPoolExecutor(16) as ex:
        for src, items, st in ex.map(get_feed, SRC.items()):
            good = isinstance(st, int) and st > 0
            if not good: bad.append((src, st))
            print(f"  {'OK  ' if good else 'FAIL'} {src}: {st}", flush=True)
    print(f"\n{len(SRC) - len(bad)} OK / {len(bad)} failed in {time.time() - t0:.0f}s")
    for b in bad: print("  FAILED:", b[0], "->", b[1])
    print("(arXiv feeds are empty on weekends - that is normal.)")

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
    ap.add_argument("--schedule", action="store_true"); ap.add_argument("--quiet", action="store_true"); ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    try:
        print("Science Pulse starting...", flush=True)
        if a.check: check(); sys.exit(0)
        if a.schedule: schedule()
        main(open_browser=not a.quiet and not a.serve)
        if a.serve: serve()
    except Exception:
        import traceback; traceback.print_exc()
        print("\nSomething went wrong - please copy the text above and send it to get help.")
        sys.exit(1)
