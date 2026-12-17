"""Read a CICPA output-format XSD: for each entity (a top-level element other than the root), its child elements in
order, with type, length/digits, minOccurs and nillable. Prints JSON."""
import json, sys
from lxml import etree

XS = '{http://www.w3.org/2001/XMLSchema}'


def facets(el):
    r = el.find(f'{XS}simpleType/{XS}restriction')
    if r is None:
        return el.get('type'), {}
    f = {c.tag.replace(XS, ''): c.get('value') for c in r}
    return r.get('base'), f


def parse(path):
    t = etree.parse(path, etree.XMLParser(resolve_entities=False, no_network=True))
    s = t.getroot()
    tops = s.findall(f'{XS}element')
    root = tops[0]
    order = [r.get('ref').split(':')[-1] for r in root.iter(f'{XS}element') if r.get('ref')]
    ents = {}
    for e in tops[1:]:
        kids = []
        seq = e.find(f'{XS}complexType/{XS}sequence')
        for c in (seq if seq is not None else []):
            if c.tag != f'{XS}element':
                kids.append({'other': c.tag.replace(XS, '')}); continue
            base, f = facets(c)
            kids.append({'name': c.get('name'), 'base': base, 'facets': f, 'minOccurs': c.get('minOccurs', '1'),
                         'nillable': c.get('nillable'), 'doc': bool(c.findtext(f'{XS}annotation/{XS}documentation'))})
        ents[e.get('name')] = kids
    return {'root': root.get('name'), 'ns': s.get('targetNamespace'), 'order': order, 'entities': ents}


if __name__ == '__main__':
    json.dump(parse(sys.argv[1]), sys.stdout, ensure_ascii=False, indent=1)
