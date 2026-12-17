import sys, glob, os
from lxml import etree
P = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
for y in ('2023', '2024', '2026'):
    for x in sorted(glob.glob(f'x/{y}/examples/*')):
        b = os.path.splitext(os.path.basename(x))[0]
        if b == '说明':
            continue
        xs = [f for f in glob.glob(f'x/{y}/format/*') if os.path.splitext(os.path.basename(f))[0].upper() == b.upper()]
        try:
            schema = etree.XMLSchema(etree.parse(xs[0], P))
        except etree.XMLSchemaParseError as e:
            print(b, 'SCHEMA ERROR', e); continue
        doc = etree.parse(x, P)
        ok = schema.validate(doc)
        errs = list(schema.error_log)
        print(f'{y} {b}: {"valid" if ok else "INVALID"} {len(errs)} errors')
        for e in errs[:4]:
            print('   ', e.line, e.message[:200])
