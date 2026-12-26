"""Build small, immutable groups of unmodified WebM clips for fast mobile playback."""
import base64
import hashlib
import json
from pathlib import Path
import re
import sys

PLAYER = """
  const audioOrigin = 'https://audio.openlevantine.org/';
  const packs = __PACKS__;
  const ready = new Map(), groups = new Map(), fetching = new Set();
  let r2Available = false;
  function unpack(pack, bytes) {
    if (bytes.size !== pack.size) throw Error('Incomplete audio group');
    for (const [key, start, end] of pack.items) {
      ready.set(key, URL.createObjectURL(bytes.slice(start, end, 'audio/webm')));
    }
  }
  const initial = packs.shift();
  const initialBytes = Uint8Array.from(atob(initial.data), c => c.charCodeAt(0));
  unpack(initial, new Blob([initialBytes]));
  for (const pack of packs) {
    for (const [key] of pack.items) groups.set(key, pack);
  }

  // Establish reachability once, outside the tap handler. Some resolvers may
  // still route the new hostname to the previous DNS provider.
  if (/^Lesson-0[1-4]-Audio/.test(AUDIO[initial.items[0][0]].src) && typeof fetch === 'function') {
    fetch(audioOrigin + AUDIO[initial.items[0][0]].src, {
      mode: 'no-cors', credentials: 'omit', referrerPolicy: 'no-referrer'
    }).then(() => { r2Available = true; }).catch(() => {});
  }

  const nearby = new Set();
  let debounce;
  function warm() {
    if (document.hidden || navigator.connection?.saveData) return;
    for (const button of nearby) {
      if (fetching.size >= 2) return;
      const key = button.dataset.clip;
      const pack = groups.get(key);
      if (!pack || ready.has(key) || fetching.has(pack) || pack.failed) continue;
      fetching.add(pack);
      fetch(pack.url).then(response => {
        if (!response.ok) throw Error('Audio group unavailable');
        return response.blob();
      }).then(bytes => unpack(pack, bytes)).catch(() => {
        pack.failed = true;
      }).finally(() => { fetching.delete(pack); warm(); });
    }
  }
  if ('IntersectionObserver' in window && typeof fetch === 'function') {
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        if (entry.isIntersecting) nearby.add(entry.target);
        else nearby.delete(entry.target);
      }
      clearTimeout(debounce);
      debounce = setTimeout(warm, 90);
    }, {rootMargin: '420px 0px'});
    for (const button of allButtons) {
      if (groups.has(button.dataset.clip)) observer.observe(button);
    }
    document.addEventListener('visibilitychange', warm);
  }

  function selectRecording(key, path) {
    const sources = [];
    function add(url, failed) {
      const source = document.createElement('source');
      source.src = url;
      if (failed) source.addEventListener('error', failed, {once:true});
      sources.push(source);
    }
    if (ready.has(key)) add(ready.get(key), () => ready.delete(key));
    if (r2Available) add(audioOrigin + path, () => { r2Available = false; });
    add(path);
    audio.replaceChildren(...sources);
    audio.load();
  }
"""


def prepare(page):
    html = page.read_text(encoding='utf-8')
    audio = json.loads(re.search(r'const AUDIO = (.*);', html)[1])
    keys = list(dict.fromkeys(re.findall(r'data-clip="([^"]+)"', html)))
    assert set(keys) == audio.keys()
    packs, items, data = [], [], bytearray()

    def flush():
        if not items:
            return
        pack = {'size': len(data), 'items': list(items)}
        if not packs:
            pack['data'] = base64.b64encode(data).decode('ascii')
        else:
            name = 'lesson-clips/' + hashlib.sha256(data).hexdigest()[:24] + '.bin'
            pack['url'] = name
            dest = page.parent / name
            dest.parent.mkdir(exist_ok=True)
            dest.write_bytes(data)
        packs.append(pack)
        items.clear()
        data.clear()

    for key in keys:
        rel = audio[key]['src']
        assert re.fullmatch(r'Lesson-(?:0[1-9]|[1-3][0-9]|4[0-8])-Audio/[\w-]+\.webm', rel)
        f = page.parent / rel
        if f.stat().st_size > 65536:
            continue
        raw = f.read_bytes()
        limit = 64 * 1024 if not packs else 112 * 1024
        if len(data) + len(raw) > limit or len(items) >= 14:
            flush()
        start = len(data)
        data.extend(raw)
        items.append([key, start, len(data)])
    flush()
    assert packs
    marker = '  let current = null;'
    script = PLAYER.replace('__PACKS__', json.dumps(packs, separators=(',', ':')))
    for old, new in [(marker, marker + '\n' + script),
                     ('audio.src = info.src;', 'selectRecording(key, info.src);'),
                     ("audio.removeAttribute('src');", 'audio.replaceChildren();'),
                     ('audio.play().catch(() => {\n      playerTitle.textContent',
                      'audio.play().catch(err => {\n      if (current !== key || err.name === "AbortError") return;\n      playerTitle.textContent')]:
        assert html.count(old) == 1, (page, old)
        html = html.replace(old, new)
    page.write_text(html, encoding='utf-8')
    print(page.name, 'short clips', sum(len(p['items']) for p in packs),
          'inline', len(packs[0]['items']), 'groups', len(packs)-1)
    return packs


if __name__ == '__main__':
    for n in range(1, 49):
        prepare(Path(sys.argv[1]) / f'Lesson-{n:02}-Course.html')
