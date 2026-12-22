"""Extract every member of an ar archive by index, so duplicate names (the SDK
ships two different fat_compact objects) do not overwrite each other."""
import os
import sys


def extract(arc, outdir):
    data = open(arc, 'rb').read()
    if not data.startswith(b'!<arch>\n'):
        raise SystemExit('not an ar archive: %s' % arc)
    os.makedirs(outdir, exist_ok=True)
    pos = 8
    longnames = b''
    idx = 0
    made = []
    while pos + 60 <= len(data):
        hdr = data[pos:pos + 60]
        name = hdr[0:16].decode('latin1').rstrip()
        size = int(hdr[48:58].decode('latin1').strip() or '0')
        body = data[pos + 60:pos + 60 + size]
        pos += 60 + size + (size & 1)

        if name.startswith('//'):
            longnames = body
            continue
        if name.startswith('/') and name[1:].isdigit():
            off = int(name[1:])
            end = longnames.find(b'/\n', off)
            name = longnames[off:end].decode('latin1')
        elif name.endswith('/'):
            name = name[:-1]
        if not name or name in ('/', '__.SYMDEF', '__.SYMDEF SORTED'):
            continue

        fn = '%03d_%s' % (idx, os.path.basename(name))
        open(os.path.join(outdir, fn), 'wb').write(body)
        made.append(fn)
        idx += 1
    return made


if __name__ == '__main__':
    files = extract(sys.argv[1], sys.argv[2])
    print('%d members -> %s' % (len(files), sys.argv[2]))