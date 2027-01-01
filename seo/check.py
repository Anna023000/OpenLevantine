"""Verify that every sitemap URL and its static links are deployable."""
from collections import deque
from html.parser import HTMLParser
import json
import hashlib
import re
from pathlib import Path
import struct
import sys
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree import ElementTree as ET


class Document(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.links = []
        self.anchors = set()
        self.canonicals = []
        self.icons = []
        self.descriptions = []
        self.refresh = []
        self.word_entry = False
        self.headings = 0
        self.titles = 0
        self.feed(path.read_text(encoding='utf-8'))

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if 'id' in attr:
            assert attr['id'] not in self.anchors, attr['id']
            self.anchors.add(attr['id'])
        if tag == 'h1':
            self.headings += 1
        if tag == 'title':
            self.titles += 1
        if tag == 'link' and attr.get('rel') == 'canonical':
            self.canonicals.append(attr['href'])
        if tag == 'link' and attr.get('rel') == 'icon':
            self.icons.append((attr.get('href'), attr.get('type'), attr.get('sizes')))
        if tag == 'meta' and attr.get('name') == 'description':
            self.descriptions.append(attr.get('content'))
        if tag == 'meta' and attr.get('http-equiv') == 'refresh':
            self.refresh.append(attr.get('content'))
        if tag == 'main' and 'data-word-entries' in attr:
            self.word_entry = True
        if tag in {'a', 'link', 'audio', 'script', 'img'}:
            target = attr.get('href') or attr.get('src')
            if target:
                self.links.append(target)


def check_mobile(site):
    folder=site/'mobile/v1'
    manifest=json.loads((folder/'manifest.json').read_bytes())
    assert manifest['schema']==1 and 0<len(manifest['blocks'])<=512
    payload=hashlib.sha256()
    for i,key in enumerate(manifest['blocks']):
        assert re.fullmatch('[0-9a-f]{64}',key)
        block=(folder/(key+'.txt')).read_bytes()
        assert 0<len(block)<=8388608 and hashlib.sha256(block).hexdigest()==key
        if i:payload.update(b'\n')
        payload.update(block)
    assert payload.hexdigest()==manifest['revision']
    # Exclude SEO assets added after the public web and app packages were built.
    assets=[p for p in (site/'assets').iterdir()
            if re.fullmatch(r'(coffee|embroidery|forms|heads|season|watch)-[0-9a-f]{12}\.\w+',p.name)]
    h=hashlib.sha256()
    for p in sorted(assets+list((site/'data').glob('*.js'))):
        h.update(p.relative_to(site).as_posix().encode()+b'\0'+hashlib.sha256(p.read_bytes()).digest())
    assert h.hexdigest()==manifest['web'], 'Regenerate the mobile feed for these web assets'
    home=(site/'index.html').read_text()
    assert all(p.name in home for p in assets if p.name.startswith(('heads-','forms-','season-','watch-')))
    print('Verified mobile dictionary and Watch revision',manifest['revision'])

def check(site):
    check_mobile(site)
    domain = (site / 'CNAME').read_text().strip()
    origin = f'https://{domain}'
    sitemap = site / 'sitemap.xml'
    root = ET.parse(sitemap).getroot()
    namespace = '{http://www.sitemaps.org/schemas/sitemap/0.9}'
    entries = [tag.text for tag in root.iter(f'{namespace}loc')]
    assert entries and len(entries) == len(set(entries)) <= 50_000
    assert sitemap.stat().st_size < 50_000_000
    assert f'Sitemap: {origin}/sitemap.xml' in (site / 'robots.txt').read_text()
    favicon = (site / 'favicon.png').read_bytes()
    assert favicon.startswith(b'\x89PNG\r\n\x1a\n') and favicon[12:16] == b'IHDR'
    assert struct.unpack('>II', favicon[16:24]) == (96, 96)
    docs = {}
    paths = set()
    for url in entries:
        parsed = urlsplit(url)
        assert parsed.scheme == 'https' and parsed.netloc == domain and not parsed.fragment and not parsed.query, url
        path = unquote(parsed.path)
        assert path.endswith('/') and path not in docs, url
        page = site / path.strip('/') / 'index.html'
        doc = Document(page)
        assert doc.canonicals == [url], url
        assert doc.icons == [('/favicon.png', 'image/png', '96x96')], url
        assert doc.headings == doc.titles == len(doc.descriptions) == 1 and doc.descriptions[0], url
        assert not doc.refresh, url
        if path.startswith('/dictionary/') and path != '/dictionary/' and not path.startswith('/dictionary/browse/'):
            assert doc.word_entry and 'entry' in doc.anchors, url
            html = page.read_text(encoding='utf-8')
            assert 'entryAppStarting' not in html and 'wordFallback' in html, url
            assert 'aria-label="Nearby words"' in html.partition('</main>')[2], url
        docs[path] = doc
        paths.add(page.resolve())
    expected = {p.resolve() for p in site.rglob('index.html')}
    retired = expected - paths
    assert '/dictionary/' in docs and any(path.startswith('/dictionary/browse/') for path in docs)
    for page in retired:
        name = page.relative_to(site.resolve()).as_posix()
        redirect = Document(page)
        assert len(redirect.links) == 1 and not redirect.headings, name
        target, = redirect.links
        assert redirect.refresh == ['0; url=' + target], name
        if name == 'dictionary/browse/index.html':
            assert target == '/dictionary/', name
        else:
            dest = urlsplit(target)
            assert name.startswith('dictionary/') and not dest.netloc and not dest.scheme, name
            path = unquote(dest.path)
            if path == '/':
                assert dest.fragment.startswith('dictionary?q='), name
            else:
                assert path in docs and unquote(dest.fragment) in docs[path].anchors, name

    edges = {}
    for path, doc in docs.items():
        outgoing = set()
        for href in doc.links:
            parsed = urlsplit(urljoin(origin + path, href))
            if parsed.netloc != domain or parsed.scheme != 'https':
                continue
            target = unquote(parsed.path)
            if target in docs:
                fragment = unquote(parsed.fragment)
                # The home app uses hash routing for its interactive views.
                if fragment and target != '/':
                    assert fragment in docs[target].anchors, (path, href)
                outgoing.add(target)
            else:
                assert (site / target.lstrip('/')).is_file(), (path, href)
        edges[path] = outgoing
    visited, pending = {'/'}, deque(['/'])
    while pending:
        for target in edges[pending.popleft()] - visited:
            visited.add(target)
            pending.append(target)
    missing = set(docs) - visited
    assert not missing, (len(missing), 'unreachable from homepage', sorted(missing)[:5])
    listed = {target for path in edges if path.startswith('/dictionary/browse/') for target in edges[path]}
    unlisted = {path for path, doc in docs.items() if doc.word_entry} - listed
    assert not unlisted, ('missing from letter directory', sorted(unlisted)[:5])
    assert '/dictionary/' in edges['/']
    directories = {path for path in docs if path.startswith('/dictionary/browse/')}
    assert directories <= edges['/dictionary/'], 'Directory pagination requires extra clicks'
    for path, doc in docs.items():
        if doc.word_entry:
            parents = edges[path] & directories
            assert len(parents) == 1 and path in edges[next(iter(parents))], path

    def body(path):
        return (site / path.strip('/') / 'index.html').read_text(encoding='utf-8')

    biddi = body('/dictionary/بد/')
    assert 'بد#Preposition_2' in unquote(body('/dictionary/بدي/'))
    coffee = body('/dictionary/قهوة/')
    assert 'want; need; require' in biddi and '<audio' in biddi and 'Wiktionary' in biddi
    assert 'mk-26910' in coffee and 'mk-26911' in coffee and 'coffeehouse' in coffee
    assert 'Sources &amp; credits' in coffee and 'CC BY-SA 4.0' in coffee
    for word in (biddi, coffee, body('/dictionary/إفتاء/')):
        assert 'data-word-entries=' in word and 'class="wrap container wordFallback"' in word
        assert '<script defer src="/assets/entry-app-' in word and '<base href="/">' in word
    post, = json.loads(Path(__file__).with_name('blog.json').read_text(encoding='utf-8'))
    blog_path = '/blog/' + post['slug'] + '/'
    assert blog_path in edges['/blog/']
    assert 'BlogPosting' in body(blog_path)
    assert not (site / 'guides').exists()
    assert 'Permanent link to this entry' in body('/')
    print(f'Checked {len(docs):,} canonical pages, {len(retired)} redirects, static assets, and internal links.')


if __name__ == '__main__':
    check(Path(sys.argv[1]))
