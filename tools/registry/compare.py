"""Build the element list from the parsed PDFs and compare it with the official XSDs."""
import json, re, collections, sys

D = '/tmp/cicpa/std'
XSDS = {'0101': ['BAS'], '0102': ['GL'], '0103': ['SALE'], '0104': ['BANK'], '0105': ['PURCHASE'],
        '0106': ['RECEIVABLE'], '0107': ['PAYABLE'], '0108': ['ECBAS', 'ECSALE', 'ECBANK', 'ECRC'],
        '0109': ['INVENTORY'], '0110': ['PPE'], '0111': ['PAYROLL'], '0112': ['FUNDSBORROWINGS'], '0113': ['TAX'],
        '0114': ['LEASE']}
pdf = {s: json.load(open(f'{D}/j/{s}.json')) for s in XSDS}
xsd = {x: json.load(open(f'{D}/jx/{x}.json')) for v in XSDS.values() for x in v}

# definitions: id -> element, from the standard whose number the id carries; others' copies kept to compare
defs, copies = {}, collections.defaultdict(list)
for s, d in pdf.items():
    for e in d['elements']:
        e = dict(e, std=s)
        if e['id'][:4] == s:
            defs[e['id']] = e
        else:
            copies[e['id']].append(e)
issues = collections.defaultdict(list)
F = ('zh', 'en', 'type', 'repr', 'constraint', 'source', 'desc')
for i, cs in copies.items():
    for c in cs:
        o = defs.get(i)
        if o is None:
            issues['copy-without-definition'].append((c['std'], i, c['en'])); continue
        diff = [f for f in F if re.sub(r'\s', '', o[f]) != re.sub(r'\s', '', c[f])]
        if diff:
            issues['copy-differs'].append((c['std'], i, o['en'], diff))

# en name uniqueness
by_en = collections.defaultdict(set)
for e in defs.values():
    by_en[e['en']].add(e['id'])
for en, ids in by_en.items():
    if len(ids) > 1:
        issues['same-en-name-two-ids'].append((en, sorted(ids)))


def expect(e):
    r, t = e['repr'], e['type']
    if t == '布尔型' or r == 'C1' and t == '布尔型':
        return ('xs:boolean', {})
    if m := re.fullmatch(r'C(\d+)', r):
        return ('xs:string', {'length': m[1]})
    if m := re.fullmatch(r'C\.\.(\d+)', r):
        return ('xs:string', {'maxLength': m[1]})
    if r == 'C..ul':
        return ('xs:string', {})
    if m := re.fullmatch(r'N\.\.(\d+),(\d+)', r):
        return ('xs:decimal', {'totalDigits': m[1], 'fractionDigits': m[2]})
    if m := re.fullmatch(r'N\.\.(\d+)', r):
        return ('xs:integer', {'totalDigits': m[1]})
    if r == 'YYYY-MM-DD':
        return ('xs:date', {})
    if r == 'hh:mm:ss':
        return ('xs:time', {})
    if r == 'YYYY-MM-DDThh:mm:ss':
        return ('xs:dateTime', {})
    return (None, {'repr': r})


tables = []
for s, d in pdf.items():
    ents = [(x, n, kids) for x in XSDS[s] for n in xsd[x]['order'] for kids in [xsd[x]['entities'][n]]]
    if len(ents) != len(d['tables']):
        issues['table-count'].append((s, len(d['tables']), len(ents)))
    for t, (x, n, kids) in zip(d['tables'], ents):
        names = [k.get('name') for k in kids]
        want = []
        for i in t['ids']:
            e = defs.get(i)
            if e is None:
                issues['table-cites-undefined-id'].append((s, n, i)); want.append(None); continue
            want.append(e['en'])
        tables.append({'std': s, 'xsd': x, 'entity': n, 'caption': t['caption'], 'no': t.get('no'), 'ids': t['ids'],
                       'keys': t['keys']})
        # names as the XSD spells them may add a suffix for Business_Segment_X groups
        xs = [nm for nm in names if not re.match(r'(Segment_Reference_Level|Business_Segment_Code)_\d+$', nm or '')]
        ws = [w for w in want if w != 'Business_Segment_X']
        xs = [v for v in xs if v != 'Business_Segment_X']
        if [w.lower() if w else w for w in ws] != [v.lower() for v in xs]:
            sw, sx = set(ws), set(xs)
            issues['table-vs-xsd-names'].append((s, n, sorted(sw - sx)[:8], sorted(sx - sw)[:8],
                                                 'order' if sw == sx else 'set'))
        elif ws != xs:
            issues['table-vs-xsd-case'].append((s, n, [(a, b) for a, b in zip(ws, xs) if a != b][:5]))
        # types and constraints, matched by name
        kd = {k['name']: k for k in kids if k.get('name')}
        for i in t['ids']:
            e = defs.get(i)
            if not e or e['en'] not in kd:
                continue
            k = kd[e['en']]
            base, fac = expect(e)
            got = {a: b for a, b in k['facets'].items() if a in ('length', 'maxLength', 'totalDigits', 'fractionDigits')}
            if base == 'xs:integer' and k['base'] == 'xs:decimal' and got.get('fractionDigits') == '0':
                base, got = 'xs:decimal', {'totalDigits': got.get('totalDigits')}
            if base != k['base'] or (fac and fac != got and 'repr' not in fac):
                issues['type-mismatch'].append((s, n, i, e['en'], e['type'], e['repr'], k['base'], got))
            req = e['constraint'] == '必选'
            if req != (k['nillable'] == 'false'):
                issues['constraint-vs-nillable'].append((s, n, i, e['en'], e['constraint'], k['nillable']))

json.dump({'defs': defs, 'tables': tables}, open(f'{D}/elements.json', 'w'), ensure_ascii=False, indent=1)
print('definitions', len(defs), 'copies', sum(map(len, copies.values())), 'tables', len(tables))
for k, v in issues.items():
    print(f'\n## {k}: {len(v)}')
    for x in v[:int(sys.argv[1]) if len(sys.argv) > 1 else 6]:
        print('  ', x)
