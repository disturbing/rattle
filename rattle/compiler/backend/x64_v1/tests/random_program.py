#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""random_program.py SEED FUNCTIONS OPERATIONS [--one-nan] > program.rt

Writes a program of random dataflow on vectors of 16 bytes, floats and words, which prints a hash for each function. It
uses every operation of `std::simd` that `x64_v1` replaces, with enough values alive that some lie on the stack. Link its
dev objects both ways: the usual program on a processor with AVX2 prints what
that of `rattle_x64_v1` has to print on any.

With `--one-nan` every NaN hashes alike. QEMU needs that, since of two NaNs it takes the one that the x87 takes.
"""
import random,re,sys
ONE_NAN='--one-nan' in sys.argv; seed,nf,no=map(int,sys.argv[1:4]); R=random.Random(seed)
INT={'u8':16,'i8':16,'u16':8,'i16':8,'u32':4,'i32':4,'u64':2,'i64':2}; FL={'f32':4,'f64':2}
ALL={**INT,**FL}; out=[]
P=out.append
P('use std::simd::prelude::*;\nuse std::simd::{Simd, StdFloat, Select, ToBytes, SimdElement};\nuse std::process::ExitCode;')
P('''
fn mix(state: &mut u64) -> u64 {
    *state = state.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
    let x = *state;
    (x ^ (x >> 31)).wrapping_mul(0x9E37_79B9_7F4A_7C15)
}
fn word(state: &mut u64) -> u64 {
    let x = mix(state);
    match mix(state) >> 60 {
        0 => 0, 1 => !0, 2 => 0x8000_0000_8000_0000, 3 => 0x7FFF_FFFF_7FFF_FFFF, 4 => x & 0x8181_8181_8181_8181,
        5 => x & 0x1F1F_1F1F_1F1F_1F1F, 6 => 0x8000_0000_0000_0000, 7 => (x & 0xFFFF) << 48 | (x >> 40), 8 => x & 0xFFFF_FFFF, _ => x,
    }
}
fn real(state: &mut u64) -> f64 {
    let x = mix(state);
    match mix(state) >> 60 {
        0 => 0.0, 1 => -0.0, 2 => 0.5, 3 => -0.5, 4 => -1.5, 5 => 2.5, 6 => f64::INFINITY, 7 => f64::NAN, 8 => 4503599627370495.5,
        9 => f64::from_bits(x), 10 => -8388607.5, _ => ((x >> 40) as f64) / 1024.0 - 8000.0,
    }
}
fn single(state: &mut u64) -> f32 {
    let x = mix(state);
    match mix(state) >> 61 { 0 => f32::from_bits((x & 0xFFFF_FFFF) as u32), 1 => -8388607.5, _ => real(state) as f32 }
}
fn add(sum: &mut u64, value: u64) { *sum = (*sum ^ value).wrapping_mul(0x100_0000_01B3).rotate_left(5); }
fn hash(sum: &mut u64, x: Simd<u64, 2>) { let [a, b] = x.to_array(); add(sum, a); add(sum, b); }
''')
bits={'f32':'u32','f64':'u64'}; 
def vt(t): return f'Simd<{t}, {ALL[t]}>'
def tohash(t,v):
    if t=='u64': return v
    if t in FL: return tohash(bits[t],f'{t}s_bits({v})')
    if t in('i8','i16','i32','i64'): return tohash('u'+t[1:],f'{v}.cast_unsigned()')
    return f'Simd::<u64, 2>::from_le_bytes({v}.to_le_bytes())' if t!='u8' else f'Simd::<u64, 2>::from_le_bytes({v})'
P('fn f32s_bits(x: Simd<f32, 4>) -> Simd<u32, 4> { let [a, b, c, d] = x.to_array(); Simd::from_array([a.to_bits(), b.to_bits(), c.to_bits(), d.to_bits()]) }')
P('fn f64s_bits(x: Simd<f64, 2>) -> Simd<u64, 2> { let [a, b] = x.to_array(); Simd::from_array([a.to_bits(), b.to_bits()]) }')
for f in range(nf):
    ts=list(ALL); R.shuffle(ts); main=R.choice(ts)
    L=[]; V=[]; n=0
    P('#[inline(never)]')
    P(f'fn f{f}(state: &mut u64) -> u64 {{'); P('    let mut sum = 0u64;')
    def new(t,e):
        global n
        P(f'    let v{len(V)}: {t if t in("f64s","f32s","w") else vt(t)} = {e};'.replace('f64s','f64').replace('f32s','f32').replace(': w ',': u64 ')); V.append((t,f'v{len(V)}'))
    def pick(t):
        c=[v for (u,v) in V if u==t]
        if not c or R.random()<.05:
            if t=='w': new(t,'word(state)')
            elif t=='f64s': new(t,'real(state)')
            elif t=='f32s': new(t,'single(state)')
            elif t in FL: new(t,'Simd::from_array(['+', '.join(['real(state)' if t=='f64' else 'single(state)']*ALL[t])+'])')
            else:
                if t=='u64': new(t,'Simd::from_array([word(state), word(state)])')
                else:
                    u='u'+t[1:]
                    e=f'Simd::<{u}, {ALL[t]}>::from_le_bytes(Simd::<u64, 2>::from_array([word(state), word(state)]).to_le_bytes())' if u not in('u8','u64') else ('Simd::<u64, 2>::from_array([word(state), word(state)]).to_le_bytes()' if u=='u8' else 'Simd::<u64, 2>::from_array([word(state), word(state)])')
                    new(t,e+('.cast_signed()' if t[0]=='i' else ''))
            return V[-1][1]
        return R.choice(c[-14:])
    if R.random()<.5: P(f'    for _ in 0..3u32 {{')
    else: P('    {')
    for _ in range(no):
        r=R.random()
        if r<.62:
            t=main if R.random()<.45 else R.choice(ts); a,b=pick(t),pick(t); w=8*16//ALL[t]
            if t in INT:
                k=R.randrange(27)
                if k<3: e=f'{a} {R.choice("+-*")} {b}'
                elif k<6: e=f'{a} {R.choice("&|^")} {b}'
                elif k<8: e=f'{a} {R.choice(["<<",">>"])} ({b} & Simd::splat({w-1}))'
                elif k<10: e=f'{a} {R.choice(["<<",">>"])} Simd::splat({R.randrange(w)})'
                elif k==10: e=f'!{a}'
                elif k<13: e=f'{a}.simd_{R.choice(["min","max"])}({b})'
                elif k<15: e=f'{a}.saturating_{R.choice(["add","sub"])}({b})'
                elif k==15: e=f'{a}.abs()' if t[0]=='i' else f'{a}.abs_diff({b})'
                elif k<19: e=f'{a}.simd_{R.choice(["eq","ne","lt","le","gt","ge"])}({b}).select({pick(t)}, {pick(t)})'
                elif k==19: e=f'{a}.rotate_elements_left::<{R.randrange(ALL[t])}>()'
                elif k==20: e=f'{a}.reverse()'
                elif k==21: e=f'{a}.interleave({b}).{R.randrange(2)}'
                elif k==22: e=f'{a}.deinterleave({b}).{R.randrange(2)}'
                elif k==23:
                    u=R.choice([x for x in INT if INT[x]==INT[t]]); a=pick(u); e=f'{a}.cast::<{t}>()'
                elif k==24:
                    if t=='u8': e=f'{a}.swizzle_dyn({b})'
                    else: e=f'Simd::splat(({pick("w")} & {(1<<(w-1))-1}) as {t})'
                elif k==25:
                    new('w',f'{a}.simd_{R.choice(["eq","lt","ge"])}({b}).to_bitmask()'); continue
                else:
                    if t in('i32','i64'): 
                        fl='f32' if t=='i32' else 'f64'; e=f'{pick(fl)}.cast::<{t}>()'
                    else: e=f'Simd::splat({R.randrange(1<<(w-1))})'
            else:
                k=R.randrange(16)
                if k<4: e=f'{a} {R.choice("+-*/")} {b}'
                elif k==4: e=f'{a}.sqrt()'
                elif k<9: e=f'{a}.{R.choice(["floor","ceil","trunc","round"])}()'
                elif k<11: e=f'{a}.simd_{R.choice(["min","max"])}({b})'
                elif k==11: e=f'{a}.mul_add({b}, {pick(t)})'
                elif k<14: e=f'{a}.simd_{R.choice(["eq","ne","lt","le","gt","ge"])}({b}).select({pick(t)}, {pick(t)})'
                elif k==14: e=f'{pick("i32" if t=="f32" else "i64")}.cast::<{t}>()'
                else: e=f'{a}.abs()' if R.random()<.5 else f'-{a}'
            new(t,e)
        elif r<.80:
            t=R.choice(['f64s','f32s']); s=t[:3]; a,b,c=pick(t),pick(t),pick(t); k=R.randrange(10)
            if k<4: e=f'{a} {R.choice("+-*/")} {b}'
            elif k<6: e=f'{a}.mul_add({b}, {c})'
            elif k<9: e=f'{a}.{R.choice(["floor","ceil","trunc","round","round_ties_even","sqrt","abs"])}()'
            else: e=f'if {a} < {b} {{ {b} }} else {{ {c} }}'
            new(t,e)
        else:
            a,b,c=pick('w'),pick('w'),pick('w'); k=R.randrange(14)
            if k<2: e=f'{a} << ({b} & 63)'
            elif k<4: e=f'{a} >> ({b} & 63)'
            elif k==4: e=f'({a}.cast_signed() >> ({b} & 63)).cast_unsigned()'
            elif k==5: e=f'((({a} & 0xFFFF_FFFF) as u32) {R.choice(["<<",">>"])} ({b} & 31)) as u64'
            elif k==6: e=f'{a}.leading_zeros() as u64 ^ {b}'
            elif k==7: e=f'{a}.trailing_zeros() as u64 + ({b} >> 1)'
            elif k==8: e=f'{a}.count_ones() as u64 ^ {b}'
            elif k==9: e=f'(({a} & 0xFFFF_FFFF) as u32).{R.choice(["leading_zeros","trailing_zeros","count_ones"])}() as u64 ^ {b}'
            elif k==10: e=f'if {a} >> ({b} & 63) < {c} {{ {b} }} else {{ {c}.wrapping_add({a}) }}'
            elif k==11: e=f'{a}.wrapping_mul({b}) ^ ({c} >> ({a} & 63))'
            elif k==12: e=f'{pick("f64s")}.to_bits() ^ {a}'
            else: e=f'{pick("f32s")}.to_bits() as u64 ^ {a}'
            new('w',e)
        if R.random()<.06: t,v=V[-1]; 
    for t,v in V:
        if t=='w': P(f'    add(&mut sum, {v});')
        elif t=='f64s': P(f'    add(&mut sum, {v}.to_bits());')
        elif t=='f32s': P(f'    add(&mut sum, {v}.to_bits() as u64);')
        else: P(f'    hash(&mut sum, {tohash(t,v)});')
    P('    }'); P('    sum\n}')
P('fn main() -> ExitCode {\n    let mut state = 12345u64;')
for f in range(nf): P(f'    let mut all = 0u64;\n    for _ in 0..60u32 {{ add(&mut all, f{f}(&mut state)); }}\n    println!("f{f} {{:016x}}", all);')
P('    ExitCode::SUCCESS\n}')
text='\n'.join(out)
if ONE_NAN:
    text=re.sub(r'(\w+)\.to_bits\(\)',r'bitsof(\1)',text)+'''
trait Bits { type Word; fn bits(self) -> Self::Word; }
impl Bits for f32 { type Word = u32; fn bits(self) -> u32 { if self != self { 1 } else { f32::to_bits(self) } } }
impl Bits for f64 { type Word = u64; fn bits(self) -> u64 { if self != self { 1 } else { f64::to_bits(self) } } }
fn bitsof<T: Bits>(x: T) -> T::Word { x.bits() }'''
print(text)
