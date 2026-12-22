"""EPUB -> plain UTF-8 text for the reader.

Follows the spine order in content.opf, keeps <h2> chapter headings on their own
line and one paragraph per line, drops every other tag. No external deps."""
import html
import io
import os
import re
import sys
import zipfile


def opf_spine(z):
    opf = [n for n in z.namelist() if n.endswith('.opf')][0]
    o = z.read(opf).decode('utf-8', errors='replace')
    base = os.path.dirname(opf)

    manifest = {}
    tag = r'<(?:[A-Za-z]+:)?'          # the package may use an opf: prefix
    for m in re.finditer(tag + r'item\s[^>]*id="([^"]+)"[^>]*href="([^"]+)"', o):
        manifest[m.group(1)] = m.group(2)
    for m in re.finditer(tag + r'item\s[^>]*href="([^"]+)"[^>]*id="([^"]+)"', o):
        manifest.setdefault(m.group(2), m.group(1))

    order = []
    for m in re.finditer(tag + r'itemref\s[^>]*idref="([^"]+)"', o):
        href = manifest.get(m.group(1))
        if href:
            order.append(os.path.normpath(os.path.join(base, href)).replace('\\', '/'))
    return order


def html_to_text(raw):
    # drop head/style/script
    raw = re.sub(r'(?is)<head.*?</head>', '', raw)
    raw = re.sub(r'(?is)<style.*?</style>', '', raw)
    raw = re.sub(r'(?is)<script.*?</script>', '', raw)

    # headings and paragraphs become their own lines
    raw = re.sub(r'(?is)<h[1-6][^>]*>', '\n', raw)
    raw = re.sub(r'(?is)</h[1-6]>', '\n', raw)
    raw = re.sub(r'(?is)<p[^>]*>', '\n', raw)
    raw = re.sub(r'(?is)<br\s*/?>', '\n', raw)
    raw = re.sub(r'(?s)<[^>]+>', '', raw)

    raw = html.unescape(raw)
    raw = raw.replace('\u00a0', ' ').replace('\u3000', ' ')

    out = []
    for line in raw.split('\n'):
        line = line.strip()
        if line:
            out.append(line)
    return out


def main(src, dst):
    z = zipfile.ZipFile(src)
    order = opf_spine(z)
    if not order:
        print('no spine found')
        return 1

    lines = []
    for i, href in enumerate(order):
        try:
            raw = z.read(href).decode('utf-8', errors='replace')
        except KeyError:
            continue
        got = html_to_text(raw)
        if not got:
            continue
        lines.extend(got)
        lines.append('')

    text = '\n'.join(lines).strip() + '\n'
    io.open(dst, 'w', encoding='utf-8', newline='\n').write(text)

    ch = len(re.findall(r'(?m)^第[0-9一二三四五六七八九十百千零两]+章', text))
    print('%s -> %s' % (src, dst))
    print('  documents: %d' % len(order))
    print('  chars: %d  bytes(utf-8): %d (%.2f MB)'
          % (len(text), len(text.encode('utf-8')), len(text.encode('utf-8')) / 1048576))
    print('  chapters: %d' % ch)
    print('  head: %r' % text[:80])
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1], sys.argv[2]))