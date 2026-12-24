#!/usr/bin/env python3
"""prune.py MAIN LISTING OUTPUT: keeps the items of a listing that `main` can reach.

A listing (from `listing terms`) has each item as two lines, its type and its term, and each crate's
`code`, which names its items and their ids. Ids are 64-bit hashes, so a number of ten digits or more
in a term is taken as a mention of the item with that id. That keeps more than is needed, never less,
but for one thing: a call through a trait finds its impl by searching, so an impl is kept once its
trait, and the types that it is for, are mentioned. What is cut is only what nothing kept can name.
"""
import re
import sys

main_id, listing, output = sys.argv[1], sys.argv[2], sys.argv[3]
number = re.compile(r'(?<![0-9.])[0-9]{10,}(?![0-9])')
entry_name = re.compile(r'^"(Quoted-[0-9]+\.[A-Za-z_]+-?[0-9]*)" ([:=]) ')

types, terms, codes, order = {}, {}, {}, []
with open(listing, encoding='utf-8') as f:
    for line in f:
        m = entry_name.match(line)
        if not m:
            continue
        name, kind = m.group(1), m.group(2)
        if name.endswith('.code'):
            if kind == '=':
                codes[name] = line
            continue
        if kind == ':':
            types[name] = line
            order.append(name)
        else:
            terms[name] = line

# Which names have which id, from each crate's code, and statics' ids from their own terms.
named = {}
element = re.compile(r'record \{0 = ([0-9]+); 1 = "([^"]+)"\}|"(Quoted-[0-9]+\.[A-Za-z_]+-[0-9]+)"')
for code in codes.values():
    for m in element.finditer(code):
        if m.group(1):
            named.setdefault(m.group(1), []).append(m.group(2))
for name in order:
    if types[name].rstrip().endswith('Static"') or types[name].rstrip().endswith('ThreadLocal"'):
        m = re.search(r'[0-9]+', terms[name][len(name) + 4:])
        if m:
            named.setdefault(m.group(0), []).append(name)

# An impl is kept once its trait and the types that its generics name are all mentioned.
impl_trait, impl_needs = {}, {}
for name in order:
    if types[name].rstrip().endswith('Impl"'):
        m = re.search(r'record \{trait = ([0-9]+); generics = (.*?); parts = ', terms[name])
        if m:
            impl_trait.setdefault(m.group(1), []).append(name)
            impl_needs[name] = set(re.findall(r'named_term" ([0-9]+)', m.group(2)))

kept, seen_numbers, work, waiting = set(), set(), [], []

def mention(n):
    if n in seen_numbers:
        return
    seen_numbers.add(n)
    waiting.extend(impl_trait.get(n, []))
    for name in named.get(n, []):
        if name not in kept:
            kept.add(name)
            work.append(name)

mention(main_id)
if not kept:
    sys.exit('error: no item has the id of main, ' + main_id)
while work or waiting:
    while work:
        name = work.pop()
        for n in number.findall(terms[name][len(name) + 4:]):
            mention(n)
    ready = [it for it in waiting if it not in kept and impl_needs[it] <= seen_numbers]
    waiting = [it for it in waiting if it not in kept and not impl_needs[it] <= seen_numbers]
    for it in ready:
        kept.add(it)
        work.append(it)
    if not ready:
        break

def cut(code):
    """The code's lists, with only the kept items."""
    head, rest = code.split(' = ', 1)
    out, i = [], 0
    for m in re.finditer(r'(?:record \{0 = [0-9]+; 1 = "([^"]+)"\}|"(Quoted-[0-9]+\.[A-Za-z_]+-[0-9]+)") ∷ ', rest):
        out.append(rest[i:m.start()])
        if (m.group(1) or m.group(2)) in kept:
            out.append(m.group(0))
        i = m.end()
    out.append(rest[i:])
    return head + ' = ' + ''.join(out)

with open(output, 'w', encoding='utf-8') as f:
    for name in order:
        if name in kept:
            f.write(types[name])
            f.write(terms[name])
    for code in codes.values():
        f.write(cut(code))
print(f'kept {len(kept)} of {len(order)} items', file=sys.stderr)
