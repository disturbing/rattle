<!-- Copyright 2026 d-rattle contributors -->
<!-- SPDX-License-Identifier: Apache-2.0 -->

# What is left to prove about `--target wasm32`

`codegen` is a backend in Rattle. `backend` is by77er's backend in AnTT, which has a proof: `module_meets_claim`, and
`module_meets_claim_checked` for optimized programs, say that a module that `module_of` gives keeps what is proved of
the program's MIR. `codegen` is meant to give the same bytes. Nothing proves that yet, so `rattle build --target
wasm32` needs `--unproved`, and no step that makes or checks a proof takes the target.

## What is trusted until then

- **All of `codegen`** but its encoder (step 1), since only tests compare it with `backend`. `tests/compare.py`
  computes `backend` with `antt nf` on a program and compares the bytes. A match says nothing about another program.
- **`input` and `compiler/cli/rattle/src/build/wasm.rt`**, which pick the passes that run before, and refuse programs.
- **The compiler itself,** as in any `--unproved` build: the front end, and the passes as they were run.
- **What by77er's proof trusts too:** the model of WebAssembly, the runtime that runs the module, and the host
  (`README.md`, "What is trusted"). `portable/channel.mjs` isn't the host that `HostContract` was written beside: a
  read there may wait, and the program's stack is suspended meanwhile.

## The theorem that lets `--unproved` go

For a source `it` and layout `layout` that stand for the arguments, and `module_bytes` what `wasm32::compile` gives:

```
pub fn compile(source: &Source<'_>, rewrites: Rewrites) -> Result<Compiled, Error>
    ensures { IfOk result λ it. ∃ layout. bytes_of (source_of limits indices main) layout ≡ it.module
        × (¬ it.module ≡ []) × AreIndices limits crates own main layout.statics }
```

where `indices` is `with_inputs own`, or `checked_indices (sunk_indices (with_inputs own))` for `-O3`. The layout is
only a hint: by77er's theorem holds for every one that `module_of` takes, so nothing has to be proved about the order in `survey.rt`.
The layout also has `choices`, which say for each function which homes it keeps in locals, or that it is a stub. They are hints too:
`compiled_with` checks the homes, and a stub only overflows. So nothing has to be proved about how `bodies/choices.rt`
and `bodies/uses.rt` pick, and they can change without a change in `backend`.

The theorem doesn't say which functions are stubs, and never did: every claim allows an overflow at any call. With `choices`, even
a function that `backend` can compile may be one. That a program which reaches a stub is refused is up to `reachable_stubs` in `lib.rt` and to `build/wasm.rt`, which only tests cover.
From this, `module_meets_claim` (or `module_meets_claim_checked`, with what `optimize_mir` ensures as `ArePassed`)
gives the claim for the module, and a verdict can write one.

## In this order

Each step needs only those before it. "Same" in step 1 to 9 means: for all arguments, the Rattle function gives what the
AnTT function gives, or `None` where that gives `none`.

- [ ] 0. **`codegen` never panics, and ends.** The first is done: the crate is `#![never_panics]`, as `arm64_macos` is,
      and all its goals are proved. So `write_executable` in `build/whole.rt`, which is `#[never_panics]` and calls this
      crate through `build/wasm.rt`, promises what it did before, and says nothing about what a module does. Left: the
      `#[partial]` where the proof needs a value.
- [x] 1. `syntax.rt`, `leb.rt`, `encoder.rt`: the same bytes for the same module. They need nothing else. What this
      says, what it asks of later steps, and what it can't say of library modules is under "What the encoder's proof
      says, and leaves".
- [ ] 2. `helpers.rt`: the same three functions. Closed terms, so by computing.
- [ ] 3. `mini/words.rt`, `mini/terms.rt`, `mini/arithmetic.rt`: the same words, on numbers below their bounds.
- [ ] 4. `mini/program.rt`, `mini/operands.rt`, `mini/objects.rt`, `mini/scalars.rt`, `mini/simple.rt`: the same
      commands. This rests on what `compiler/backend/abi/layout` already ensures about types and layouts.
- [ ] 5. `mini/frames.rt`, `mini/calls.rt`, `calls.rt`: the same frames and call numbers.
- [ ] 6. `selecting.rt`, `words.rt`: the same instructions for a word and for a command.
- [ ] 7. `bodies.rt`, `bodies/functions.rt`: the same function, for the homes that `Choice` says, or a stub where it says none.
      `bodies/uses.rt` and `bodies/choices.rt` pick the homes, and need nothing but step 0.
- [ ] 8. `mini/data.rt`, `loading.rt`, `table.rt`, `survey.rt`, `program.rt`: the same data and the same module.
- [ ] 9. `resume.rt`, `sinking.rt`, `checks.rt`: the same MIR.
- [ ] 10. `lib.rt`: the theorem above.
- [ ] 11. `input` and `build/wasm.rt`: that what is pruned and optimized before stands for the program (`ArePassed`).
      `input/src/again.rt` has to give what `pruning` gives.
- [ ] 12. `verdict --target wasm32`, which writes a module only with the theorem. Then `--unproved` isn't needed.

What `mini` is the same as has a proof only about x86-64's use of it. That is no matter: only equality is asked here.

The contracts of steps 2 to 10 name AnTT's functions in the crate `wasm_theory` (`theory/`). It has `backend` but its
proofs, `RattleMini`, and the runtime's routines as data. `theory/share.sh` writes these modules from by77er's files,
and changes only the names of modules. Bazel runs it; for other tools, run it by hand first. `codegen/proofs/Shared.antt`
shows that these definitions and the encoder's contracts meet.

## Where the algorithm differs, though the result should not

These need a lemma of their own, not just an induction along both functions.

| Rattle | AnTT | Why the same |
|---|---|---|
| `checks.rt` keeps facts as a set, and what a body changes as a set | lists, looked through for each fact | Only membership is ever asked |
| `sinking.rt` goes on after a window | starts over without it | If the rest fails, both fail |
| `mini/data.rt` `scalar_bytes`, `is_within` | `by_semantics` encodes a value by the semantics | One case for each scalar type |
| `survey.rt` compiles a function once, with the numbers of functions, addresses and types left open, and `encoder.rt` `close` fills them in | `function_code` takes the places | The places are used only as numbers in the code (`number_code`, `call`), and every item that code names has one |
| `lib.rt` `compile_again` takes what an earlier build made of an item | makes all of them | An item's contents depend only on the sources that `sources.rt` lists, and those are compared byte by byte |
| `encoder.rt` `code` has a stack | recurs | The same steps in the same order |
| `table.rt` makes a type's steps of `mix` into one | goes through them all | Each step is `so_far * a + b` modulo a number. It only picks a layout |
| All of `codegen` adds and multiplies with `saturating_…` | natural numbers | A module's sizes are far below 2^64, and `module_of` refuses 2^31 |
| `program.rt` `pieces_of` goes from the first byte to the last | from the last to the first | Both split at just the runs of 16 or more zeros between two other bytes, and leave out those at both ends |
| `encoder.rt`, `words.rt`, `bodies.rt` append to one buffer | append lists | `◌++◌` is associative |

## What the encoder's proof says, and leaves

`Encoded::of` gives code with holes: for all addresses and numbers that the module may choose, the bytes with the holes
filled are those of `Wasm.Encoder` for the same instructions. `close` appends just those bytes, for the module's own
choice, after their length. `nested` in `codegen/proofs/Flat.antt` then says that they are the bytes of the nested code
that AnTT's encoder takes, if both have the same tokens. `codegen/proofs/Joining.antt` says the same of what `syntax.rt`
puts around code.

`encoded_as_importing` gives the whole file: for every AnTT module `it` that is the same as `m`, if the file has less
than 2^32 bytes, it is `encoded_as true it`. "The same" is `IsModule` in `codegen/specs/Whole.antt`. `gives` and
`all_given` in `codegen/proofs/Gives.antt` show that what `Encoded::of` ensures is what `IsModule` asks of each
function. `meets` in `codegen/proofs/Example.antt` is a small module that has all of it, with a hole of each kind, and
`file` there computes its bytes.

Each contract has premises, and whoever calls it owes them:

- **Nothing is missing.** `place_in` and `index_at` in `codegen/specs/Encoded.antt` give 0 for a name with no place and
  a type with no number, as the code does. The bytes are then equal, and wrong in both. `HasAllNumbers` there says that
  nothing is missing: each item of a hole is one of the piece's names, each name has a place, and each of the code's
  types is in the module's list. No contract of `encoder.rt` asks for it, since none needs it to be equal.
  **`program.rt` (step 8) has to prove the first two for every piece**, and the theorem about `compile` has to use
  them. Nobody owes the third: `have_numbers` in `codegen/proofs/Functions.antt` proves it of every list that
  `Types::of` gives.
- **The module is the same** (`IsModule`). Step 8 owes that the imports, the table, the pages and the data are those of
  the module that `module_of` gives, that no global is there, and that each piece's code is what `Encoded::of` gave for
  a function with the same types, locals and tokens.
- **The file has less than 2^32 bytes.** Nothing in `codegen` tests this yet. It is a premise about the result, so that
  the caller can: **`program.rt` has to look at the length of what `encoded_as_importing` gives, and
  refuse the module** if it isn't below 2^32. From it follow the bounds on the number of types, on the table and on the
  size of each section.
- **Data begins below 2^32** (`DataFit`). `module_of` bounds the data by 2^31, so step 8 can show it.
- **The constants of an `i32` are below 2^32** (`Fits`). `selecting.rt` and `words.rt` (step 6) owe that.
- **Sizes.** A function's code names fewer than 2^32 types (`TypesFit`). `module_of` doesn't give this: it bounds the
  data and the places by 2^31, and not the size of the code. So `codegen` has to test it, or show it from the size of
  what it wrote.
- **Sums that stop.** `names_in` adds a place to the image's start, and to the first own function's number, and stops
  at 2^64 - 1, as the code does. AnTT's encoder adds natural numbers. Step 8 has to show that no sum reaches that.

**A library module has no counterpart in AnTT**, whose encoder writes programs only. So `encoded_library` can't be
shown to be the same as anything. Its contract has the premises above about holes, data and the file's length, which
`library.rt` owes, and says what can be said without a counterpart: the file begins as every module does, with the list
of types that `distinct` gives; it ends with the code section and the data section, which are the same as in a program;
and between them are only whole sections, with ascending numbers from 2 to 9. **It doesn't say what those hold**: the
imports, the functions' types, the table, the memory, the global `frame`, the exports and the table's elements. Of
those, only tests say something, and they are `tests/library.mjs`, which someone has to run: neither `tests/all.sh` nor
the repository's CI does. It has Node make an instance of each module, and looks at:

- the import (`rattle.panic`, and no other), the names of the exports in two of its crates, that the memory can't grow,
  and in one crate how many pages it has;
- the types, the numbers behind the exports and the table by what they do: calls give the answers that the same
  functions give in a program, also through pointers;
- the address in `frame` by reading and writing there.

`tests/unproved/wasm32.sh` builds library modules too, but only compares them with each other.

## Each function, and what it has to equal

`tests/proof_list.py` checks that each function of `codegen` is here. A name with nothing after it is that of the
AnTT function too. Tick a file when all in it that equal something are proved. Of the three in `encoder.rt` that equal
nothing, `encoded_library` has the contract above, and `own_calls` and `calls_by_table` have none.
The functions of `bodies/choices.rt` and `bodies/uses.rt` were written after the AnTT functions given here, but
needn't give the same.

- [ ] **`bodies.rt`**
  - as in `WasmBackend.Bodies`: `words`, `host_types`, `stops`, `trap_host`, `function_type`, `fits_two_words`, `first_half`, `second_half`, `part_width`, `part_of`, `spill_place`, `spare_place`, `to_float`, `from_float`, `float_operation`, `float_whole`, `float_unary_op`, `just_below_half`, `float_steps`, `operand_pushed`, `nan_constant`, `comparison`, `compared_in`, `reads_home`, `store_flag`, `float_change`, `sign_of`, `whole_code`, `int_to_float`, `float_to_int`, `cast_code`, `number_form`, `passed_word`, `number_cast`, `number_cast_in`, `call_modulus`, `is_access`, `passed_code`, `keep`, `place_code`, `keep_words`, `float_type`, `halves_of`, `argument_word`, `words_to_pass`, `is_passed`, `passed_homes`, `other_words`, `call_target`, `function_call`, `host_call`, `call_word`, `return_code`, `widest_part`, `receive_parts`, `receive_copy`, `receive_argument`, `prologue`, `begin_storage`, `placed_code`, `simply`, `call_statement`, `atomic_type`, `fetch_with`, `atomic`, `atomic_code`, `special`, `keep_mem`, `keep_in`, `float_pushed`, `keep_float`, `float_code`, `keep_pair`, `kept_call`, `direct_code`, `run_statement`, `run_body`
  - as in `WasmBackend.Words`: `word_code`, `command_code`
  - otherwise: `run_to_nested` (`run_body` up to a statement with others in it); `run_arm` (an arm of `run_arms`); `push_arms` (the arms of `run_statement`'s `if`); `pair_code` (`run_pair`); `pair_of` (the first half of `run_pair`); `takes` (the types in `host_types`); `none` (the empty `Code`); `float_arithmetic` (cases of `float_code`); `float_comparison` (cases of `float_code`); `bounded` (at_most and at_least; `float_to_int` has the six ends in it, and to_int32); `keep_form` (`cast_keep`); `passed_to` (a store of `passed_code`); `flush_for_around` (the flush around a host call); `frame` (a record of `WasmBackend.Words`); `has_room_for` (the room that a call checks); `special_intrinsic` (cases of `special`); `assign_code` (an assignment in `run_statement`); `is_late` (`late_method`)
- [ ] **`bodies/choices.rt`**
  - as in `WasmBackend.Bodies`: `is_f64`, `code_locals`, `home_slots`, `number_apart`, `is_cold`, `depth_body`, `is_direct`, `kept_among`, `chosen_among`, `promoted_for`, `has_code_with`, `chosen_homes`, `all_direct`, `best_homes`, `keeps_address`, `with_address`, `keep_used`, `hottest`
  - as in `WasmBackend.Checks`: `inside`
  - otherwise: `push_inner` (the arms of a statement in `code_locals`); `new` (a constructor); `of` (`inside`); `add` (`with_address`); `has` (`kept_among`); `is_system_call` (a case of `is_cold`); `is_costly` (a case of `chosen_among`); `part_locals` (`code_locals`)
- [ ] **`bodies/functions.rt`**
  - as in `WasmBackend.Bodies`: `entry_words`, `numbered_from`, `stub`, `compiled_with`, `compiled_in`, `function_code`
  - as in `RattleMini.Control`: `compiled`, `or_stub`
- [ ] **`bodies/uses.rt`**
  - as in `WasmBackend.Bodies`: `local_uses`, `operand_uses`, `rvalue_uses`, `statement_uses`, `body_uses`, `parameter_uses`, `float_depths`, `kept_parts`
  - as in `RattleMini.Code`: `merged`
  - otherwise: `simple_command` (a step of `command`); `word` (`word_uses`); `range` (`range_uses`); `side` (`side_uses`); `command` (`command_uses`); `half` (`half_uses`); `home` (`home_uses`); `is_apart` (`apart` in `number_apart`)
- [ ] **`calls.rt`**
  - as in `WasmBackend.Bodies`: `call_number`
- [ ] **`checks.rt`**
  - as in `WasmBackend.Checks`: `kill`, `keep`, `compare_of`, `by_order`, `is_bounded`, `decide_on`, `less_if`, `learned_on`, `inside`, `known`, `written`, `assigned`, `check_body`, `check_function`
  - otherwise: `check_to_nested` (`check_body` up to a statement with others in it); `next_arm` (`check_statement` of a `Switch`); `resume_after` (the rest of `check_body`); `unreached` (`check_body` with nothing known); `locals` (what `ignores` looks at); `learn` (`◌∷◌`, without a copy); `changed_in` (`frees`, for all facts at once); `is_plain` (`plain`); `with_body` (`checked_with`, `sunk_with`)
- [x] **`encoder.rt`**
  - as in `Wasm.Encoder`: `ty_code`, `tys`, `function_type`, `unary_code`, `binary_code`, `compare_code`, `base`, `load_code`, `store_code`, `float_unary_code`, `float_binary_code`, `float_compare_code`, `float_base`, `conversion`, `constant`, `type_index`, `runs_of`, `block_type`, `code`, `instr`, `vector`, `section`
  - otherwise: `by_sign` (`is_signed`, added); `add` (`distinct` and `is_among`, a type at a time); `with_number` (cases of `instr`); `of` (`function_body`, before its numbers are known); `type_number` (`code_names`, for one function); `hole` (`instr`, for a number that isn't known yet); `place_of` (the number that `instr` has); `close` (the rest of `function_body`); `closed` (`function_body`, for some functions); `decimal` (a number's digits, in the export section); `name` (as in the import and export sections); `data_entry` (the data section in `encoded_as`); `encoded_as_importing` (`encoded_as true`); `first_section` (the first section of `encoded_as`); `code_and_data` (the last two sections of `encoded_as`); `own_calls` (none: only a library module uses it); `calls_by_table` (none: only a library module uses it); `encoded_library` (none: only a library module uses it)
- [ ] **`helpers.rt`**
  - as in `WasmBackend.Helpers`: `get`, `put`, `k`, `op`, `division_round`, `division_choice`, `compare_round`, `compare_next`, `compare_answer`, `multiply_high_helper`, `long_division_helper`, `compare_bytes_helper`, `helpers`
  - as in `Wasm.Syntax`: `compare`
  - otherwise: `helper` (the record of a function); `multiply_high_body` (`multiply_high_helper`)
- [x] **`leb.rt`**
  - as in `Wasm.Leb`: `unsigned_leb`, `signed_leb`, `u32`, `s32`, `s33`, `s64`
  - otherwise: `power` (`2 ^ n`)
- [ ] **`lib.rt`**
  - otherwise: `rewritten` (`resumed`, which a coroutine's term applies, and then `swept`); `swept` (`sink_function` (Sinking), then `check_function` (Checks)); `starts_thread` (none: it only refuses); `builds_tables` (none: it only refuses); `compile` (`bytes_of`); `compile_with_layout` (`bytes_of`); `compile_again` (`bytes_of`, whatever `kept` holds); `new` (a constructor); `laid_out` (`bytes_of` of `source_of … (with_inputs …)`); `answer` (none: it only refuses); `next_number` (none: a number for a new item); `number_at` (none: the number of a table's entry); `compile_library` (none: the way in to `library.rt`); `system_calls` (none: only a library module is refused for them)
- [ ] **`library.rt`**
  - otherwise: `check_slices` (none: only a library module uses it, and no proof of a program needs it); `compare` (the same); `element_size` (the same); `end` (the same); `float_type` (the same); `function_made` (the same); `functions` (the same); `give` (the same); `host_function` (the same); `int` (the same); `int_size` (the same); `is_not_empty` (the same); `map_code` (the same); `mode_of` (the same); `module_of` (the same); `number_passing` (the same); `op` (the same); `order_callees` (the same); `outside_of` (the same); `pages_for` (the same); `panics` (the same); `parameter` (the same); `passing` (the same); `reason_of` (the same); `refused` (the same); `signature_of` (the same); `store` (the same); `term_of` (the same); `types` (the same); `word` (the same); `wrapper` (the same)
- [ ] **`listing.rt`**
  - as in `RattleMini.Survey`: `int_name`, `format_name`, `scalar_text`, `arguments_text`, `callee_text`
  - otherwise: `type_texts` (`type_text`, for all types); `text_of` (`type_text`); `thing_text` (`item_text`); `choice_text` (none: only the comparison uses it); `layout_text` (none: only the comparison uses it)
- [ ] **`loading.rt`**
  - otherwise: `read_only_array` (`input_statics` in `RattleLinuxInputs.Inputs`); `input_statics` (`input_statics no_inputs`, in the order of `with_inputs`)
- [ ] **`mini/arithmetic.rt`**
  - as in `RattleMini.Arithmetic`: `is_long`, `is_word`, `with_sign`, `zero_extended`, `sign_extended`, `extended`, `reversed`, `is_negative`, `equal`, `less`, `negated_if`, `magnitude`, `signs_differ`, `quotient`, `rest`, `is_outside`, `add_overflows`, `sub_overflows`, `largest`, `mul_overflows`, `saturate`, `amount_of`, `moved_left`, `moved_right`, `rotated`, `opposite_amount`, `complement`, `subtracted`, `div_overflows`, `compared`, `binary`, `own_bits`, `zeros_above`, `zeros_below`, `ones`, `reverse`, `unary`, `high_half`, `halves`, `wide`, `funnel`, `saturating_cast`, `bool_not`, `bool_binary`
  - as in `WasmBackend.Words`: `width`
  - as in `Wasm.Floats`: `least`
  - as in `RattleMini.Arithmetic.Terms`: `each`
  - otherwise: `unsigned_of` (`unsigned` of `RattleLanguage.Value`); `power` (`2 ^ n`); `greatest` (`greatest`, by cases of the width); `extended_bits` (`literal ∘ from_bits`)
- [ ] **`mini/calls.rt`**
  - as in `RattleMini.Statements.Calls`: `word_in`, `incoming`, `is_word`, `as_word`, `lay`
  - as in `RattleMini.Control`: `has_key`, `is_one_of`, `bits_of`
- [ ] **`mini/data.rt`**
  - as in `RattleMini.Chunks`: `size_of`, `total`, `is_zero`, `repeated`, `lay`
  - as in `RattleMini.Data`: `digits`, `word`, `points`, `scalar_chunks`, `chunks_of`, `elements_of`, `fields_of`, `static_datum`, `rows`, `table_datum`
  - otherwise: `begin` (a step of `chunks_of`); `simple_chunks` (its cases with no constant inside); `go_on` (a step of `elements_of` and `fields_of`); `is_over` (`n < 2 ^ (8 * size)`, negated); `push_gap` (`lay`); `are_closed` (`closed` gives a value for each); `is_same` (`if_same`); `scalar_bytes` (`by_semantics` of a scalar); `restriction` (`is_restricted`); `canonical_nan` (`some_nan format 0`); `size_of_float` (`float_size`); `is_within` (`if_outside`, in `restricted`); `closed_environment` (`closed_context`); `local_datum` (`local_contents`); `declares_method` (`declares_method` of `RattleLanguage.Types`)
- [ ] **`mini/frames.rt`**
  - as in `RattleMini.Frames`: `spare_depth`, `home`
  - as in `WasmBackend.Bodies`: `padded`
  - as in `RattleMini.Control`: `round_up`, `storage_at`, `most`, `homes_from`, `body_needs`, `plan_for`
  - otherwise: `size_or_zero` (`extent`, or 0); `alignment_or_zero` (`extent`, or 0)
- [ ] **`mini/objects.rt`**
  - as in `RattleMini.Objects`: `plus`, `times`, `width_for`, `load_integer`, `store_integer`, `minus`, `look_up`, `as_integer`, `get`, `set`, `field`, `advance`, `element`, `runs`, `get_variant`, `set_tag`
  - as in `Wasm.Valid`: `all`
  - otherwise: `bits_type` (`bits_type` of `RattleLanguage`); `move_object` (`move`)
- [ ] **`mini/operands.rt`**
  - as in `WasmBackend.Sinking`: `is_among`
  - as in `RattleMini.Operands`: `word_at`, `code_behind`, `constant_number`, `item_address`, `local`, `source`, `type_of`, `read`, `read_word`, `write`, `place`, `table`, `known_callee`, `callee_pointer`, `callee_code`
  - otherwise: `constant_of` (`constant_number`); `nan_bits` (`nan_bits` of `RattleLanguage.Floats`); `method_of` (`method_of` of `RattleLanguage.Types`); `concrete` (`concrete` of `RattleDenotation.Context`); `read_known` (`read_known` of `RattleDenotation.Expressions`)
- [ ] **`mini/program.rt`**
  - as in `RattleMini.Index`: `find`
  - as in `RattleMini.Data`: `as_elements`
  - as in `RattleMini.Objects`: `size`, `alignment`
  - as in `RattleMini.Layouts`: `find_field`
  - otherwise: `new` (a constructor); `note` (none: it numbers the items that a function names); `take_noted` (none: the same); `scalar` (the pattern `scalar ty`); `layout_of` (`layout_of` of `RattleLanguage`); `part_of` (`part_of` there); `argument_of` (`argument_of` there); `arguments_of` (the pattern `instance_of _ arguments`); `environment_of` (`Context` of a function's terms); `impl_of` (`impl_of` of `RattleLanguage.Types`); `concrete` (`concrete` of `RattleDenotation.Context`)
- [ ] **`mini/scalars.rt`**
  - as in `RattleMini.Statements.Scalars`: `by_sign`, `without_sign`, `negated`, `absolute`, `apply_unary`, `apply_binary`, `as_int`, `resized`, `on_words`, `funneled`, `computed_intrinsic`, `computed`
  - as in `RattleMini.Statements.Vectors`: `as_bits`, `lane_of`, `top_bit`, `lane_number`, `convert`, `vector`
  - otherwise: `sign_bit` (`2 ^ (width - 1)`); `reader_type` (`Reader.type`); `reader_number` (`Reader.number`)
- [ ] **`mini/simple.rt`**
  - as in `RattleMini.Simple`: `run_bulk`, `set_word`, `sized_place`, `run_intrinsic`, `evaluate`, `simple`
  - as in `RattleMini.Objects`: `build`, `fill_array`
  - otherwise: `as_const` (the pattern `a_const n`); `constant_of` (`const_value` in `evaluate`); `set_number` (`set`)
- [ ] **`mini/terms.rt`**
  - as in `RattleMini.Arithmetic.Terms`: `is_zero`, `unless_zero`, `zero_with`, `plus`, `minus`, `times`, `both`, `either`, `differ`, `pick`, `opposite`, `pair`, `sum`, `difference`, `product`, `picked`, `are_equal`, `is_before`, `shifted_left`, `shifted_right`, `by_halves`, `product_is_long`
  - otherwise: `half_of` (a half of `Pair`); `is_nonzero` (`is_zero`, negated)
- [ ] **`mini/words.rt`**
  - as in `RattleMini.Words`: `load`, `unary`, `binary`, `choose`
  - as in `RattleMini.Arithmetic.Terms`: `both`
  - as in `RattleMini.Numbers`: `literal`, `of_word`
  - otherwise: `push_parts` (none: the parts, for a loop); `has_parts` (none: the same); `detach` (none: for `drop`); `take` (none: the same); `drop` (none: it frees memory); `byte_count` (`bytes`); `low_word` (a half in `literal`); `high_word` (a half in `literal`)
- [ ] **`names.rt`**
  - otherwise: `vector` (as in `encoder.rt`); `name_section` (none: only `--wasm-names` uses it, after the module)
- [ ] **`nans.rt`**
  - otherwise: `canonical` (none: only a library module with `--wasm-canonical-nans` uses it); `changed` (the same); `makes` (the same); `takes_any` (the same); `with_canonical_nans` (the same)
- [ ] **`program.rt`**
  - as in `WasmBackend.Program`: `datum_of`, `laid`, `data_bytes`, `main_is_first`, `pieces_of` (whose steps are those of before), `module_of`, `entry`
  - otherwise: `text` (a message); `fmt` (a message); `describe` (a message); `size_of` (`total`); `set_place` (how `numbered` and `laid` add places); `place_of` (`find`); `mode_of` (the stack's end is a constant there)
- [ ] **`resume.rt`**
  - otherwise: `from_label` (as in `RattleDenotation.Coroutine`); `what_is_left` (the end of `inside` and `inside_arms` there); `resumed` (as there, with `entries` and `or_abort`)
- [ ] **`selecting.rt`**
  - as in `WasmBackend.Selecting`: `local_type`, `value_in`, `is_divisor`, `never_traps`, `effect`, `effects`, `all_set`, `cost`, `select_code`, `branch_code`
  - otherwise: `on_one` (cases of `effect`); `on_two` (cases of `effect`)
- [ ] **`sinking.rt`**
  - as in `WasmBackend.Sinking`: `operand_ok`, `operands_ok`, `place_ok`, `argument_ok`, `arguments_ok`, `callee_ok`, `rvalue_ok`, `sink_body`, `sink_statement`, `built_in`, `sink_function`
  - otherwise: `window_at` (the start of `window`, with `prefixed`); `sink_to_nested` (`sink_body` up to a statement with others in it); `begin_side` (the side in `window`); `after_side` (the rest of `window`); `next_arm` (`sink_statement` of a `Switch`); `go_on` (the rest of `sink_body`); `statement` (the statement of a nested body, built again); `has` (the predicate `dead`)
- [ ] **`sources.rt`**
  - otherwise: `new` (a constructor); `now` (a field); `add` (none: this file only says what a later build can keep); `declaration` (none: the same); `function` (none: the same); `numbers_of` (none: the same); `function_at` (a lookup in the program); `is_full` (none: there are too many items to number); `take` (none: the same); `set_names` (none: the same); `take_declaration` (none: the same); `deepen` (none: the same); `note_shapes` (none: the same); `deep` (none: the same); `shape_stamp` (none: the same); `shapes_stamp` (none: the same); `stamp` (none: the same); `add_terms` (none: the same); `ids_of_function` (none: the same); `ids_of_declaration` (none: the same)
- [ ] **`survey.rt`**
  - as in `RattleMini.Survey`: `survey`
  - otherwise: `function_at` (a lookup in the program); `function_of` (`function_code`, with its items by number); `datum_made` (`datum_of`, likewise); `batch_of` (some of both); `renumber` (none: from one table's numbers to another's); `items_of` (the program's `types` and `impls`); `is_good` (none: whether an earlier build's item will do); `new` (a constructor); `made` (a lookup); `put` (an insertion); `is_full` (none: `survey` then refuses the program); `make` (`function_code` and `datum_of`, on several threads); `reached_from` (none: it only decides what is refused); `mark` (an insertion in a set); `has` (a lookup)
- [x] **`syntax.rt`**
  - as in `Wasm.Syntax`: `plain`
  - as in `RattleMini.Words`: `then`
  - otherwise: `push_if` (a `W.if`); `push_block_loop` (`W.block` of a `W.loop`)
- [ ] **`table.rt`**
  - as in `RattleMini.Linker.Directory`: `scalar_number`, `hash`
  - otherwise: `and` (`mix`); `then` (two steps of `mix`); `from` (steps of `mix`); `times_plus` (a step of `mix`); `mix_of` (`mix_type`, looked up); `mix_all` (`mix_types`); `add_shape` (`mix_type`, a type at a time); `add_thing` (`hash`); `new` (a constructor); `shapes` (a field); `things` (a field); `shape` (a lookup); `thing` (a lookup); `is_full` (none: there are too many); `take_in` (none: from one table's numbers to another's); `renumbered` (none: the same); `all_renumbered` (none: the same); `arguments_of` (`layout`'s, and nothing for a foreign handle); `known_all` (none: the same); `number` (none: a type for its handle); `number_all` (none: the same); `value_of` (none: a handle for its type); `handle` (none: the same); `handles` (none: the same)
- [ ] **`words.rt`**
  - as in `WasmBackend.Words`: `fits_in`, `to_word`, `of_word`, `number_code`, `gives`, `mask`, `unary_code`, `test_code`, `binary_code`, `most_by`, `at_most_code`, `half_kind`, `pieces`, `unless_none`, `misses`, `home_access`, `misses_all`, `apart_all`, `valid`, `inside_homes`, `indexed_below`, `access`, `is_framed`, `framed`, `framed_command`, `low_part`, `low_store`, `float_move`, `fill_code`, `flush_code`, `put_code`, `word_code`, `address_code`, `under_code`, `store_in`, `part_load`, `part_address`, `part_store`, `keeps_side`, `split_copy`, `whole_side`, `command_code`, `fits_side`
  - otherwise: `cut` (none: code is appended here, and joined there); `push_word` (a step of `word_code`); `push_all` (its parts); `one_command` (`command_code` of one with no others in it); `address_of` (`address_for`, left open); `load_word` (cases of `load_code`); `store_word` (cases of `store_code`); `below_code` (`word_code` under a store); `with` (`◌++◌`); `load_below` (cases of `part_load`); `copy_code` (the copy in `command_code`); `bulk_copy` (the copy in `command_code`); `keep_word` (`store_in`); `needs_temporaries` (`split_copy`); `spread_code` (`doubled`, `copy_on` and `next_part`, in one loop)
