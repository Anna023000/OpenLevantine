"""Build crawlable dictionary and blog pages from the public Pages artifact."""
import argparse
from collections import defaultdict
import hashlib
from html import escape
import json
from pathlib import Path
import re
from shutil import copyfile
from urllib.parse import quote, unquote, urlsplit
import unicodedata
from xml.etree import ElementTree as ET


HERE = Path(__file__).resolve().parent
MARKS = re.compile(r'[\u0610-\u061a\u0640\u064b-\u065f\u0670\u06d6-\u06ed\u200e\u200f]')
ALIF = str.maketrans('أإآٱ', 'اااا')
ALPHABET = 'ابتثجحخدذرزسشصضطظعغفقكلمنهوي'
INITIALS = {'ء': 'ا', 'ؤ': 'و', 'ئ': 'ي', 'ة': 'ت', 'ى': 'ي', 'ی': 'ي', 'چ': 'ج'}
LICENSE = 'https://creativecommons.org/licenses/by-sa/4.0/'
SITE_TITLE = 'OpenLevantine – Free Levantine Arabic Dictionary'
SITE_DESC = 'Free Palestinian Arabic dictionary with over 18,000 entries from open-source dictionaries. Selected YouTube videos, sentence-by-sentence playback and one-click word lookup.'
FAVICON_FILENAME = 'favicon.png'
FAVICON_LINK = f'<link rel="icon" type="image/png" sizes="96x96" href="/{FAVICON_FILENAME}">'
WEB_ANALYTICS = (
    '<script defer src="/assets/usage.js" '
    'data-beacon=\'{"token":"3465a4f98d2042388951c1a551d1b1fa"}\'></script>'
)


def with_web_analytics(html):
    body, closing_tag, tail = html.rpartition('</body>')
    if not closing_tag:
        raise ValueError('Cannot add Web Analytics without a closing body tag.')
    notice = '<a href="/privacy.html">Privacy</a>'
    if '</footer>' in body:
        body = body.replace('</footer>', ' ' + notice + '</footer>', 1) if '<div class="wrap ft">' not in body else body.replace('<span>OpenLevantine</span>', '<span>OpenLevantine</span>' + notice, 1)
    return body + WEB_ANALYTICS + '\n' + closing_tag + tail


def plain(word):
    return ' '.join(MARKS.sub('', unicodedata.normalize('NFC', word)).split())


def slug(word):
    # Mirror the public app’s plain() normalization. Preserve significant Arabic letters.
    return plain(word).replace(' ', '-')


def roman(text):
    text = unicodedata.normalize('NFC', (text or '').replace('ː', '\u0304'))
    for raw, displayed in [('ħ', 'ḥ'), ('ʃ', 'š'), ('tˤ', 'ṭ'), ('sˤ', 'ṣ'), ('dˤ', 'ḍ'),
                           ('ðˤ', 'ẓ'), ('x', 'ḵ'), ('ɣ', 'ḡ'), ('ʒ', 'ž')]:
        text = text.replace(raw, displayed)
    return text


def ar(word):
    # The source also has a few words transcribed in Hebrew script.
    language = 'he' if re.search(r'[\u0590-\u05ff]', word) else 'ar'
    return f'<bdi lang="{language}" dir="rtl">{escape(word)}</bdi>'


def link(url, label):
    return f'<a href="{escape(url)}">{label}</a>'


def credit(url, label):
    if urlsplit(url).scheme != 'https':
        raise ValueError(f'Expected an HTTPS attribution URL: {url}')
    return link(url, escape(label))


def word_url(key):
    return '/dictionary/' + quote(key, safe='') + '/'


def page(origin, url, title, summary, content):
    full_title = escape(title + ' | OpenLevantine')
    canonical = escape(origin + url)
    summary = escape(summary)
    return f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{full_title}</title>
<meta name="description" content="{summary}">
<link rel="canonical" href="{canonical}">
{FAVICON_LINK}
<meta property="og:type" content="website">
<meta property="og:site_name" content="OpenLevantine">
<meta property="og:title" content="{full_title}">
<meta property="og:description" content="{summary}">
<meta property="og:url" content="{canonical}">
<link rel="stylesheet" href="/assets/dictionary-pages.css">
</head>
<body>
<a class="skip" href="#content">Skip to content</a>
<header class="mast"><div class="container">
<a class="brand" href="/">OpenLevantine</a>
<nav aria-label="Main"><a href="/">Search</a><a href="/blog/">Blog</a></nav>
</div></header>
<main id="content" class="container">
{content}
</main>
<footer class="container"><a href="/">OpenLevantine</a> · Palestinian and Levantine Arabic</footer>
</body>
</html>
'''


def word_app(site, groups):
    """Reuse the released dictionary UI at crawlable word URLs."""
    home = (site / 'index.html').read_text(encoding='utf-8')
    body, = re.findall(r'<body>(.*?)</body>', home, re.S)
    css, = re.findall(r'<style>(.*?)</style>', home, re.S)
    for file in re.findall(r'<link rel="stylesheet" href="(assets/watch-[0-9a-f]+[.]css)">', home):
        css += (site / file).read_text(encoding='utf-8')
    shell, _, _ = body.partition('<script>')
    scripts = re.findall(r'<script>(.*?)</script>', body, re.S)
    if not scripts or shell.count('<main id="main">') != 1:
        raise ValueError('Cannot reuse the interactive dictionary layout.')
    script = '\n;\n'.join(scripts)
    route = "location.hash.slice(1).split('?')"
    navigation = "function goto(k){if(location.hash==='#'+k)renderPage();else location.hash=k}"
    if script.count(route) != 1 or script.count(navigation) != 1:
        raise ValueError('Review the interactive dictionary routing.')
    script = script.replace(route, "initialWordHash().slice(1).split('?')", 1)
    script = script.replace(navigation, "function goto(k){location.assign('/#'+k)}", 1)
    # Keep the server-rendered entry until the interactive version is ready.
    def adapt(original, replacement):
        nonlocal script
        if script.count(original) != 1:
            raise ValueError(f'Review word-page rendering: {original}')
        script = script.replace(original, replacement)
    adapt("if(!lexReady&&args.get('id')){", "if(!lexReady&&args.get('id')){if(main.querySelector('.wordFallback'))return;")
    adapt("if(lexReady)renderPage();else main.innerHTML=", "if(lexReady)renderPage();else if(!main.querySelector('.wordFallback'))main.innerHTML=")
    adapt('''main.innerHTML='<article class="entry"''', '''if(!main.querySelector(".wordFallback"))main.innerHTML='<article class="entry"''')
    adapt("el.innerHTML='<p class=\"hint\">Opening entry", "if(!el.querySelector('.wordFallback'))el.innerHTML='<p class=\"hint\">Opening entry")
    adapt("catch(error){el.innerHTML='<p>Could not load this entry.", "catch(error){if(!el.querySelector('.wordFallback'))el.innerHTML='<p>Could not load this entry.")
    adapt("document.title=route==='dictionary'?", "if(!main.dataset.wordEntries)document.title=route==='dictionary'?")
    adapt("selected=i;document.title=heads[i][0]", "selected=i;if(!main.dataset.wordEntries)document.title=heads[i][0]")
    # Keep family links on real word URLs after the interactive view replaces the HTML.
    # Records with no published definition still use the app's search route.
    published = {head[6] for entries in groups.values() for head, _ in entries}
    missing = [i for i, h in enumerate(load_data(site, 'heads')) if h[6] not in published]
    adapt('function wordFamily(i,rt){', """
function familyHref(i){
 if(UNLISTED.includes(i))return idHref(i);
 const key=plain(heads[i][0]).replaceAll(' ','-');
 return '/dictionary/'+encodeURIComponent(key)+'/#'+encodeURIComponent(heads[i][6]);
}
function wordFamily(i,rt){""".replace('UNLISTED', json.dumps(missing)))
    adapt("""class="relative" href="'+idHref(x)+'""", """class="relative" href="'+esc(familyHref(x))+'""")
    script = """'use strict';
function initialWordHash(){
 const entries=JSON.parse(document.querySelector('main').dataset.wordEntries);
 let hash='';
 try{hash=decodeURIComponent(location.hash.slice(1))}catch{}
 const selected=entries.find(([id,...aliases])=>id===hash||aliases.includes(hash));
 return '#dictionary?id='+encodeURIComponent((selected||entries[0])[0]);
}
""" + script
    css = css.replace('"assets/', '"/assets/') + """
.wordBrowse{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;
 gap:12px 24px;margin:24px auto;padding:18px 0;border-top:1px solid currentColor;font-size:.94rem}
.wordBrowse a{color:inherit;text-decoration:underline;text-underline-offset:.22em;overflow-wrap:anywhere}
.wordBrowse bdi{font-size:1.25em}
"""

    def asset(name, data, extension):
        encoded = data.encode('utf-8')
        path = f'assets/{name}-{hashlib.sha256(encoded).hexdigest()[:12]}.{extension}'
        (site / path).write_bytes(encoded)
        return '/' + path

    return (shell.replace('href="#', 'href="/#'),
            asset('entry-app', css, 'css'), asset('entry-app', script, 'js'))


def interactive_word_page(html, url, entries, app, browse):
    shell, css, script = app
    template, _, old_body = html.partition('<body>')
    content, = re.findall(r'<main id="content" class="container">(.*?)</main>', old_body, re.S)
    # Preserve the original HTML and its individual entry anchors for readers without JS.
    ids = [[head[6], *head[7]] for head, _ in entries]
    dataset = f'data-word-entries="{escape(json.dumps(ids, ensure_ascii=False))}"'
    content = content.replace('href="#', f'href="{escape(url)}#')
    content = (f'<main id="main" {dataset}>'
               '<article class="entry" id="entry">'
               f'<section class="wrap container wordFallback" id="content">{content}</section></article></main>')
    # Keep the directory and neighbours outside the part replaced by renderPage().
    shell = re.sub(r'<main id="main">.*?</main>', lambda _: content + browse, shell, count=1, flags=re.S)
    css_link = f'<link rel="stylesheet" href="{css}">'
    template = template.replace('<link rel="stylesheet" href="/assets/dictionary-pages.css">',
                                css_link + '\n<base href="/">', 1)
    return (template + '<body>' + shell
            + f'<script defer src="{script}"></script>'
            + '</body>\n</html>\n')


def examples(rows):
    return ''.join(f'<figure class="example"><div>{ar(a)}</div>'
                   + (f'<div class="pron">{escape(roman(t))}</div>' if t else '')
                   + (f'<figcaption>{escape(e)}</figcaption>' if e else '')
                   + '</figure>' for a, t, e, *_ in rows if a)


PARTICIPLE_ROLES = ('active participle', 'active participle · feminine', 'active participle · plural')


def form_tables(tables, inferred, participles, labels=None):
    blocks = []
    for number, (kind, rows) in enumerate(tables):
        label = 'Inflection' if kind == 'inflections' else 'Conjugation'
        if labels:
            label += ' · ' + escape(labels[0][number])
        elif kind == 'north-levantine':
            label += ' · North Levantine'
        elif kind == 'conjugations' and any(k == 'north-levantine' for k, _ in tables):
            label += ' · South Levantine'
        lines = []
        for row in rows:
            cells = []
            for value, heading, columns, row_count in row:
                tag = 'th' if heading else 'td'
                cells.append(f'<{tag} colspan="{int(columns)}" rowspan="{int(row_count)}">'
                             f'<bdi>{escape(value)}</bdi></{tag}>')
            lines.append('<tr>' + ''.join(cells) + '</tr>')
        blocks.append(f'<details><summary>{label}</summary><div class="table"><table aria-label="{label}">'
                      + ''.join(lines) + '</table></div>')
    if not tables or labels:
        people = {'1sg': 'I', '2msg': 'You (m)', '2fsg': 'You (f)', '3msg': 'He', '3fsg': 'She',
                  '1pl': 'We', '2pl': 'You (pl)', '3pl': 'They'}
        for number, record in enumerate(inferred):
            kinds = [kind for kind in ('past', 'present', 'subjunctive', 'imperative') if kind in record]
            if not kinds:
                continue
            headings = ''.join(f'<th scope="col">{kind.capitalize()}</th>' for kind in kinds)
            lines = []
            for person, label in people.items():
                cells = ''.join(f'<td>{ar(record[kind][person])}</td>' if record[kind].get(person) else '<td>–</td>'
                                for kind in kinds)
                lines.append(f'<tr><th scope="row">{label}</th>{cells}</tr>')
            suffix = ' · ' + escape(labels[1][number]) if labels else ''
            blocks.append(f'<details><summary>Conjugation · inferred{suffix}</summary><p>Predicted from related verb patterns.</p>'
                          f'<div class="table"><table aria-label="Inferred conjugation"><tr><th scope="col">Person</th>'
                          + headings + '</tr>' + ''.join(lines) + '</table></div>')
    if participles:
        conjugation = next((n for n, block in enumerate(blocks)
                            if block.startswith('<details><summary>Conjugation')), None)
        if conjugation is None:
            blocks.append('<details><summary>Conjugation</summary>' + participles)
        else:
            blocks[conjugation] += participles
    return ''.join(block + '</details>' for block in blocks)


def sources(maknuune, wiktionary, references, audio, participle_table, extra_credit=None):
    items = [escape(extra_credit)] if extra_credit else []
    if maknuune:
        items.append(credit('https://sites.google.com/nyu.edu/palestine-lexicon/download', 'Maknuune')
                     + ' · © Shahd Dibas and CAMeL Lab, New York University Abu Dhabi · v1.0.1 TSV IDs '
                     + escape(', '.join(maknuune)))
    for urls, label in [(wiktionary, 'Revision'), (references, 'Conjugation reference')]:
        if urls:
            items.append('English Wiktionary contributors · ' +
                         ' · '.join(credit(url, f'{label} {n}' if len(urls) > 1 else label)
                                    for n, url in enumerate(urls, 1)))
    if participle_table:
        items.append(f'Active participle checked against Lingualism · Palestinian Arabic Verbs · Table {int(participle_table)}')
    for n, (_, _, creator, url, *_) in enumerate(audio, 1):
        items.append(credit(url, f'Recording {n} · Wikimedia Commons') + ' · ' + escape(creator)
                     + ' · Unedited MP3 · ' + credit(LICENSE, 'CC BY-SA 4.0'))
    return ('<details><summary>Sources &amp; credits</summary><ul><li>' + '</li><li>'.join(items)
            + '</li></ul><p>OpenLevantine grouped senses, standardized transliteration and reformatted forms '
              'and tables where applicable. Adapted dictionary content is shared under '
            + credit(LICENSE, 'CC BY-SA 4.0') + '.</p></details>')


def render_record(head, record, sounds, roots, targets):
    word, pron, pos, _, root, _, record_id, legacy_ids = head[:8]
    definitions, forms, audio, extra, maknuune, wiki, tables, inferred, refs, genders = record[:10]
    construct, participle_source = (record[10:] + [None, None])[:2]
    shapes = list(dict.fromkeys((a, t, role, region, derived, *(note + ['', ''])[:2])
                               for a, t, role, region, derived, *note in forms
                               if role != 'phrase' and role not in PARTICIPLE_ROLES
                               and (a != word or (t and t != pron) or (len(note) > 1 and note[1]))))
    def form_link(word, target):
        if not target:return ar(word)
        # A merged spelling may only be a redirect. Link to the actual entry ID.
        url = word_url(targets[target]) + '#' if target in targets else '/#dictionary?id='
        return link(url + quote(target, safe=''), ar(word))

    participles = {}
    if pos == 'Verb':
        for a, t, role, region, derived, *note in forms:
            if role in PARTICIPLE_ROLES:
                participles.setdefault(role, (a, t, role, region, derived, *(note + ['', ''])[:2]))
    if masculine := participles.get(PARTICIPLE_ROLES[0]):
        shapes.append(masculine)
    participle_table = ''
    if participles:
        cells = []
        for role in PARTICIPLE_ROLES:
            if form := participles.get(role):
                a, t, _, _, derived, _, target = form
                inferred_note = ' <span class="muted">inferred</span>' if derived else ''
                cells.append(f'<td>{form_link(a, target)} {escape(roman(t))}{inferred_note}</td>')
            else:
                cells.append('<td>–</td>')
        participle_table = ('<div class="table"><table aria-label="Active participle"><thead><tr><td></td>'
                            '<th scope="col">Masculine</th><th scope="col">Feminine</th><th scope="col">Plural</th>'
                            '</tr></thead><tbody><tr><th scope="row">Active participle</th>'
                            + ''.join(cells) + '</tr></tbody></table></div>')

    def meaning(index, gloss):
        if index or not construct:
            return escape(gloss)
        base_word, base_reading, target = construct
        suffix = '' if gloss.lower().startswith('construct state of ') else ' · ' + escape(gloss)
        return f'Construct state of {form_link(base_word, target)} <i>({escape(roman(base_reading))})</i>{suffix}'
    readings = {a: roman(t) for a, t, *_ in forms if t}
    anchors = ''.join(f'<span id="{escape(ident)}"></span>' for ident in legacy_ids)
    content = [f'<section class="record" id="{escape(record_id)}">{anchors}<h2>{ar(word)}'
               + (f' <span class="pron">{escape(roman(pron))}</span>' if pron else '') + '</h2>']
    for spelling, reading, note, *_ in (head[9] if len(head)>9 else []):
        suffix = f' ({escape(note)})' if note else ''
        content.append(f'<p class="muted">{ar(spelling)} {escape(roman(reading))}{suffix}</p>')
    if len(record) > 13 and record[13]:
        content.append(f'<p class="muted">Also written as {ar(record[13])}</p>')
    if len(record) > 16 and record[16]:
        variant, reading, region = record[16]
        content.append(f'<p class="muted">{ar(variant)} {escape(roman(reading))} ({escape(region)})</p>')
    attributes = [pos, *genders]
    content.append('<p class="muted">' + escape(' · '.join(filter(None, attributes)))
                   + (f' · Root {ar(root.replace(".", " "))}' if root else '') + '</p>')
    senses = [(gloss, rows) for gloss, phrase, rows in definitions if not phrase and gloss.strip()]
    if senses:
        content.append('<h3>Meanings</h3><ol class="senses">' + ''.join(
            f'<li><strong>{meaning(n, gloss)}</strong>{examples(rows)}</li>' for n, (gloss, rows) in enumerate(senses)) + '</ol>')
    if extra:
        content.append('<h3>Examples</h3>' + examples(extra))
    for n, (filename, region, _, _, *form) in enumerate(audio, 1):
        if filename not in sounds:
            raise ValueError(f'Missing audio file: {filename}')
        label = escape(' · '.join(filter(None, [f'Recording {n}', region, *form])))
        content.append(f'<div class="recording"><span>{label}</span> <audio controls preload="none" '
                       f'aria-label="{label}" src="/sounds/{quote(filename)}"></audio></div>')
    if shapes:
        content.append('<details><summary>Word forms</summary><ul class="forms">' + ''.join(
            f'<li>{form_link(a, target)} {escape(roman(t))} <span class="muted">{escape(" · ".join(filter(None, [role, region, "inferred" if derived else "", gloss])))}</span></li>'
            for a, t, role, region, derived, gloss, target in shapes) + '</ul></details>')
    content.append(form_tables(tables, inferred, participle_table, record[17] if len(record)>17 else None))
    phrases = [(gloss, phrase, rows) for gloss, phrase, rows in definitions if phrase and gloss.strip()]
    if phrases:
        items = ''.join(f'<li><strong>{ar(phrase)}</strong> <span class="pron">{escape(readings.get(phrase, ""))}</span>'
                        f'<p>{escape(gloss)}</p>{examples(rows)}</li>' for gloss, phrase, rows in phrases)
        content.append(f'<details><summary>Phrases ({len(phrases)})</summary><ul class="senses">{items}</ul></details>')
    family = [key for key in roots.get(root, ()) if key != slug(word)][:8]
    if family:
        content.append('<h3>Word family</h3><ul class="inline">' + ''.join(
            f'<li>{link(word_url(key), ar(key.replace("-", " ")))}</li>' for key in family) + '</ul>')
    content.append(sources(maknuune, wiki, refs, audio, participle_source, record[15] if len(record)>15 else None))
    content.append(f'<p>{link("/#dictionary?id=" + quote(record_id, safe=""), "Open in interactive dictionary")}</p></section>')
    return '\n'.join(content)


def render_word(title_word, entries, sounds, roots, targets):
    glosses = list(dict.fromkeys(gloss for _, record in entries for gloss, phrase, _ in record[0]
                                 if gloss.strip() and not phrase and gloss != 'see phrases'))
    if not glosses:
        glosses = list(dict.fromkeys(gloss for _, record in entries for gloss, _, _ in record[0] if gloss.strip()))
    first = roman(entries[0][0][1])
    heading = f'{title_word} ({first})' if first else title_word
    summary = ('; '.join(glosses[:4]) or 'Pronunciation')[:145]
    if len(summary) == 145:
        summary = summary.rsplit(' ', 1)[0] + '…'
    content = [f'<h1>{ar(title_word)} <span class="heading-note">in Levantine Arabic</span></h1>']
    if len(entries) > 1:
        content.append('<ul class="jump" aria-label="Entries">' + ''.join(
            f'<li>{link("#" + quote(h[6], safe=""), ar(h[0]) + " " + escape(roman(h[1]) or h[2]) + " · " + escape(h[2]))}</li>'
            for h, _ in entries) + '</ul>')
    content.extend(render_record(h, record, sounds, roots, targets) for h, record in entries)
    return heading + ' – Meaning in Levantine Arabic', f'{heading} in Levantine Arabic. {summary}', '\n'.join(content)


def load_data(site, name):
    text = (site / 'data' / f'{name}.js').read_text(encoding='utf-8')
    return json.loads(text.split('=', 1)[1].rstrip().rstrip(';'))


def groups_from_site(site):
    heads = load_data(site, 'heads')
    details = [record for n in range((len(heads) + 99) // 100) for record in load_data(site, n)]
    if not heads or len(heads) != len(details):
        raise ValueError('Headwords and detail records must align.')
    groups, roots = defaultdict(list), defaultdict(dict)
    skipped = 0
    for head, record in zip(heads, details):
        if not any(gloss.strip() for gloss, _, _ in record[0]):
            skipped += 1
            continue
        key = slug(head[0])
        if not key or Path(key).name != key or key.startswith('.') or key == 'browse':
            raise ValueError(f'Invalid public entry path: {key!r}')
        if groups[key] and plain(groups[key][0][0][0]) != plain(head[0]):
            raise ValueError(f'Colliding headwords: {key!r}')
        groups[key].append((head, record))
        if head[4]:
            roots[head[4]][key] = None
    return groups, roots, skipped


def redirect_merged_words(site, groups):
    targets = defaultdict(set)
    for key, entries in groups.items():
        for head, record in entries:
            aliases = [old.split('#', 1)[0] for old in head[7] if '#' in old]
            if len(head)>9:
                aliases.extend(row[0] for row in head[9])
            if head[7] and len(record) > 13 and record[13]:
                # The former spelling had its own page only for the merged sense.
                aliases.append(record[13])
            if len(head) > 8:
                aliases.extend(row[1] for row in head[8])
            for spelling in aliases:
                old = slug(spelling)
                if old and old not in groups and old != 'browse' and Path(old).name == old and not old.startswith('.'):
                    targets[old].add(word_url(key) + '#' + quote(head[6], safe=''))
    for old, urls in targets.items():
        url = next(iter(urls)) if len(urls) == 1 else '/#dictionary?q=' + quote(old.replace('-', ' '), safe='')
        directory = site / 'dictionary' / old
        directory.mkdir()
        (directory / 'index.html').write_text(
            f'<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0; url={escape(url)}">'
            f'<title>OpenLevantine</title><a href="{escape(url)}">Open dictionary entry</a>', encoding='utf-8')


def index_pages(write, groups):
    buckets = defaultdict(list)
    for key in sorted(groups, key=lambda s: (s.translate(ALIF), s)):
        first = key[0].translate(ALIF)
        letter = INITIALS.get(first, first)
        buckets[letter if letter in ALPHABET else 'other'].append(key)
    headings = [(letter, ar(letter)) for letter in ALPHABET if letter in buckets]
    if 'other' in buckets:
        headings.append(('other', 'Other spellings'))
    links, ranges, navigation = [], [], {}
    page_size = 180
    for letter, label in headings:
        keys = buckets[letter]
        base = '/dictionary/browse/' + quote(letter) + '/'
        letter_title = 'Other spellings' if letter == 'other' else f'Words starting with {letter}'
        count = (len(keys) + page_size - 1) // page_size
        links.append(f'<li>{link(base, label)} <small>{len(keys):,}</small></li>')
        intervals = []
        for n in range(1, count + 1):
            url = base if n == 1 else f'{base}{n}/'
            pages = ' '.join(f'<span aria-current="page">{i}</span>' if i == n
                             else link(base if i == 1 else f'{base}{i}/', str(i)) for i in range(1, count + 1))
            start = (n - 1) * page_size
            batch = keys[start:start + page_size]
            span = ar(batch[0].replace('-', ' '))
            if len(batch) > 1:
                span += ' – ' + ar(batch[-1].replace('-', ' '))
            intervals.append(f'<li>{link(url, span)}</li>')
            items = ''.join(f'<li>{link(word_url(k), ar(plain(groups[k][0][0][0])))}</li>' for k in batch)
            for i, key in enumerate(batch, start):
                parts = [link(url, 'Browse ' + label + (f' · {n}' if count > 1 else ''))]
                for j, direction in ((i-1, 'Previous'), (i+1, 'Next')):
                    if 0 <= j < len(keys):
                        parts.append(link(word_url(keys[j]), direction + ' ' + ar(groups[keys[j]][0][0][0])))
                navigation[key] = ('<div class="wrap wordBrowse" role="navigation" aria-label="Nearby words">'
                                   + ''.join(parts) + '</div>')
            title = letter_title + (f' · Page {n}' if count > 1 else '')
            heading = label if letter == 'other' else f'Words starting with {label}'
            paging = f'<nav class="pages" aria-label="Word-list pages">{pages}</nav>' if count > 1 else ''
            write(url, title, f'{title} in the OpenLevantine dictionary.',
                  '<p class="breadcrumb"><a href="/dictionary/">Browse dictionary</a></p>'
                  f'<h1>{heading}</h1><ul class="word-list">{items}</ul>{paging}')
        if count > 1:
            ranges.append(f'<h3>{label}</h3><ul class="word-list">{"".join(intervals)}</ul>')
    write('/dictionary/', 'Browse the Levantine Arabic Dictionary',
          'Browse Levantine Arabic dictionary headwords and phrases by Arabic letter.',
          '<h1>Browse the Levantine Arabic Dictionary</h1>'
          '<p>Select a letter to find words and phrases. You can also '
          '<a href="/">search by English meaning, Arabic spelling or transliteration</a>.</p>'
          f'<ul class="letters">{"".join(links)}</ul>'
          '<h2>Browse by word range</h2>' + ''.join(ranges))
    return navigation


def blog_article(post):
    def contents_item(section):
        item = link('#blog-' + section['id'], escape(section['label']))
        if resources := section.get('resources'):
            item += '<ul>' + ''.join(contents_item(resource) for resource in resources) + '</ul>'
        return '<li>' + item + '</li>'

    def section_html(section, level):
        body = '\n'.join(section.get('body', []))
        body += '\n'.join(section_html(resource, level + 1) for resource in section.get('resources', []))
        return (f'<section id="blog-{escape(section["id"])}">'
                f'<h{level}>{escape(section["title"])}</h{level}>{body}</section>')

    contents = '<li><a href="#blog-comparison">Quick comparison</a></li>'
    contents += ''.join(contents_item(section) for section in post['sections'])
    body = '\n'.join(section_html(section, 2) for section in post['sections'])
    intro = ''.join(f'<p>{escape(paragraph)}</p>' for paragraph in post['intro'])
    rows = []
    for section in post['sections']:
        for resource in section.get('resources', []):
            name = link('#blog-' + resource['id'], escape(resource['label']))
            rows.append(f'<tr><th scope="row">{name}</th><td>{escape(resource["bestFor"])}</td>'
                        f'<td>{escape(resource["stage"])}</td></tr>')
    comparison = ('<section id="blog-comparison"><h2>Which resource should you choose?</h2>'
                  '<div class="blogPricing" role="region" aria-label="Resource comparison" tabindex="0">'
                  '<table aria-label="Levantine Arabic resource comparison"><thead><tr>'
                  '<th scope="col">Resource</th><th scope="col">Best for</th>'
                  '<th scope="col">When to use it</th></tr></thead>'
                  f'<tbody>{"".join(rows)}</tbody></table></div></section>')
    return ('<div class="blogPage"><div class="blogColumns"><aside class="blogContents" aria-label="On this page">'
            f'<p>On this page</p><ul>{contents}</ul></aside>'
            f'<article class="blogArticle"><h1>{escape(post["title"])}</h1>'
            f'{intro}{comparison}{body}</article></div></div>')


def study_nav(blog=False):
    prefix = '/' if blog else ''
    tabs = ''.join(f'<a href="{prefix}#{route}">{title}</a>'
                   for route, title in [('dictionary', 'Dictionary'), ('watch', 'Watch'), ('read', 'Read')])
    active = ' aria-current="page"' if blog else ''
    return (f'<nav aria-label="Study tools">{tabs}'
            f'<a href="/Lesson-01-Course.html">Lessons</a>'
            f'<a href="/blog/"{active}>Blog</a></nav>')


def write_blog(site, origin, post):
    directory = site / 'blog'
    directory.mkdir()
    article_path = '/blog/' + quote(post['slug'], safe='') + '/'
    article_link = link(article_path, escape(post['title']))
    listing = (f'<h1>OpenLevantine Blog</h1><article class="blog-listing"><h2>{article_link}</h2>'
               f'<p>{escape(post["summary"])}</p></article>')
    index = page(origin, '/blog/', 'Blog', 'Reviews and articles about learning spoken Levantine Arabic.', listing)
    (directory / 'index.html').write_text(with_web_analytics(index), encoding='utf-8')

    # Reuse the app shell, including its logo, navigation, and settings dialogs.
    html = (site / 'index.html').read_text(encoding='utf-8')
    title = escape(post['title'] + ' | OpenLevantine')
    summary = escape(post['summary'])
    canonical = origin + article_path
    url = escape(canonical)
    image_url = origin + '/blog/media/' + post['image']
    image = escape(image_url)
    image_alt = 'OpenLevantine’s beginner resource review with a Palestinian embroidery motif'
    structured = {
        '@context': 'https://schema.org',
        '@type': 'BlogPosting',
        'headline': post['title'],
        'description': post['summary'],
        'mainEntityOfPage': canonical,
        'image': image_url,
        'inLanguage': 'en',
    }
    json_ld = json.dumps(structured, ensure_ascii=False).replace('<', '\\u003c')
    html = html.replace(f'<title>{escape(SITE_TITLE)}</title>', f'<title>{title}</title>', 1)
    html = html.replace(f'content="{escape(SITE_TITLE)}"', f'content="{title}"', 1)
    html = html.replace(f'content="{escape(SITE_DESC)}"', f'content="{summary}"', 2)
    html = html.replace(f'content="{escape(origin)}/"', f'content="{url}"', 1)
    html = html.replace(f'rel="canonical" href="{escape(origin)}/"', f'rel="canonical" href="{url}"', 1)
    html = html.replace('<meta property="og:type" content="website">', '<meta property="og:type" content="article">', 1)
    html = re.sub(r'^<link rel="preload"[^>]*>\n', '', html, flags=re.M)
    html = html.replace('</head>',
                        '<link rel="stylesheet" href="/blog/style.css">\n'
                        f'<meta property="og:image" content="{image}">\n'
                        '<meta property="og:image:width" content="1200">\n'
                        '<meta property="og:image:height" content="630">\n'
                        f'<meta property="og:image:alt" content="{escape(image_alt)}">\n'
                        '<meta name="twitter:card" content="summary_large_image">\n'
                        f'<script type="application/ld+json">{json_ld}</script>\n</head>', 1)
    html = html.replace('href="#dictionary" class="logo"', 'href="/#dictionary" class="logo"', 1)
    html = html.replace('href="assets/watch-', 'href="/assets/watch-')
    html = html.replace(study_nav(), study_nav(blog=True), 1)
    html = re.sub(r'<main id="main">.*?</main>', lambda _: '<main id="main">' + blog_article(post) + '</main>', html, count=1, flags=re.S)
    # The article is static. Its anchor links should not start the dictionary router.
    html = html.replace("window.addEventListener('hashchange',renderPage);", '', 1)
    html = html.replace('if(hash===location.hash){e.preventDefault();renderPage()}', '', 1)
    html = html.replace('renderPage();\nloadLexicon();', '', 1)
    article_dir = site / article_path.strip('/')
    article_dir.mkdir()
    (article_dir / 'index.html').write_text(with_web_analytics(html), encoding='utf-8')
    (directory / 'style.css').write_bytes((HERE / 'blog.css').read_bytes())
    media = directory / 'media'
    media.mkdir()
    for name in ('hob_image.webp', 'playaling_image.webp', 'speaking_image.webp', 'speaking_image2.webp', post['image']):
        copyfile(HERE / name, media / name)
    return article_path


def update_home(site, origin):
    path = site / 'index.html'
    html = path.read_text(encoding='utf-8')

    def replace(pattern, replacement):
        nonlocal html
        html, count = re.subn(pattern, lambda _: replacement, html, count=1)
        if count != 1:
            raise ValueError(f'Cannot update homepage: {pattern}')

    replace(r'<title>[^<]*</title>', f'<title>{escape(SITE_TITLE)}</title>')
    replace(r'<meta name="description" content="[^"]*">', f'<meta name="description" content="{escape(SITE_DESC)}">')
    replace(r'<link rel="icon" href="[^"]+">', FAVICON_LINK)
    replace(r"if\(a==='replay'\)return jumpWatch\(displayed\);",
            "if(a==='replay'){window.olReplay?.();return jumpWatch(displayed);}")
    # Keep the same title once the interactive router renders the landing page.
    title = json.dumps(SITE_TITLE, ensure_ascii=False)
    replace(r"document\.title='OpenLevantine · '\+\(route==='dictionary'\?'Levantine Arabic Dictionary':route==='watch'\?'Watch':'Read'\);",
            "$('nav').innerHTML+='<a href=\"/blog/\">Blog</a>';\n "
            f"document.title=route==='dictionary'?{title}:'OpenLevantine · '+(route==='watch'?'Watch':'Read');")
    replace(r"document\.title='OpenLevantine · Levantine Arabic Dictionary';", f'document.title={title};')
    replace('<nav aria-label="Study tools"></nav>', study_nav())
    # Outside the router's main element so it survives client-side navigation.
    replace('<span>OpenLevantine</span><button data-act="credits">',
            '<span>OpenLevantine</span><a href="/dictionary/">Browse dictionary</a><button data-act="credits">')
    # Watch CSS may have been extracted into a versioned stylesheet.
    replace(r'</style>', '@media(max-width:420px){nav,header:has(#quick:not(:empty)) nav{gap:clamp(12px, 5vw, 24px)}}\n</style>')
    html = html.replace('<link rel="canonical"', '<meta property="og:type" content="website">\n'
                        f'<meta property="og:title" content="{escape(SITE_TITLE)}">\n'
                        f'<meta property="og:description" content="{escape(SITE_DESC)}">\n'
                        f'<meta property="og:url" content="{escape(origin)}/">\n<link rel="canonical"', 1)
    replace('<main id="main"></main>', '<main id="main"><section class="wrap"><h1>Levantine Arabic Dictionary</h1>'
            f'<p>{escape(SITE_DESC)}</p></section></main>')
    replace(r'(?:^|\n)  el\.innerHTML=full\?crumbs', '''
  if(full&&defs.some(s=>s[0].trim())){
   const url='/dictionary/'+encodeURIComponent(plain(head).replaceAll(' ','-'))+'/#'+encodeURIComponent(heads[i][6]);
   add('permalink','Share this entry','<p><a href="'+esc(url)+'">Permanent link to this entry</a></p>');
  }
  el.innerHTML=full?crumbs''')
    path.write_text(html, encoding='utf-8')


def build(site):
    domain = (site / 'CNAME').read_text(encoding='utf-8').strip()
    if domain != 'openlevantine.org':
        raise ValueError('Unexpected canonical domain.')
    origin = f'https://{domain}'
    copyfile(HERE / 'usage.js', site / 'assets/usage.js')
    copyfile(HERE / 'privacy.html', site / 'privacy.html')
    for course in site.glob('Lesson-??-Course.html'):
        raw = course.read_text(encoding='utf-8')
        if 'id="audio"' not in raw or '</body>' not in raw:
            raise ValueError(f'Review lesson counter integration for {course.name}')
        raw = raw.replace('</body>', '<p style="text-align:center"><a href="/privacy.html">Privacy</a></p></body>')
        course.write_text(with_web_analytics(raw), encoding='utf-8')
    groups, roots, skipped = groups_from_site(site)
    post, = json.loads((HERE / 'blog.json').read_text(encoding='utf-8'))
    sounds = {path.name for path in (site / 'sounds').glob('*.mp3')}
    urls = ['/']
    def write(url, title, summary, content, *, entries=None, browse=''):
        out = site / unquote(url).strip('/') / 'index.html'
        out.parent.mkdir(parents=True, exist_ok=True)
        html = page(origin, url, title, summary, content)
        if entries is not None:
            html = interactive_word_page(html, url, entries, app, browse)
        with out.open('x', encoding='utf-8') as handle:
            handle.write(with_web_analytics(html))
        urls.append(url)
    navigation = index_pages(write, groups)
    (site / 'dictionary/browse/index.html').write_text(
        '<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0; url=/dictionary/">'
        '<title>Browse dictionary</title><a href="/dictionary/">Browse dictionary</a>', encoding='utf-8')
    redirect_merged_words(site, groups)
    copyfile(HERE / FAVICON_FILENAME, site / FAVICON_FILENAME)
    update_home(site, origin)
    app = word_app(site, groups)
    urls.extend(('/blog/', write_blog(site, origin, post)))
    home = site / 'index.html'
    home.write_text(with_web_analytics(home.read_text(encoding='utf-8')), encoding='utf-8')
    targets={ident:key for key, entries in groups.items() for h,_ in entries for ident in [h[6], *h[7]]}
    for key, entries in sorted(groups.items()):
        write(word_url(key), *render_word(plain(entries[0][0][0]), entries, sounds, roots, targets),
              entries=entries, browse=navigation[key])
    if len(urls) > 50_000:
        raise ValueError('Split the sitemap before exceeding 50,000 URLs.')
    entries = ET.Element('urlset', xmlns='http://www.sitemaps.org/schemas/sitemap/0.9')
    for url in urls:
        ET.SubElement(ET.SubElement(entries, 'url'), 'loc').text = origin + url
    ET.indent(entries)
    ET.ElementTree(entries).write(site / 'sitemap.xml', encoding='utf-8', xml_declaration=True)
    (site / 'robots.txt').write_text(f'User-agent: *\nDisallow:\n\nSitemap: {origin}/sitemap.xml\n', encoding='utf-8')
    (site / 'assets' / 'dictionary-pages.css').write_bytes((HERE / 'style.css').read_bytes())
    print(f'{len(groups):,} word pages, one blog article, {len(urls):,} sitemap URLs. '
          f'{skipped} records without a published definition omitted.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('site', type=Path, help='Freshly assembled public site directory')
    build(parser.parse_args().site)
