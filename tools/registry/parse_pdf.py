"""Parse the element descriptions (chapter 6) and table structures (chapter 7) of a CICPA audit data standard,
from `pdftotext -layout` output. Prints JSON."""
import json, re, sys

ATTRS = {'标识符': 'id', '中文名称': 'zh', '英文名称': 'en', '说明': 'desc', '数据类型': 'type', '表示': 'repr',
         '约束条件': 'constraint', '数据来源': 'source'}
PAGE_JUNK = re.compile(r'^\s*(T/CICPA \d{4}—\d{4}\s*)?$|^\s*[IVX]+\s*$|^\s*\d{1,3}\s*$|^\s*\d{1,3}\s+T/CICPA|^\s*T/CICPA \d{4}—\d{4}\s*\d*\s*$')
KV = re.compile(r'^\s*(' + '|'.join(r'\s*'.join(k) for k in ATTRS) + r')\s*[：:]\s*(.*)$')
HEAD = re.compile(r'^\s*(?:\d+(?:\.\d+)+\s+)?([^\sA-Za-z][^\s]*?)\s+([A-Z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+)\s*$')


def lines(path):
    for ln in open(path, encoding='utf-8'):
        ln = ln.rstrip('\n').replace('\f', '')
        if PAGE_JUNK.match(ln):
            continue
        yield ln


def parse(path):
    ls = list(lines(path))
    # chapter 7 (structures) starts at the first caption "表N ...数据结构" after the descriptions
    elements, heads, cur, key = [], [], None, None
    struct_start = None
    for i, ln in enumerate(ls):
        if '...' in ln:
            continue
        if re.match(r'^\s*表\s*\d+\s+\S+数据结构\s*$', ln) and elements:
            struct_start = i
            break
        m = KV.match(ln)
        if m:
            k = ATTRS[re.sub(r'\s', '', m.group(1))]
            if k == 'id':
                if not re.fullmatch(r'\d{9}', m.group(2).strip()):
                    continue  # the attribute list in chapter 4
                cur = {'id': m.group(2).strip(), 'head': heads[-1] if heads else None}
                elements.append(cur)
            elif cur is not None:
                cur[k] = m.group(2).strip()
            key = k
            continue
        h = HEAD.match(ln)
        if h and not ln.strip().startswith(('例', '注')):
            heads.append((h.group(1), h.group(2)))
            key = None
            continue
        if cur is not None and key in ('desc', 'en', 'zh') and ln.strip():
            cur[key] += ln.strip()
    for e in elements:
        for k in ATTRS.values():
            e.setdefault(k, '')
        e['en'] = e['en'].replace(' ', '')
    # structures and key tables
    tables, cur_t, mode = [], None, None
    for ln in ls[struct_start or len(ls):]:
        if re.match(r'^\s*附\s*录\s*A', ln) or re.match(r'^\s*<\?xml', ln):
            break
        m = re.match(r'^\s*表\s*(\d+)\s+(\S+?)数据结构\s*$', ln)
        if m:
            cur_t = {'caption': m.group(2), 'ids': [], 'keys': []}
            tables.append(cur_t); mode = 'ids'; continue
        if re.match(r'^\s*表\s*\d+\s+\S+标识\s*$', ln):
            mode = 'keys'; continue
        if cur_t is None:
            continue
        if mode == 'ids':
            for i_ in re.findall(r'(?<!\d)(\d{9})(?!\d)', ln):
                cur_t['ids'].append(i_)
            t = re.match(r'^\s*(\d{2})\s+(\S+表)\s', ln)
            if t:
                cur_t['no'] = t.group(1)
        elif mode == 'keys':
            r = re.match(r'^\s*(\d+)\s+(.+?)\s{2,}(主键|外键|主/外键|主键/外键)\s+(.+?)\s{2,}(\S+)\s*$', ln)
            if r:
                cur_t['keys'].append({'n': int(r.group(1)), 'zh': r.group(2).replace(' ', ''), 'kind': r.group(3),
                                      'ref_el': r.group(4).replace(' ', ''), 'ref_table': r.group(5)})
    return {'elements': elements, 'heads': heads, 'tables': tables}


if __name__ == '__main__':
    json.dump(parse(sys.argv[1]), sys.stdout, ensure_ascii=False, indent=1)
