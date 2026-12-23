# Dogfood: the adder (playground/adder)

What Couplet caught, in order, while I wrote a 1-bit full adder and a 4-bit ripple-carry adder with
loose first contracts. Each step lists the contract, Couplet's verdict, and what it led to.

## 1. Full adder, first contract: the sum bit only

    ensures { specs.bit result.sum ≡ (specs.bit a + specs.bit b + specs.bit carry_in) % 2 }

Rattle proved the body against it. Couplet 0.5.0 said DRAFT: it couldn't find a counterexample, because
it only searched for one when the result is a plain `bool`, not a struct of bools. That was a gap in
Couplet, not in the contract. Fixed in couplet.py (`searched_counterexamples` now tries results that
differ in one field).

Rerun: COUPLET. At a=false, b=false, carry_in=false, both {sum: false, carry: false} and {sum: false,
carry: true} pass; Rattle verified a body returning each. Caught: the contract says nothing about the carry.

## 2. Full adder, tightened

    ensures { specs.bit result.sum + 2 * specs.bit result.carry ≡ specs.bit a + specs.bit b + specs.bit carry_in }

Rattle proved the body. A broken body (carry = a & b) was refused, so the contract has teeth.
Couplet: ONE-LINER, proved by grind.

## 3. 4-bit ripple-carry adder, first contract: the sum bits mod 16

Built from four `full_add` calls, each passing its carry on.

    ensures { specs.sum4 result ≡ (specs.nibble a + specs.nibble b + specs.bit carry_in) % 16 }

Rattle proved the body (on top of the tightened full adder). Couplet: COUPLET. With every input bit
false, the sum bits must be 0 but the carry out may be true or false; Rattle verified a body returning
each. Caught: the contract forgets the carry out, the same mistake as step 1 one level up.

## 4. 4-bit adder, tightened

    ensures { specs.sum4 result + 16 * specs.bit result.carry ≡ specs.nibble a + specs.nibble b + specs.bit carry_in }

Rattle proved the body. A broken body (carry out taken from the third adder) was refused.
Couplet: ONE-LINER, proved by grind.

## Summary

Couplet caught both loose contracts, each with an exact input and two bodies Rattle accepted. It also
caught one gap in itself first: it gave up (DRAFT, not a wrong verdict) on a struct of bools until I
added a counterexample search for that shape. It caught nothing else; both tight contracts proved.
Not tried: building the 4-bit adder on top of the loose full adder.
