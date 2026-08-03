#!/usr/bin/env python3
"""Generate David's local Obsidian-first personal CRM dashboard.

Private/local by default. Do not publish this output publicly without sanitizing.
"""
from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from html import escape

ROOT = Path('/root/personal-crm-dashboard')
DOCS = ROOT / 'docs'
NETWORK = Path('/root/obsidian/David OS/02 Network')
LINKEDIN = Path('/root/data/linkedin-archive/processed/connections_enriched.csv')
EXCLUDE_STEMS = {
    'People and Network Index',
    'Personal CRM Home',
    'Personal CRM',
    'Person Note Template',
    'LinkedIn CRM Import - 2026-07-07',
    'LinkedIn Connections Index',
    'New People Inbox',
    'Network LinkedIn Matching Report - 2026-08-03',
}

DATE_RE = re.compile(r'(20\d{2}-\d{2}-\d{2}|\b\d{1,2}\s+[A-Z][a-z]{2}\s+20\d{2}\b|\b[A-Z][a-z]{2}\s+\d{1,2},\s+20\d{2}\b)')
WIKILINK_RE = re.compile(r'\[\[([^\]|#]+)(?:#[^\]|]+)?(?:\|[^\]]+)?\]\]')


def norm_name(name: str) -> str:
    return re.sub(r'\s+', ' ', name.strip()).lower()


def norm_compact(name: str) -> str:
    """Aggressive name key for fuzzy CRM matching (e.g. McCarlie vs Mc Carlie)."""
    return re.sub(r'[^a-z0-9]+', '', name.lower())


def name_parts(name: str) -> list[str]:
    stop = {'and', 'the', 'foster', 'city', 'pluris', '26ers', 'ai', 'group'}
    return [p for p in re.split(r'[^A-Za-z0-9]+', name) if len(p) > 1 and p.lower() not in stop]


def slugify(name: str):
    return re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-') or 'contact'


def clean_md(text: str) -> str:
    text = re.sub(r'^---\n.*?\n---\n', '', text, flags=re.S)
    text = re.sub(r'\[\[([^\]|]+)\|([^\]]+)\]\]', r'\2', text)
    text = re.sub(r'\[\[([^\]]+)\]\]', r'\1', text)
    text = re.sub(r'\*\*(.*?)\*\*', r'\1', text)
    text = re.sub(r'`([^`]+)`', r'\1', text)
    return text.strip()


def first_h1(text: str, fallback: str) -> str:
    m = re.search(r'^#\s+(.+)$', text, re.M)
    return m.group(1).strip() if m else fallback


def sections(text: str) -> dict[str, str]:
    lines = text.splitlines()
    out: dict[str, list[str]] = {}
    cur = 'Overview'
    out[cur] = []
    for line in lines:
        m = re.match(r'^##\s+(.+?)\s*$', line)
        if m:
            cur = m.group(1).strip()
            out.setdefault(cur, [])
        else:
            out.setdefault(cur, []).append(line)
    return {k: '\n'.join(v).strip() for k, v in out.items() if '\n'.join(v).strip()}


def extract_section(sec: dict[str, str], names: list[str]) -> str:
    for wanted in names:
        for k, v in sec.items():
            if wanted.lower() in k.lower():
                return clean_md(v)
    return ''


def extract_bullets(text: str, limit: int = 8) -> list[str]:
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith('- '):
            out.append(clean_md(line[2:]).strip())
    return [x for x in out if x][:limit]


def parse_role_company(text: str) -> tuple[str, str]:
    role = company = ''
    for line in text.splitlines():
        l = clean_md(line.strip('- ').strip())
        m = re.match(r'(Role|Role/company|Position):\s*(.+)', l, re.I)
        if m and not role:
            role = m.group(2).strip()
        m = re.match(r'Company:\s*(.+)', l, re.I)
        if m and not company:
            company = m.group(1).strip()
        m = re.match(r'Role/company:\s*(.+)', l, re.I)
        if m and not role:
            role = m.group(1).strip()
    return role, company


def extract_interactions(text: str) -> list[dict]:
    interactions = []
    lines = text.splitlines()
    current = None
    for line in lines:
        m = re.match(r'^###\s+(.+?)\s*$', line)
        if m:
            title = clean_md(m.group(1).strip())
            date_match = DATE_RE.search(title)
            current = {'title': title, 'date': date_match.group(1) if date_match else '', 'notes': []}
            interactions.append(current)
            continue
        if current and re.match(r'^##\s+', line):
            current = None
            continue
        if current and line.strip().startswith('- '):
            current['notes'].append(clean_md(line.strip()[2:]))
    if interactions:
        return interactions[-12:]

    # Fallback: date-containing bullets anywhere in the note.
    fallback = []
    for line in lines:
        if line.strip().startswith('- ') and DATE_RE.search(line):
            txt = clean_md(line.strip()[2:])
            date_match = DATE_RE.search(txt)
            fallback.append({'title': txt[:95], 'date': date_match.group(1) if date_match else '', 'notes': [txt]})
    return fallback[-12:]


def extract_followups(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        m = re.match(r'\s*- \[[ xX]\]\s+(.+)', line)
        if m:
            val = clean_md(m.group(1)).strip()
            if val and len(val) > 2:
                out.append(val)
    return out[:10]


def segment_bucket(segments: str, note_text: str = '') -> str:
    s = (segments + ' ' + note_text[:1000]).lower()
    if 'stockbridge' in s:
        return 'Stockbridge'
    if 'ai' in s or 'automation' in s or 'data' in s:
        return 'AI / data'
    if 'real estate' in s or 'proptech' in s or 'investment' in s:
        return 'Real estate / finance'
    if 'south africa' in s or 'cricket' in s or 'sport' in s:
        return 'South Africa / sport'
    if 'foster city' in s or 'local' in s or 'family' in s or 'friend' in s:
        return 'Personal / local'
    if 'finance' in s or 'accounting' in s or 'cfo' in s or 'cpa' in s:
        return 'Finance / accounting'
    return 'General network'


def load_linkedin() -> dict[str, dict]:
    out = {}
    if not LINKEDIN.exists():
        return out
    with LINKEDIN.open(newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        for row in reader:
            name = row.get('Full Name') or f"{row.get('First Name','')} {row.get('Last Name','')}".strip()
            if not name:
                continue
            out[norm_name(name)] = {
                'name': name,
                'company': row.get('Company',''),
                'role': row.get('Position',''),
                'segments': row.get('Segments',''),
                'connected_on': row.get('Connected On',''),
                'connected_iso': row.get('Connected ISO',''),
                'linkedin_url': row.get('URL',''),
            }
    return out


def build_linkedin_match_indexes(linked: dict[str, dict]) -> tuple[dict[str, str], dict[str, list[str]]]:
    compact = {}
    first = {}
    for key, row in linked.items():
        compact[norm_compact(row['name'])] = key
        parts = name_parts(row['name'])
        if parts:
            first.setdefault(parts[0].lower(), []).append(key)
    return compact, first


def match_note_to_linkedin_key(note_name: str, note_text: str, linked: dict[str, dict], compact_idx: dict[str, str], first_idx: dict[str, list[str]]) -> str:
    """Return LinkedIn key for an Obsidian note, or '' if this is personal/non-LinkedIn.

    Strategy:
    - exact normalized name
    - aggressive compact match (Ryan McCarlie vs Ryan Mc Carlie)
    - title variant before dash (Stuart Wilson - Pluris)
    - single-first-name match only when context disambiguates company or candidate is unique
    """
    candidates = [note_name, re.split(r'\s+-\s+', note_name)[0].strip()]
    for cand in candidates:
        if norm_name(cand) in linked:
            return norm_name(cand)
        ck = norm_compact(cand)
        if ck in compact_idx:
            return compact_idx[ck]
    parts = name_parts(note_name)
    if not parts:
        return ''
    # For full-ish names, require all compact parts to appear in the LinkedIn name.
    if len(parts) >= 2:
        wanted = [p.lower() for p in parts[:2]]
        matches = []
        for k, row in linked.items():
            hay = row['name'].lower()
            if all(p in hay for p in wanted):
                matches.append(k)
        if len(matches) == 1:
            return matches[0]
    # For first-name-only notes like Dipesh, use note context/company to disambiguate.
    # Do not use first-name-only fallback for full names that failed exact matching.
    if len(parts) != 1:
        return ''
    first_name = parts[0].lower()
    cands = first_idx.get(first_name, [])
    if len(cands) == 1:
        return cands[0]
    if cands:
        note_lower = note_text.lower()
        scored = []
        for k in cands:
            row = linked[k]
            score = 0
            for field in ['company', 'role', 'segments']:
                val = (row.get(field) or '').lower()
                if val and val in note_lower:
                    score += 3
                for token in re.split(r'[^a-z0-9]+', val):
                    if len(token) > 4 and token in note_lower:
                        score += 1
            scored.append((score, k))
        scored.sort(reverse=True)
        if scored and scored[0][0] > 0 and (len(scored) == 1 or scored[0][0] > scored[1][0]):
            return scored[0][1]
    return ''


def load_notes(linked: dict[str, dict] | None = None) -> dict[str, dict]:
    notes = {}
    compact_idx, first_idx = build_linkedin_match_indexes(linked or {})
    for p in sorted(NETWORK.glob('*.md')):
        if p.stem in EXCLUDE_STEMS:
            continue
        text = p.read_text(encoding='utf-8', errors='ignore')
        name = first_h1(text, p.stem)
        linkedin_key = match_note_to_linkedin_key(name, text, linked or {}, compact_idx, first_idx) if linked else ''
        sec = sections(text)
        role_company_section = extract_section(sec, ['Role / background', 'Snapshot', 'Background', 'Context'])
        role, company = parse_role_company(role_company_section + '\n' + text)
        relationship = extract_section(sec, ['Relationship context', 'Context'])
        background = extract_section(sec, ['Role / background', 'Background', 'What I learned'])
        opportunity = extract_section(sec, ['Possible collaboration', 'Opportunity', 'How I might help', 'Work / business context'])
        followups = extract_followups(text)
        interactions = extract_interactions(text)
        related = sorted(set(WIKILINK_RE.findall(text)))[:20]
        source_bucket = 'LinkedIn match' if linkedin_key else 'Personal bucket'
        note_key = linkedin_key or norm_name(name)
        notes[note_key] = {
            'name': name,
            'linkedin_match_key': linkedin_key,
            'source_bucket': source_bucket,
            'note_path': str(p),
            'note_rel': str(p.relative_to(NETWORK.parent)),
            'role': role,
            'company': company,
            'relationship': relationship,
            'background': background,
            'opportunity': opportunity,
            'followups': followups,
            'interactions': interactions,
            'related': related,
            'note_text': clean_md(text)[:3500],
        }
    return notes


def build_contacts() -> list[dict]:
    linked = load_linkedin()
    notes = load_notes(linked)
    keys = sorted(set(linked) | set(notes), key=lambda k: (0 if k in notes else 1, k))
    contacts = []
    for k in keys:
        li = linked.get(k, {})
        nt = notes.get(k, {})
        name = nt.get('name') or li.get('name') or k.title()
        role = nt.get('role') or li.get('role') or ''
        company = nt.get('company') or li.get('company') or ''
        segments = li.get('segments','')
        relationship = nt.get('relationship','')
        if not relationship and segments:
            relationship = f"LinkedIn segment: {segments}."
        category = segment_bucket(segments, nt.get('note_text','') + ' ' + relationship)
        source_bucket = nt.get('source_bucket') or ('LinkedIn export' if li else 'Personal bucket')
        if source_bucket == 'Personal bucket':
            category = 'Personal bucket'
        has_note = bool(nt)
        priority = 0
        if has_note: priority += 20
        if nt.get('followups'): priority += 10
        if 'stockbridge' in (company + segments + relationship).lower(): priority += 8
        if any(word in (nt.get('opportunity','') + segments).lower() for word in ['ai', 'automation', 'data', 'crm', 'deal', 'acquisition']): priority += 6
        contacts.append({
            'id': slugify(name),
            'name': name,
            'company': company,
            'role': role,
            'title': ' · '.join(x for x in [role, company] if x),
            'category': category,
            'source_bucket': source_bucket,
            'linked_to_linkedin': bool(li),
            'note_linkedin_match': nt.get('linkedin_match_key',''),
            'segments': segments,
            'connected_on': li.get('connected_on',''),
            'linkedin_url': li.get('linkedin_url',''),
            'has_note': has_note,
            'note_path': nt.get('note_path',''),
            'note_rel': nt.get('note_rel',''),
            'relationship': relationship,
            'background': nt.get('background',''),
            'opportunity': nt.get('opportunity',''),
            'followups': nt.get('followups',[]),
            'interactions': nt.get('interactions',[]),
            'related': nt.get('related',[]),
            'note_text': nt.get('note_text',''),
            'priority': priority,
        })
    contacts.sort(key=lambda c: (-c['priority'], c['name'].lower()))
    return contacts


HTML = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>David Network OS</title>
<meta name="robots" content="noindex,nofollow">
<meta name="description" content="David's static personal CRM and relationship intelligence dashboard">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Geist:wght@400;450;500;550;600;650;700&family=Geist+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<style>
:root{--bg:#f3f1ec;--panel:#fffdf8;--panel2:#fbf8f1;--ink:#13110d;--ink2:#2d2a24;--muted:#716b61;--muted2:#9b9387;--line:#ded7ca;--line2:#ebe4d8;--blue:#2454ff;--green:#07966b;--amber:#c56b14;--red:#ca3a31;--violet:#7257d8;--cyan:#0788a8;--side:276px;--r:18px;--max:1500px;--shadow:0 1px 0 rgba(19,17,13,.04),0 18px 55px rgba(49,39,22,.09);--inner:inset 0 1px 0 rgba(255,255,255,.75)}
*{box-sizing:border-box}html{background:var(--bg);scroll-behavior:smooth}body{margin:0;min-height:100vh;background:radial-gradient(900px 480px at 82% -12%,rgba(36,84,255,.12),transparent 62%),radial-gradient(640px 360px at 8% 0%,rgba(197,107,20,.10),transparent 60%),linear-gradient(180deg,#f7f5ef 0%,var(--bg) 42%,#f1eee8 100%);color:var(--ink);font-family:'Geist',ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;font-size:14px;line-height:1.5;letter-spacing:-.011em;-webkit-font-smoothing:antialiased}body:before{content:"";position:fixed;inset:0;background:linear-gradient(90deg,rgba(222,215,202,.22) 1px,transparent 1px),linear-gradient(rgba(222,215,202,.22) 1px,transparent 1px);background-size:56px 56px;mask-image:linear-gradient(to bottom,rgba(0,0,0,.28),transparent 55%);pointer-events:none}.app{min-height:100vh}.side{position:fixed;inset:0 auto 0 0;width:var(--side);z-index:20;padding:18px 14px;display:flex;flex-direction:column;background:rgba(255,253,248,.78);border-right:1px solid rgba(222,215,202,.82);backdrop-filter:blur(22px);box-shadow:1px 0 0 rgba(255,255,255,.55)}.brand{display:flex;align-items:center;gap:11px;padding:8px 9px 18px;font-weight:650;letter-spacing:-.035em;font-size:15px;line-height:1.05}.brandMark{width:34px;height:34px;border-radius:11px;background:linear-gradient(135deg,#11100d,var(--blue));box-shadow:0 13px 30px rgba(36,84,255,.22);display:grid;place-items:center;color:#fff;font-size:18px}.brand small{display:block;margin-top:4px;font-size:10px;font-weight:650;letter-spacing:.14em;color:var(--muted2);text-transform:uppercase}.nav{display:flex;flex-direction:column;gap:5px}.nav button{appearance:none;border:0;background:transparent;color:#5f5a51;display:flex;align-items:center;gap:10px;padding:10px 11px;border-radius:12px;font:inherit;font-weight:550;font-size:13px;min-height:38px;text-align:left;cursor:pointer}.nav button:before{content:'';width:7px;height:7px;border-radius:99px;background:#c9c1b4}.nav button:hover{background:rgba(19,17,13,.045);color:var(--ink)}.nav button.active{background:#13110d;color:#fff;box-shadow:0 10px 30px rgba(19,17,13,.15)}.nav button.active:before{background:#75f0c0;box-shadow:0 0 0 3px rgba(117,240,192,.18)}.sideMeta{margin-top:auto;border-top:1px solid var(--line2);padding:16px 10px;color:var(--muted2);font-size:11px;line-height:1.6}.sideMeta strong{display:block;color:var(--muted);font-weight:550;margin-bottom:6px}.main{margin-left:var(--side);padding:26px 28px 54px}.shell{max-width:var(--max);margin:0 auto}.topbar{height:48px;display:flex;align-items:center;justify-content:space-between;margin-bottom:18px}.crumb{display:flex;align-items:center;gap:8px;color:var(--muted);font-size:12px;font-weight:550}.dotLive{width:8px;height:8px;border-radius:50%;background:var(--green);box-shadow:0 0 0 5px rgba(7,150,107,.11)}.chip,.pill{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--line);background:rgba(255,253,248,.72);color:#4c4740;border-radius:999px;padding:5px 9px;font-size:11px;font-weight:600;white-space:nowrap;box-shadow:var(--inner)}.hero{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(320px,.85fr);gap:16px;margin-bottom:16px}.panel,.metric,.card{background:rgba(255,253,248,.88);border:1px solid rgba(222,215,202,.9);border-radius:var(--r);box-shadow:var(--shadow),var(--inner);overflow:hidden;min-width:0}.overview{padding:26px 28px 24px;min-height:260px;position:relative}.overview:before{content:'';position:absolute;right:-90px;top:-120px;width:360px;height:360px;border-radius:50%;background:radial-gradient(circle,rgba(36,84,255,.14),transparent 64%);pointer-events:none}.eyebrow{color:var(--blue);font-size:11px;text-transform:uppercase;letter-spacing:.16em;font-weight:700;margin-bottom:9px}.h1{font-size:clamp(34px,5vw,62px);line-height:.95;letter-spacing:-.067em;margin:0 0 14px;font-weight:700}.lead{font-size:15px;line-height:1.62;color:var(--muted);max-width:820px;margin:0 0 16px}.metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-bottom:16px}.metric{padding:16px}.metricLabel{text-transform:uppercase;letter-spacing:.12em;color:var(--muted2);font-size:10px;font-weight:700}.metricVal{font-size:34px;font-weight:700;letter-spacing:-.06em}.metricDelta{color:var(--muted2);font-size:11px}.workspace{display:grid;grid-template-columns:minmax(360px,.8fr) minmax(440px,1.2fr);gap:16px}.listPanel,.detailPanel{padding:16px}.controls{display:grid;grid-template-columns:1fr;gap:9px;margin:0 0 12px}.input,.select{width:100%;border:1px solid var(--line);background:rgba(255,253,248,.82);border-radius:13px;color:var(--ink);padding:11px 12px;font:inherit;font-size:13px;box-shadow:var(--inner);outline:none}.input:focus,.select:focus{border-color:rgba(36,84,255,.42);box-shadow:0 0 0 4px rgba(36,84,255,.09),var(--inner)}.contactList{display:flex;flex-direction:column;gap:8px;max-height:calc(100vh - 245px);overflow:auto;padding-right:4px}.contactRow{appearance:none;border:1px solid rgba(222,215,202,.82);background:rgba(255,253,248,.70);border-radius:14px;padding:11px 12px;display:grid;grid-template-columns:minmax(0,1fr) auto;gap:10px;text-align:left;color:var(--ink);cursor:pointer;box-shadow:var(--inner)}.contactRow:hover{border-color:#cfc5b5;background:#fffdf8;transform:translateY(-1px)}.contactRow.active{background:#13110d;color:#fff;border-color:#13110d;box-shadow:0 14px 34px rgba(19,17,13,.16)}.contactRow.active .meta,.contactRow.active .rowSub{color:rgba(255,255,255,.64)}.rowName{font-size:14px;font-weight:650;letter-spacing:-.025em;line-height:1.2}.rowSub,.meta{color:var(--muted2);font-size:11px;font-weight:600}.rowBadge{font-family:'Geist Mono',monospace;font-size:10px;color:var(--blue);text-transform:uppercase}.contactRow.active .rowBadge{color:#75f0c0}.detailHead{display:flex;justify-content:space-between;gap:14px;align-items:flex-start;border-bottom:1px solid var(--line2);padding-bottom:15px;margin-bottom:14px}.detailHead h2{font-size:34px;line-height:1;margin:0 0 6px;letter-spacing:-.055em}.detailGrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.block{padding:14px 0;border-bottom:1px solid var(--line2)}.block h3{margin:0 0 7px;text-transform:uppercase;letter-spacing:.13em;font-size:10px;color:var(--muted2);font-weight:700}.block p,.block li{color:var(--ink2);line-height:1.58}.block ul{margin:0;padding-left:18px}.timeline{display:flex;flex-direction:column;gap:10px}.event{border:1px solid var(--line2);background:rgba(251,248,241,.75);border-radius:14px;padding:12px}.eventTitle{font-weight:650;letter-spacing:-.02em}.followup{display:flex;gap:9px;align-items:flex-start}.followup:before{content:'☐';font-family:'Geist Mono';color:var(--blue)}.empty{color:var(--muted);padding:24px;text-align:center}.footer{margin:22px 0 0;color:var(--muted2);font-size:11px;text-align:center}.link{color:var(--blue);text-decoration:none}.link:hover{text-decoration:underline}
@media(max-width:1100px){.hero,.workspace{grid-template-columns:1fr}.contactList{max-height:520px}.detailGrid{grid-template-columns:1fr}}
@media(max-width:900px){:root{--side:0px}.side{position:sticky;top:0;width:auto;height:auto;padding:10px 10px 8px;border-right:0;border-bottom:1px solid rgba(222,215,202,.9);overflow:hidden}.brand{padding:4px 8px 10px}.nav{flex-direction:row;overflow-x:auto;gap:6px;scrollbar-width:none}.nav::-webkit-scrollbar{display:none}.nav button{flex:0 0 auto;padding:8px 10px}.sideMeta{display:none}.main{margin-left:0;padding:16px 12px 42px}.topbar{height:auto}.metrics{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:560px){.metrics{grid-template-columns:1fr}.h1{font-size:31px}.detailHead{flex-direction:column}.detailHead h2{font-size:28px}.main{padding-left:10px;padding-right:10px}.panel,.metric,.card{border-radius:16px}.overview,.listPanel,.detailPanel{padding:14px}}
</style>
</head>
<body>
<div class="app">
  <aside class="side">
    <div class="brand"><div class="brandMark">⌁</div><div>David Network OS<small>Relationship command center</small></div></div>
    <div class="nav" id="nav"></div>
    <div class="sideMeta" id="sideMeta"></div>
  </aside>
  <main class="main"><div class="shell">
    <div class="topbar"><div class="crumb"><span class="dotLive"></span><span>GitHub Pages static CRM dashboard</span></div><div><span class="chip" id="generatedChip">Loading</span></div></div>
    <section class="hero">
      <div class="panel overview"><div class="eyebrow">Obsidian-first relationship memory</div><h1 class="h1">One click into any contact, touchpoint, and follow-up.</h1><p class="lead" id="heroCopy">Loading...</p><div id="heroPills"></div></div>
      <div class="panel listPanel"><h2 style="margin:0 0 8px;letter-spacing:-.04em">Open follow-ups</h2><div id="followupList"></div></div>
    </section>
    <section class="metrics" id="metrics"></section>
    <section class="workspace">
      <div class="panel listPanel">
        <div class="controls"><input class="input" id="search" placeholder="Search name, company, role, notes, follow-ups..."><select class="select" id="category"><option value="all">All categories</option></select><select class="select" id="sort"><option value="priority">Priority / noted first</option><option value="name">Name A-Z</option><option value="recent">Recently connected</option><option value="company">Company</option></select></div>
        <div class="meta" id="count"></div>
        <div class="contactList" id="contactList"></div>
      </div>
      <div class="panel detailPanel" id="detail"></div>
    </section>
    <div class="footer">Static relationship intelligence dashboard generated from Obsidian notes and LinkedIn export. Includes private network context, so keep the repo/location controlled.</div>
  </div></main>
</div>
<script>
const $=s=>document.querySelector(s);const esc=s=>String(s??'').replace(/[&<>"']/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
let DATA=[],SELECTED=null,FILTER='all';
function md(text){return esc(text||'').split('\n').filter(Boolean).map(x=>x.trim()).map(x=>x.startsWith('- ')?x.slice(2):x).join('<br>')}
function cats(){return [...new Set(DATA.map(c=>c.category).filter(Boolean))].sort()}
function scoreText(c){return [c.name,c.company,c.role,c.category,c.segments,c.relationship,c.background,c.opportunity,c.note_text,(c.followups||[]).join(' '),(c.interactions||[]).map(i=>[i.title,...(i.notes||[])].join(' ')).join(' ')].join(' ').toLowerCase()}
function filtered(){const q=$('#search').value.toLowerCase().trim();let list=DATA.filter(c=>FILTER==='all'||c.category===FILTER);if(q)list=list.filter(c=>scoreText(c).includes(q));const sort=$('#sort').value;list.sort((a,b)=>sort==='name'?a.name.localeCompare(b.name):sort==='company'?(a.company||'zz').localeCompare(b.company||'zz')||a.name.localeCompare(b.name):sort==='recent'?(b.connected_iso||'').localeCompare(a.connected_iso||''):(b.priority-a.priority)||a.name.localeCompare(b.name));return list}
function row(c){return `<button class="contactRow ${SELECTED&&SELECTED.id===c.id?'active':''}" onclick="selectContact('${esc(c.id)}')"><div><div class="rowName">${esc(c.name)}</div><div class="rowSub">${esc(c.title||c.category||'')}</div></div><div class="rowBadge">${c.followups?.length?'Follow-up':c.has_note?'Note':'LI'}</div></button>`}
function list(){const l=filtered();$('#count').textContent=`${l.length.toLocaleString()} contacts`;if(!SELECTED||!l.some(c=>c.id===SELECTED.id))SELECTED=l[0]||DATA[0];$('#contactList').innerHTML=l.map(row).join('')||'<div class="empty">No matching contacts.</div>';detail()}
function selectContact(id){SELECTED=DATA.find(c=>c.id===id)||SELECTED;list()}
function categoryButtons(){const counts=Object.fromEntries(cats().map(c=>[c,DATA.filter(x=>x.category===c).length]));$('#nav').innerHTML=['all',...cats()].map(c=>`<button class="${FILTER===c?'active':''}" onclick="FILTER='${esc(c)}';category.value='${esc(c)}';categoryButtons();list()">${esc(c==='all'?'All contacts':c)} ${c==='all'?DATA.length:counts[c]}</button>`).join('');$('#category').innerHTML=['all',...cats()].map(c=>`<option value="${esc(c)}">${esc(c==='all'?'All categories':c)}</option>`).join('');$('#category').value=FILTER}
function block(title,body){if(!body||(Array.isArray(body)&&!body.length))return '';if(Array.isArray(body))body='<ul>'+body.map(x=>`<li>${esc(x)}</li>`).join('')+'</ul>';else body='<p>'+md(body)+'</p>';return `<div class="block"><h3>${esc(title)}</h3>${body}</div>`}
function detail(){const c=SELECTED;if(!c){$('#detail').innerHTML='<div class="empty">Select a contact.</div>';return}const events=(c.interactions||[]).length?`<div class="timeline">${c.interactions.map(e=>`<div class="event"><div class="eventTitle">${esc(e.title)}</div>${(e.notes||[]).map(n=>`<p>${esc(n)}</p>`).join('')}</div>`).join('')}</div>`:'';const follow=(c.followups||[]).map(f=>`<div class="followup">${esc(f)}</div>`).join('');$('#detail').innerHTML=`<div class="detailHead"><div><div class="meta">${esc(c.category)} ${c.connected_on?'· Connected '+esc(c.connected_on):''}</div><h2>${esc(c.name)}</h2><div>${c.role?`<span class="pill">${esc(c.role)}</span>`:''}${c.company?`<span class="pill">${esc(c.company)}</span>`:''}${c.has_note?'<span class="pill">Obsidian note</span>':'<span class="pill">LinkedIn only</span>'}</div></div><div>${c.linkedin_url?`<a class="chip link" href="${esc(c.linkedin_url)}" target="_blank" rel="noopener">LinkedIn</a>`:''}</div></div>${block('How David knows them / relationship context',c.relationship)}${events?`<div class="block"><h3>Interaction timeline</h3>${events}</div>`:''}${follow?`<div class="block"><h3>Open follow-ups</h3>${follow}</div>`:''}${block('Opportunity / ways to help',c.opportunity)}${block('Background / notes',c.background||(!c.has_note?c.segments:''))}${block('Related notes',(c.related||[]).slice(0,12))}${c.note_path?`<div class="block"><h3>Source</h3><p><span class="meta">${esc(c.note_rel||c.note_path)}</span></p></div>`:''}`}
function metrics(){const noted=DATA.filter(c=>c.has_note).length, fups=DATA.reduce((n,c)=>n+(c.followups||[]).length,0), stock=DATA.filter(c=>c.category==='Stockbridge').length;$('#metrics').innerHTML=[['Contacts',DATA.length,'LinkedIn + Obsidian'],['With notes',noted,'Obsidian profiles'],['Open follow-ups',fups,'Across people notes'],['Stockbridge',stock,'Current work network']].map(x=>`<div class="metric"><div class="metricLabel">${x[0]}</div><div class="metricVal">${x[1].toLocaleString()}</div><div class="metricDelta">${x[2]}</div></div>`).join('')}
function followups(){const items=[];DATA.forEach(c=>(c.followups||[]).forEach(f=>items.push({name:c.name,id:c.id,text:f,cat:c.category})));$('#followupList').innerHTML=items.slice(0,8).map(x=>`<div class="event" onclick="selectContact('${esc(x.id)}')"><div class="eventTitle">${esc(x.name)}</div><p>${esc(x.text)}</p></div>`).join('')||'<p class="lead">No open checkbox follow-ups found yet.</p>'}
async function main(){const payload=await fetch('./contacts.json?v='+Date.now(),{cache:'no-store'}).then(r=>r.json());DATA=payload.contacts||[];$('#generatedChip').textContent='Generated '+new Date(payload.generated_at).toLocaleString();$('#sideMeta').innerHTML=`<strong>Generated</strong>${new Date(payload.generated_at).toLocaleString()}<br><br><strong>Sources</strong>${payload.sources.join('<br>')}`;$('#heroCopy').textContent=`${DATA.length.toLocaleString()} contacts from your LinkedIn export and Obsidian network notes, with ${DATA.filter(c=>c.has_note).length} richer person profiles and a click-through timeline for relationship memory.`;$('#heroPills').innerHTML=cats().map(c=>`<span class="pill">${esc(c)} · ${DATA.filter(x=>x.category===c).length}</span>`).join('');categoryButtons();metrics();followups();list();['search','sort'].forEach(id=>$('#'+id).addEventListener('input',list));$('#category').addEventListener('change',e=>{FILTER=e.target.value;categoryButtons();list()})}
main().catch(err=>{console.error(err);document.body.innerHTML='<pre style="padding:20px">'+esc(err.message)+'</pre>'})
</script>
</body>
</html>
'''


def main() -> None:
    DOCS.mkdir(parents=True, exist_ok=True)
    contacts = build_contacts()
    payload = {
        'generated_at': datetime.now().astimezone().isoformat(),
        'sources': [str(NETWORK), str(LINKEDIN)],
        'contacts': contacts,
    }
    (DOCS / 'contacts.json').write_text(json.dumps(payload, indent=2), encoding='utf-8')
    (DOCS / 'index.html').write_text(HTML, encoding='utf-8')
    print(json.dumps({
        'generated_at': payload['generated_at'],
        'contacts': len(contacts),
        'noted_contacts': sum(1 for c in contacts if c['has_note']),
        'followups': sum(len(c['followups']) for c in contacts),
        'dashboard': str(DOCS / 'index.html'),
    }, indent=2))


if __name__ == '__main__':
    main()
