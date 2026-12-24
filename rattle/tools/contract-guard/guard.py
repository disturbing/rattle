#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Reports what a change altered in what a reviewer has to read: contracts, specs and proof switches.

It doesn't look for changed clauses. It compares everything except plain function bodies, and it
doesn't judge whether a contract is weak. It needs git and Python's standard library alone, and it is
one file, so that CI can run the base branch's copy. README.md has the rules and their limits.

    guard.py check [--base REF] [--head REF]                   a branch, against its merge base
    guard.py commit-msg MESSAGE_FILE [--base REF]              the commit-msg hook
    guard.py edit-hook [--base REF]                            an agent's after-edit hook, JSON on stdin
    guard.py file PATH... [--base REF]                         the same, for files of the work tree
    guard.py tree [--rev REF] [--malformed LIST]               read every tracked file

It exits with 0 if nothing needs an acknowledgement or a commit has it, with 1 if one is missing, and
with 2 if it couldn't compare. `edit-hook` follows Claude Code, where 2 shows stderr to the agent.
"""

import argparse
import ast
import collections
import hashlib
import json
import os
import posixpath
import re
import secrets
import shutil
import subprocess
import sys
import tempfile

GUARD_FOLDER = "rattle/tools/contract-guard/"
DEFAULT_BASE = "origin/main"
# The word that the report puts where the reason goes is no reason.
ACK_LINE = re.compile(r"^Contract-Change:[ \t]+([0-9a-f]{16})[ \t]+(?!REASON[ \t]*$)\S", re.MULTILINE)


class Unreadable(Exception):
    """A file that the guard can't take apart. A change to it is always reported."""


class GuardError(Exception):
    """The guard couldn't compare, so nothing may pass."""


# --------------------------------------------------------------------------------------------------
# AnTT text: comments, strings and where a clause's brace closes.

# The characters after which AnTT takes `--` for a comment (antt-elab's `dashes_begin_a_comment`).
_BEFORE_DASHES = set(" \n(){}.;,@\"»⦃⦄")
# What Rattle's clause reader takes for the end of a word (compiler/syntax/src/antt_text.rt).
_WORD_ENDS = set(" \n(){}.;,@")
_ANTT_SPECIAL = re.compile("\\{-|--|\"|b'|«")
_ANTT_STRING = re.compile(r'"(?:[^"\\\n]|\\.)*"')
_ANTT_BYTE = re.compile(r"""b'(?:[ -&(-\[\]-~]|\\[\\"'nrt0]|\\x[0-9a-fA-F]{2})'""")
# A byte literal is one only if a word ends after it.
_AFTER_LITERAL = set(" \n(){}.;,@\"«»⦃⦄")
_ANTT_FORBIDDEN = re.compile(
    "[\x00-\x09\x0b-\x1f\x7f-\x9f\u00a0\u00ad\u061c\u115f\u1160\u1680\u180e"
    "\u2000-\u200f\u2028-\u202f\u205f-\u2064\u2066-\u206f\u3000\u3164\ufeff\uffa0]"
)


def _nested_end(text, start, opener, closer):
    depth, at = 0, start
    pattern = re.compile(re.escape(opener) + "|" + re.escape(closer))
    while True:
        found = pattern.search(text, at)
        if not found:
            raise Unreadable("a block comment isn't closed")
        depth += 1 if found.group() == opener else -1
        at = found.end()
        if depth == 0:
            return at


def antt_without_comments(text):
    """The text with spaces in place of its comments, so that lines and columns stay."""
    kept, copied, at = [], 0, 0
    while True:
        found = _ANTT_SPECIAL.search(text, at)
        if not found:
            break
        token, start = found.group(), found.start()
        end = None
        if token == "--":
            if start == 0 or text[start - 1] in _BEFORE_DASHES:
                end = text.find("\n", start)
                end = len(text) if end < 0 else end
            else:
                at = start + 1
                continue
        elif token == "{-":
            end = _nested_end(text, start, "{-", "-}")
        elif token == '"':
            string = _ANTT_STRING.match(text, start)
            if not string:
                raise Unreadable("a string isn't closed")
            at = string.end()
            continue
        elif token == "«":
            close = text.find("»", start)
            if close < 0:
                raise Unreadable("an escaped name isn't closed")
            at = close + 1
            continue
        else:
            byte = _ANTT_BYTE.match(text, start)
            alone = start == 0 or text[start - 1] in _BEFORE_DASHES
            at = byte.end() if byte and alone else start + 1
            continue
        kept.append(text[copied:start])
        kept.append(re.sub("[^\n]", " ", text[start:end]))
        copied = at = end
    kept.append(text[copied:])
    return "".join(kept)


def antt_clause_end(text, start):
    """Where the `}` that closes the clause at `start` ends. A port of Rattle's `antt_text::len`."""
    gap, word, line, block, string, escaped = range(6)
    mode, depth, comments, at, size = gap, 1, 0, start + 1, len(text)
    while at < size:
        char = text[at]
        after = text[at + 1] if at + 1 < size else ""
        if mode <= word:
            if char == "{" and after != "-":
                depth += 1
            elif char == "}":
                if depth == 1:
                    return at + 1
                depth -= 1
            byte = _ANTT_BYTE.match(text, at) if mode == gap and char == "b" else None
            if byte and (byte.end() == size or text[byte.end()] not in _AFTER_LITERAL):
                byte = None
            if mode == gap and char == "-" and after == "-":
                mode = line
            elif byte:
                mode = word
                at = byte.end() - 2
            elif char == "{" and after == "-":
                mode, comments = block, 0
                at += 1
            elif char == '"':
                mode = string
            elif char == "«":
                mode = escaped
            elif char in "⦃⦄" or char in _WORD_ENDS and not (char == "." and text[at + 1 : at + 3] == "b'"):
                mode = gap
            else:
                mode = word
        elif mode == block:
            if char == "{" and after == "-":
                comments += 1
                at += 1
            elif char == "-" and after == "}":
                if comments == 0:
                    mode = gap
                else:
                    comments -= 1
                at += 1
        elif char == "\n" or mode == string and char == '"' or mode == escaped and char == "»":
            mode = gap
        elif mode == string and char == "\\" and after != "\n":
            at += 1
        at += 1
    raise Unreadable("a clause's brace isn't closed")


_SPACES = re.compile(r'("(?:[^"\\\n]|\\.)*"|«[^»\n]*»)|  +')


def normal_clause(text):
    """A clause's text without comments. A line break, or indentation between lines, is kept."""
    inner = antt_without_comments(text[1:-1].replace("\r\n", "\n"))
    # Only plain spaces are dropped. AnTT refuses the other blank characters, so one must show.
    lines = [it.rstrip(" ") for it in inner.split("\n")]
    lines = [it for it in lines if it]
    if len(lines) <= 1:
        only = lines[0].strip(" ") if lines else ""
        return "{ " + _SPACES.sub(lambda it: it.group(1) or " ", only) + " }"
    indent = min(len(it) - len(it.lstrip(" ")) for it in lines)
    return "{\n" + "\n".join(it[indent:] for it in lines) + "\n}"


# --------------------------------------------------------------------------------------------------
# Rattle text: tokens and groups.

_PUNCTUATION = re.compile(
    "|".join(
        re.escape(it)
        for it in "<<= >>= ..= << >> <= >= == != && || :: -> => .. += -= *= /= %= &= |= ^=".split()
    )
    + r"|[-+*/%&|^<>=!()\[\]{},:;.?#@$~]"
)
_SPACE = re.compile(r"[ \t\r\n]+")
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUMBER = re.compile(r"[0-9][0-9_]*(?:\.(?![.A-Za-z0-9_])|(?:\.[0-9][0-9_]*)?(?:[eE][+-])?[A-Za-z0-9_]*)")
_RAW_STRING = re.compile(r'[bc]?r(#*)"')
_RAW_NAME = re.compile(r"r#[A-Za-z_][A-Za-z0-9_]*")
_STRING = re.compile(r'"(?:[^"\\]|\\.)*"', re.DOTALL)
_CHARACTER = re.compile(r"'(?:[^'\\]|\\.)*'", re.DOTALL)
_NOT_ASCII = re.compile(r"[^\x00-\x7f]+")
_RATTLE_FORBIDDEN = re.compile(
    "[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u061c\u200b-\u200f\u2028-\u202e\u2066-\u2069]|\r(?!\n)"
)

_CONTEXTUAL = {"always", "canceled", "panics_only_if", "spec", "total_if"}
_CLAUSE_WORDS = _CONTEXTUAL | {"requires", "ensures"}
# After one of these, a contextual word is a name and not the start of a clause. A clause can start
# after `,`, which ends a `where` predicate, after `!`, the never type, and after a bound's last `+`.
_NAME_FOLLOWS = set("-> :: : . & < = ( [ { ; && || == != - * / let mut struct enum trait impl type mod fn as return in".split())
# A `{ .. }` after one of these, in a header, is a level expression and not the body.
_BOUND_OPERATORS = {">=", "+", "-", "*", "=", "=="}


def _opens_antt(tokens):
    """Whether a `{` after these tokens holds AnTT text."""
    count = len(tokens)
    if not count:
        return False
    last = tokens[-1][1]

    def word(back):
        return tokens[-back][1] if count >= back else ""

    if last in ("requires", "ensures", "ghost"):
        return True
    if last == "!":
        return word(2) == "prove"
    if last in ("=", ":"):
        if word(3) == "ghost" and tokens[-2][0] == "id":
            return True
        return last == "=" and count >= 5 and tokens[-2][0] == "antt" and word(3) == ":" and word(5) == "ghost"
    if tokens[-1][0] == "str":
        return word(2) == "for"
    at = count - 1
    if tokens[at][0] == "id" and last not in _CLAUSE_WORDS:
        at -= 1
    if at >= 0 and tokens[at][1] == "*":
        at -= 1
    if at < 0:
        return False
    if tokens[at][1] in ("requires", "ensures"):
        return True
    if tokens[at][1] in _CONTEXTUAL:
        return at > 0 and tokens[at - 1][1] not in _NAME_FOLLOWS
    return False


def lex(text, has_clauses=True):
    """Tokens as (kind, text, start, end), without white space and comments."""
    bad = _RATTLE_FORBIDDEN.search(text)
    if bad:
        raise Unreadable("it has the character U+%04X" % ord(bad.group()[0]))
    tokens, at, size = [], 0, len(text)

    def add(kind, end):
        tokens.append((kind, text[at:end], at, end))
        return end

    while at < size:
        char = text[at]
        space = _SPACE.match(text, at)
        if space:
            at = space.end()
        elif text.startswith("//", at):
            end = text.find("\n", at)
            at = size if end < 0 else end
        elif text.startswith("/*", at):
            at = _nested_end(text, at, "/*", "*/")
        elif char in "bcr" and _RAW_STRING.match(text, at):
            opener = _RAW_STRING.match(text, at)
            end = text.find('"' + opener.group(1), opener.end())
            if end < 0:
                raise Unreadable("a raw string isn't closed")
            at = add("str", end + 1 + len(opener.group(1)))
        elif char == "r" and _RAW_NAME.match(text, at):
            at = add("id", _RAW_NAME.match(text, at).end())
        else:
            quote = at
            if char == "c" and text.startswith('"', at + 1):
                quote = at + 1
            elif char == "b" and text[at + 1 : at + 2] in ('"', "'"):
                is_lifetime = text[at + 1] == "'" and _WORD.match(text, at + 2) and text[at + 3 : at + 4] != "'"
                quote = at if is_lifetime else at + 1
            mark = text[quote]
            if mark in "\"'":
                if mark == '"' or text[quote + 1 : quote + 2] == "\\" or text[quote + 2 : quote + 3] == mark:
                    closed = (_STRING if mark == '"' else _CHARACTER).match(text, quote)
                    if not closed:
                        raise Unreadable("a quoted token isn't closed")
                    at = add("str", closed.end())
                else:
                    name = re.compile(r"[A-Za-z0-9_]+").match(text, quote + 1)
                    if not name:
                        raise Unreadable("a stray quote")
                    at = add("life", name.end())
            elif "0" <= char <= "9":
                at = add("num", _NUMBER.match(text, at).end())
            elif _WORD.match(text, at):
                at = add("id", _WORD.match(text, at).end())
            elif char > "\x7f":
                at = add("other", _NOT_ASCII.match(text, at).end())
            elif char == "{" and has_clauses and _opens_antt(tokens):
                at = add("antt", antt_clause_end(text, at))
            else:
                punctuation = _PUNCTUATION.match(text, at)
                at = add("punct" if punctuation else "other", punctuation.end() if punctuation else at + 1)
    return tokens


class Group:
    __slots__ = ("kind", "nodes", "start", "end")

    def __init__(self, kind, nodes, start, end):
        self.kind, self.nodes, self.start, self.end = kind, nodes, start, end


_PAIRS = {"(": ")", "[": "]", "{": "}"}


def group(tokens):
    stack, open_tokens = [[]], []
    for token in tokens:
        if token[0] == "punct" and token[1] in _PAIRS:
            open_tokens.append(token)
            stack.append([])
        elif token[0] == "punct" and token[1] in _PAIRS.values():
            if not open_tokens or _PAIRS[open_tokens[-1][1]] != token[1]:
                raise Unreadable("unbalanced brackets")
            opener = open_tokens.pop()
            nodes = stack.pop()
            stack[-1].append(Group(opener[1], nodes, opener[2], token[3]))
        else:
            stack[-1].append(token)
    if open_tokens:
        raise Unreadable("unbalanced brackets")
    return stack[0]


def walk(nodes):
    """Each token below these nodes, with the groups' brackets."""
    stack = [iter(nodes)]
    closers = []
    while stack:
        node = next(stack[-1], None)
        if node is None:
            stack.pop()
            if closers:
                yield ("punct", closers.pop())
        elif isinstance(node, Group):
            yield ("punct", node.kind)
            closers.append(_PAIRS[node.kind])
            stack.append(iter(node.nodes))
        else:
            yield node


def canonical(nodes):
    return " ".join(normal_clause(it[1]) if it[0] == "antt" else it[1] for it in walk(nodes))


# --------------------------------------------------------------------------------------------------
# Rattle items.


class Item:
    __slots__ = (
        "kind", "name", "text", "chain", "headers", "imports", "attributes", "clauses", "signature",
        "body", "is_const", "is_foreign", "is_outside_trait_impl",
    )

    def __init__(self, kind, name, text, **other):
        self.kind, self.name, self.text = kind, name, text
        self.chain, self.headers, self.imports = (), (), frozenset()
        self.attributes, self.clauses, self.signature, self.body = [], [], text, None
        self.is_const, self.is_foreign, self.is_outside_trait_impl = False, False, True
        for key, value in other.items():
            setattr(self, key, value)

    @property
    def key(self):
        return (self.chain, self.kind, self.name)

    def title(self):
        inside = "".join(it + " > " for it in self.chain)
        if self.kind == "inner":
            return inside + _attribute_text(self.name)
        if self.kind in ("block", "use", "ghost-use"):
            return inside + self.name
        return inside + "%s %s" % (self.kind, self.name)

    def words_of_attributes(self):
        return set(_WORD.findall(" ".join(self.attributes)))


def _attribute_text(canonical_text):
    return canonical_text.replace("# ! [ ", "#![").replace("# [ ", "#[").replace(" ]", "]")


_NOT_A_MACRO = set("if while match return in else break let mut ref move box as".split())
_NESTED_ITEMS = set("fn struct enum trait impl mod use static type extern macro_rules".split())
_CLAIM_WORDS = re.compile(r"\b(requires|ensures|panics_only_if|total_if)\b")


def is_plain_body(body, source):
    """A body with no contract word, attribute, macro or nested item. Only such a body isn't compared."""
    # The raw bytes, comments and all, so that no mistake of the lexer can drop a claim.
    if _CLAIM_WORDS.search(source, body.start, body.end):
        return False
    tokens = list(walk([body]))
    for index, token in enumerate(tokens):
        kind, word = token[0], token[1]
        before = tokens[index - 1] if index else ("punct", "")
        after = tokens[index + 1] if index + 1 < len(tokens) else ("punct", "")
        if kind == "antt":
            return False
        if kind == "id":
            if word == "ghost" or word in _NESTED_ITEMS or word == "const" and before[1] != "*":
                return False
            if word == "for" and after[0] == "str":
                return False
            if word in ("spec", "canceled", "always", "union") and (after[0] == "id" or after[1] in ("{", "*")):
                return False
        elif word == "#" and after[1] in ("[", "!"):
            return False
        elif word == "!" and before[0] == "id" and before[1] not in _NOT_A_MACRO:
            if after[1] in ("(", "[", "{") or after[0] in ("id", "antt"):
                return False
    return True


class _Cursor:
    def __init__(self, nodes):
        self.nodes, self.size = nodes, len(nodes)

    def word(self, at):
        if at >= self.size:
            return ""
        node = self.nodes[at]
        return node.kind if isinstance(node, Group) else node[1]

    def kind(self, at):
        if at >= self.size:
            return ""
        node = self.nodes[at]
        return "group" if isinstance(node, Group) else node[0]

    def is_braced(self, at):
        return self.kind(at) == "antt" or self.word(at) == "{" and self.kind(at) == "group"

    def clause_end(self, at):
        """Where the clause that starts at `at` ends, or None if none starts there."""
        word = self.word(at)
        if self.kind(at) != "id":
            return None
        if word == "ghost":
            is_one = self.kind(at + 1) == "id" and self.word(at + 2) == ":" and self.is_braced(at + 3)
            return at + 4 if is_one else None
        if word == "for":
            return at + 3 if self.kind(at + 1) == "str" and self.is_braced(at + 2) else None
        if word not in _CLAUSE_WORDS:
            return None
        if word in _CONTEXTUAL and at > 0 and self.kind(at - 1) != "group" and self.word(at - 1) in _NAME_FOLLOWS:
            return None
        end = at + 1
        if self.word(end) == "*":
            end += 1
        if self.kind(end) == "id":
            end += 1
        return end + 1 if self.is_braced(end) else None

    def is_clause_after_body(self, at):
        """Whether what follows a body is a clause, and not a `ghost` item."""
        end = self.clause_end(at)
        return end is not None and not (self.word(at) == "ghost" and self.word(end) in ("=", ";"))

    def is_body(self, at):
        """Whether the group at `at` can be the braces that end a header."""
        return self.word(at) == "{" and self.kind(at) == "group" and self.word(at - 1) not in _BOUND_OPERATORS

    def end_of_header(self, at):
        """The next `{ .. }` or `;` that isn't inside `< >`."""
        depth = 0
        for index in range(at, self.size):
            word = self.word(index)
            if self.kind(index) == "punct":
                if word in ("<", "<<"):
                    depth += len(word)
                elif word in (">", ">>", ">=", ">>="):
                    depth = max(0, depth - word.count(">"))
                elif word == ";" and depth == 0:
                    return index
            elif depth == 0 and self.is_body(index):
                return index
        raise Unreadable("an item has no end")

    def semicolon(self, at):
        for index in range(at, self.size):
            if self.kind(index) == "punct" and self.word(index) == ";":
                return index
        raise Unreadable("an item has no `;`")


def _raw(source, start, end):
    return "\n".join(it.rstrip() for it in source[start:end].split("\n"))


def _position(node, end=False):
    if isinstance(node, Group):
        return node.end if end else node.start
    return node[3 if end else 2]


def _fn_item(cursor, source, first, keyword, attributes, qualifiers):
    """The `fn` item whose keyword is at `keyword`, and where it ends."""
    if cursor.kind(keyword + 1) != "id":
        raise Unreadable("`fn` has no name")
    name, clauses, depth, at, body = cursor.word(keyword + 1), [], 0, keyword + 2, None
    first_clause = None
    while True:
        if at >= cursor.size:
            raise Unreadable("the function %s has no end" % name)
        end = cursor.clause_end(at) if depth == 0 else None
        word = cursor.word(at)
        if end is not None:
            first_clause = at if first_clause is None else first_clause
            clauses.append(canonical(cursor.nodes[at:end]))
            at = end
            continue
        if cursor.kind(at) == "punct":
            if word in ("<", "<<"):
                depth += len(word)
            elif word in (">", ">>", ">=", ">>="):
                depth = max(0, depth - word.count(">"))
            elif word == ";" and depth == 0:
                break
        elif depth == 0 and cursor.is_body(at):
            body = cursor.nodes[at]
            break
        at += 1
    end = at + 1
    # A `{ .. }` that another follows is a clause that the guard doesn't know, and not the body.
    if body is not None and (cursor.is_braced(end) or cursor.is_clause_after_body(end)):
        raise Unreadable("the function %s has a clause of an unknown kind" % name)
    head = canonical(cursor.nodes[first:at])
    is_const = "const" in qualifiers
    text, kept = head, None
    if body is None:
        text += " ;"
    elif is_const or not is_plain_body(body, source):
        kept = canonical([body])
        text += " " + kept
    signature = canonical(cursor.nodes[keyword : first_clause if first_clause is not None else at])
    item = Item(
        "fn", name, text, attributes=attributes, clauses=clauses, signature=signature, body=kept,
        is_const=is_const,
    )
    return item, end


def _parse_level(nodes, source, chain, headers, outer_imports, is_foreign, depth, out):
    if depth > 100:
        raise Unreadable("modules are nested too deeply")
    cursor, at = _Cursor(nodes), 0
    items, blocks = [], []
    while at < cursor.size:
        first, attributes = at, []
        if cursor.word(at) == "#" and cursor.word(at + 1) == "!" and cursor.word(at + 2) == "[":
            text = canonical(nodes[at : at + 3])
            items.append(Item("inner", text, text, attributes=[text]))
            at += 3
            continue
        while cursor.word(at) == "#":
            # An inner attribute after an outer one is an error to the compiler, and read all the same.
            width = 3 if cursor.word(at + 1) == "!" else 2
            if cursor.word(at + width - 1) != "[":
                break
            attributes.append(canonical(nodes[at : at + width]))
            at += width
        if cursor.word(at) == "pub":
            at += 2 if cursor.word(at + 1) == "(" else 1
        qualifiers = []
        while True:
            word, after = cursor.word(at), cursor.word(at + 1)
            if word == "const" and after in ("fn", "unsafe", "async", "extern", "asm"):
                pass
            elif word in ("unsafe", "async", "asm", "safe", "default", "final", "auto") and cursor.kind(at + 1) == "id":
                pass
            elif word == "extern" and cursor.kind(at + 1) == "str" and cursor.word(at + 2) == "fn":
                at += 1
            else:
                break
            qualifiers.append(word)
            at += 1
        keyword, is_name = cursor.word(at), cursor.kind(at + 1) == "id"

        def plain(kind, name, end):
            items.append(Item(kind, name, canonical(nodes[first:end]), attributes=attributes))
            return end

        if keyword == "fn":
            item, at = _fn_item(cursor, source, first, at, attributes, qualifiers)
            items.append(item)
        elif keyword in ("struct", "enum") or keyword == "union" and is_name:
            end = cursor.end_of_header(at)
            at = plain(keyword, cursor.word(at + 1), end + 1)
        elif keyword == "extern" and cursor.word(at + 1) == "crate":
            at = plain("use", canonical(nodes[first : cursor.semicolon(at) + 1]), cursor.semicolon(at) + 1)
        elif keyword in ("trait", "impl", "mod", "extern"):
            end = cursor.end_of_header(at)
            identity = canonical(nodes[at - len(qualifiers) : end])
            if cursor.word(end) == ";":
                at = plain(keyword, cursor.word(at + 1) if keyword != "impl" else identity, end + 1)
                continue
            header = canonical(nodes[first:end])
            block = Item(
                "mod" if keyword == "mod" else "block", identity, header, attributes=attributes,
                is_outside_trait_impl=not (keyword == "impl" and _is_trait_impl(identity)),
            )
            items.append(block)
            blocks.append((block, nodes[end].nodes, keyword == "extern"))
            at = end + 1
        elif keyword == "use":
            end = cursor.semicolon(at) + 1
            at = plain("use", canonical(nodes[first:end]), end)
        elif keyword in ("const", "static", "type"):
            end = cursor.semicolon(at) + 1
            name_at = at + 2 if cursor.word(at + 1) == "mut" else at + 1
            at = plain(keyword, cursor.word(name_at), end)
        elif keyword == "ghost" and cursor.is_braced(at + 1):
            end = cursor.semicolon(at) + 1
            at = plain("ghost-use", canonical(nodes[first:end]), end)
        elif keyword == "ghost" and is_name:
            end = cursor.semicolon(at) + 1
            at = plain("ghost", cursor.word(at + 1), end)
        elif cursor.kind(at) == "id":
            last = at
            while cursor.word(last + 1) == "::" and cursor.kind(last + 2) == "id":
                last += 2
            if cursor.word(last + 1) != "!":
                raise Unreadable("an item starts with `%s`" % keyword)
            body = last + 2
            name = cursor.word(body) if cursor.kind(body) == "id" else ""
            body += 1 if name else 0
            if cursor.kind(body) not in ("group", "antt"):
                raise Unreadable("a macro has no body")
            end = body + 1
            if cursor.word(end) == ";":
                end += 1
            kind = "macro_rules" if keyword == "macro_rules" else "macro"
            # A macro reads its tokens as they are, so it is compared byte for byte.
            text = _raw(source, _position(nodes[first]), _position(nodes[end - 1], end=True))
            items.append(Item(kind, name or keyword, text, attributes=attributes))
            at = end
        else:
            raise Unreadable("an item starts with `%s`" % (keyword or "nothing"))

    imports = outer_imports | frozenset(it.text for it in items if it.kind in ("use", "ghost-use"))
    for item in items:
        item.chain, item.headers, item.imports = chain, headers, imports
        item.is_foreign = is_foreign
        out.append(item)
    for block, children, is_extern in blocks:
        identity = block.name if block.kind == "block" else "mod " + block.name.split()[-1]
        block.name = identity
        _parse_level(
            children, source, chain + (identity,), headers + (block.text,), imports,
            is_foreign or is_extern, depth + 1, out,
        )


def _is_trait_impl(identity):
    words = identity.split()
    return any(word == "for" and after != "<" for word, after in zip(words, words[1:]))


_RATTLE_DIALECT = re.compile(r"#!\[\s*dialect\s*\(\s*Rattle\s*\)")


_TRIVIA = re.compile(r"(?:\s|//[^\n]*|/\*.*?\*/)*", re.DOTALL)


def parse_rattle(path, text):
    """The items of a source file, in order."""
    text = text.removeprefix("\ufeff")
    if text.startswith("#!") and not text.startswith("[", _TRIVIA.match(text, 2).end()):
        # A `#!` line that isn't an attribute is for the shell.
        text = "//" + text
    has_clauses = not path.endswith(".rs") or bool(_RATTLE_DIALECT.search(text))
    items = []
    _parse_level(group(lex(text, has_clauses)), text, (), (), frozenset(), False, 0, items)
    return items


# --------------------------------------------------------------------------------------------------
# AnTT definitions.

_ANTT_WORD = re.compile(r'"(?:[^"\\\n]|\\.)*"|[(){}⦃⦄]|[^\s(){}⦃⦄;,.@"]+')
_ANTT_MODIFIERS = ("unfoldable", "abbrev", "pub", "sealed", "noncomputable")
_AXIOM = re.compile(r'(?<![^\s(){}⦃⦄;,.@])(?:axiom|symbol)(?![^\s(){}⦃⦄;,.@])')


class Definition:
    __slots__ = ("chain", "kind", "name", "lines")

    def __init__(self, chain, kind, name, lines):
        self.chain, self.kind, self.name, self.lines = chain, kind, name, list(lines)

    @property
    def key(self):
        return (self.chain, self.kind, self.name)

    @property
    def text(self):
        return "\n".join(self.lines)

    def title(self):
        if self.kind == "import":
            return self.name
        return "%s%s %s" % ("".join(it + " > " for it in self.chain), self.kind, self.name)


def antt_code(text):
    """A file's lines, without comments, trailing space and empty lines."""
    bad = _ANTT_FORBIDDEN.search(text)
    if bad:
        raise Unreadable("it has the character U+%04X" % ord(bad.group()))
    lines = (it.rstrip() for it in antt_without_comments(text).split("\n"))
    return [it for it in lines if it]


def _blocks(lines):
    start = 0
    for at in range(1, len(lines) + 1):
        if at == len(lines) or not lines[at].startswith(" "):
            yield lines[start:at]
            start = at


def _has_type(block):
    """Whether a `:` stands before any `=`, outside brackets."""
    depth = 0
    for line in block:
        for found in _ANTT_WORD.finditer(line):
            word = found.group()
            if word in ("(", "{", "⦃"):
                depth += 1
            elif word in (")", "}", "⦄"):
                depth -= 1
            elif depth == 0 and word == ":":
                return True
            elif depth == 0 and word == "=":
                return False
    return False


def _definitions(lines, chain, out, depth=0):
    if depth > 100:
        raise Unreadable("modules are nested too deeply")
    signature = None
    for block in _blocks(lines):
        words = []
        for found in _ANTT_WORD.finditer(block[0]):
            words.append(found.group())
            if len(words) == 8:
                break
        modifiers = []
        while words and words[0] in _ANTT_MODIFIERS + ("instance", "axiom", "symbol"):
            modifiers.append(words.pop(0))
        head = words[0] if words else (modifiers[-1] if modifiers else block[0])
        name = words[1] if len(words) > 1 else head

        def add(kind, name, lines=block):
            out.append(Definition(chain, kind, name, lines))

        if head in ("from", "use", "open"):
            add("import", " ".join(" ".join(block).split()))
        elif head == "mod":
            opens = next((i for i, it in enumerate(block) if it.split()[-1] == "where"), None)
            header = block if opens is None else block[: opens + 1]
            add("mod", name, header)
            body = block[len(header) :]
            if body:
                indent = min(len(it) - len(it.lstrip(" ")) for it in body)
                inside = chain + ("mod " + name,)
                _definitions([it[indent:] for it in body], inside, out, depth + 1)
        elif head in ("infix", "infixl", "infixr"):
            add("fixity", " ".join(block))
        elif head in ("data", "record", "ruleset"):
            add(head, name)
        elif head == "mutual":
            add("mutual", "block")
        else:
            is_marked = [it for it in modifiers if it in ("axiom", "symbol", "instance")]
            if is_marked:
                add(is_marked[0], head)
            elif _has_type(block):
                add("def", head)
                signature = out[-1]
                continue
            elif signature is not None:
                # A clause belongs to the signature above it.
                signature.lines.extend(block)
                continue
            else:
                add("def", head)
        signature = None


def parse_antt(text):
    out = []
    _definitions(antt_code(text), (), out)
    return out


def axiom_blocks(text):
    lines = antt_code(text)
    return ["\n".join(it) for it in _blocks(lines) if any(_AXIOM.search(_ANTT_STRING.sub('""', line)) for line in it)]


def imported_names(definition):
    words = definition.name.split()
    if "use" not in words:
        return set()
    after = " ".join(words[words.index("use") + 1 :])
    if "from" in words[: words.index("use")]:
        return {it.split()[-1] for it in after.split(",") if it.split()}
    return {after.split()[-1].split(".")[-1]} if after else set()


# --------------------------------------------------------------------------------------------------
# BUILD files.

# Attributes that say what is proved, or with what. A new rule that has one needs an acknowledgement.
SWITCH_ATTRIBUTES = {
    "proved", "unproved", "unproved_tests", "axioms", "logic", "sliced", "weak_contracts",
    "proves_on_build", "needs_type_depth", "processor", "**", "*",
}


class Statement:
    __slots__ = ("key", "function", "attributes", "node")

    def __init__(self, key, function, attributes, node):
        self.key, self.function, self.attributes, self.node = key, function, attributes, node


def _dump(value):
    """What `ast.dump` is for, in the same words from each version of Python, since they are hashed: that function
    leaves out other fields in 3.13 and 3.15 than before. A field that is empty is left out here, and so is `ctx`,
    which follows from where the expression is."""
    if isinstance(value, ast.Constant):
        return "Constant(%s)" % ascii(value.value)
    if isinstance(value, ast.AST):
        fields = [(name, getattr(value, name, None)) for name in value._fields if name != "ctx"]
        given = ["%s=%s" % (name, _dump(it)) for name, it in fields if it is not None and it != []]
        return "%s(%s)" % (type(value).__name__, ", ".join(given))
    if isinstance(value, list):
        return "[%s]" % ", ".join(map(_dump, value))
    return ascii(value)


def parse_build(text):
    try:
        module = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
        raise Unreadable("it doesn't parse: %s" % type(error).__name__)
    statements = []
    for node in module.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue
        call = node.value if isinstance(node, ast.Expr) else None
        function = call.func.id if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) else None
        attributes, name = {}, None
        if function:
            for keyword in call.keywords:
                attributes[keyword.arg or "**"] = keyword.value
                if keyword.arg == "name" and isinstance(keyword.value, ast.Constant):
                    name = keyword.value.value
            if call.args:
                attributes["*"] = ast.Tuple(elts=call.args, ctx=ast.Load())
        if function == "load":
            key = ("load", _dump(node))
        elif function and name is not None:
            key = ("rule", function, str(name))
        else:
            key = ("statement", _dump(node))
        statements.append(Statement(key, function, attributes, node))
    return statements


def _strings(node, in_glob=False):
    """Each string of an expression, with whether a `glob` has it."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.value, in_glob
        return
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "glob":
        in_glob = True
        node = ast.Tuple(elts=node.args[:1] + [it.value for it in node.keywords if it.arg == "include"], ctx=ast.Load())
    for child in ast.iter_child_nodes(node):
        yield from _strings(child, in_glob)


def _glob_pattern(pattern):
    out = []
    for part in re.split(r"(\*\*/|\*\*|\*)", pattern):
        out.append({"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*"}.get(part, re.escape(part)))
    return re.compile("".join(out) + r"\Z")


# --------------------------------------------------------------------------------------------------
# git.


class Repo:
    def __init__(self, folder):
        self.env = dict(os.environ, GIT_NO_REPLACE_OBJECTS="1", GIT_LITERAL_PATHSPECS="1")
        self.root = folder
        self.root = self.git("rev-parse", "--show-toplevel").decode().rstrip("\n")
        self._batch = None
        self._trees = {}

    def git(self, *arguments, env=None, check=True):
        done = subprocess.run(
            ["git"] + list(arguments), cwd=self.root, env=env or self.env, capture_output=True
        )
        if check and done.returncode != 0:
            message = done.stderr.decode("utf-8", "replace").strip()
            raise GuardError("git %s failed: %s" % (" ".join(arguments[:2]), message))
        return done.stdout

    def commit(self, ref):
        out = self.git("rev-parse", "--verify", "--quiet", "--end-of-options", ref + "^{commit}", check=False)
        if not out:
            raise GuardError("there is no commit `%s`; fetch it, or give another with --base" % ref)
        return out.decode().strip()

    def merge_bases(self, *commits):
        out = self.git("merge-base", "--all", *commits, check=False).decode().split()
        if not out:
            raise GuardError("the two have no merge base; fetch the full history")
        return out

    def is_shallow(self):
        return self.git("rev-parse", "--is-shallow-repository").strip() == b"true"

    def tree(self, rev):
        """Each path of a tree, with its mode and its object."""
        if rev not in self._trees:
            entries = {}
            for record in self.git("ls-tree", "-r", "-z", "--full-tree", rev).split(b"\0"):
                if record:
                    meta, path = record.split(b"\t", 1)
                    mode, _, oid = meta.decode().split(" ")
                    entries[path.decode("utf-8", "surrogateescape")] = (mode, oid)
            self._trees[rev] = entries
        return self._trees[rev]

    def blob(self, oid):
        if self._batch is None:
            self._batch = subprocess.Popen(
                ["git", "cat-file", "--batch"], cwd=self.root, env=self.env,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            )
        self._batch.stdin.write(oid.encode() + b"\n")
        self._batch.stdin.flush()
        header = self._batch.stdout.readline().split()
        if len(header) != 3:
            raise GuardError("git has no object %s" % oid)
        data = self._batch.stdout.read(int(header[2]) + 1)
        return data[:-1]

    def close(self):
        if self._batch is not None:
            self._batch.stdin.close()
            self._batch.stdout.close()
            self._batch.wait()

    def work_tree(self):
        """A tree of what the work tree holds, untracked files too, made with a copy of the index."""
        with tempfile.TemporaryDirectory() as folder:
            index = os.path.join(folder, "index")
            current = os.path.join(self.root, self.git("rev-parse", "--git-path", "index").decode().rstrip("\n"))
            if os.path.exists(current):
                shutil.copy2(current, index)
            env = dict(self.env, GIT_INDEX_FILE=index)
            self.git("add", "-A", env=env)
            return self.git("write-tree", env=env).decode().strip()


# --------------------------------------------------------------------------------------------------
# What a path is.

_SWITCH_NAMES = {
    ".bazelrc", ".bazelversion", ".bazelignore", ".bazeliskrc", "MODULE.bazel", "MODULE.bazel.lock",
    "REPO.bazel", "WORKSPACE", "WORKSPACE.bazel", "WORKSPACE.bzlmod", "antt-project.json",
    ".gitattributes", ".gitmodules", "bootstrap.sh",
}
_SWITCH_SUFFIXES = (".bzl", ".scl", ".bazelrc", ".BUILD.bazel", ".MODULE.bazel", ".patch")
_SWITCH_FOLDERS = (GUARD_FOLDER, ".github/", ".claude/", "rattle/bazel/", "rattle/build/")
_NOT_RATTLE = ("antt", "x86-model")
# The checker's own test inputs. Only a new axiom counts in them, unless a BUILD file takes them.
_ANTT_TEST_INPUTS = re.compile(r"antt/(fixtures|bench|docs|crates/[^/]+/tests)/")
_STRICTNESS = ["switch", "build", "rust", "spec", "opaque", "proof"]


def kind_of_path(path):
    """What a path is by its name alone: switch, build, rust, spec, proof, opaque or None."""
    parts = path.split("/")
    name, folders = parts[-1], parts[:-1]
    is_test_project = name == "antt-project.json" and _ANTT_TEST_INPUTS.match(path)
    if path.startswith(_SWITCH_FOLDERS) or name.endswith(_SWITCH_SUFFIXES) or name in _SWITCH_NAMES and not is_test_project:
        return "switch"
    if parts[-2:] == ["tools", "bazel"]:
        return "switch"
    if name in ("BUILD", "BUILD.bazel"):
        return "build"
    if name.endswith(".rt") or name.endswith(".rs") and parts[0] not in _NOT_RATTLE:
        return "rust"
    if name.endswith(".antt"):
        first = next((it for it in folders if it in ("specs", "lemmas", "proofs")), None)
        if first == "proofs" or first is None and _ANTT_TEST_INPUTS.match(path):
            return "proof"
        return "spec"
    if path.startswith("rattle/bootstrap/"):
        return "switch"
    if "src" in folders and parts[0] not in _NOT_RATTLE:
        return "opaque"
    return None


def _strictest(*kinds):
    found = [it for it in kinds if it]
    return min(found, key=_STRICTNESS.index) if found else None


def _ancestors(path):
    folder = posixpath.dirname(path)
    while True:
        yield folder
        if not folder:
            return
        folder = posixpath.dirname(folder)


def _join(folder, path):
    return posixpath.normpath(posixpath.join(folder, path)) if folder else posixpath.normpath(path)


class Side:
    """One of the two trees."""

    def __init__(self, repo, rev):
        self.repo, self.files = repo, repo.tree(rev)
        self._parsed = {}

    def data(self, path):
        return self.repo.blob(self.files[path][1])

    def text(self, path):
        try:
            return self.data(path).decode("utf-8")
        except UnicodeDecodeError:
            raise Unreadable("it isn't UTF-8")

    def parsed(self, path, parser):
        """The result of `parser`, or the reason that there is none."""
        key = (path, parser)
        if key not in self._parsed:
            try:
                text = self.text(path)
                self._parsed[key] = parser(path, text)
            except Unreadable as error:
                self._parsed[key] = error
            except Exception as error:  # A fault of the guard must not hide a change.
                self._parsed[key] = Unreadable("the guard failed on it: %s" % type(error).__name__)
        result = self._parsed[key]
        if isinstance(result, Unreadable):
            raise result
        return result

    def package(self, path):
        for folder in _ancestors(path):
            for name in ("BUILD.bazel", "BUILD"):
                if _join(folder, name) in self.files:
                    return folder
        return None

    def build(self, folder):
        for name in ("BUILD.bazel", "BUILD"):
            path = _join(folder, name)
            if path in self.files:
                try:
                    return self.parsed(path, _parse_build_file)
                except Unreadable:
                    return []
        return []


def _parse_build_file(path, text):
    return parse_build(text)


def _parse_antt_file(path, text):
    return parse_antt(text)


def _axioms_of_file(path, text):
    return axiom_blocks(text)


def references(sides, paths):
    """What BUILD files, links and .bazelrc files make of the paths, beyond what their names say."""
    found = collections.defaultdict(list)
    wanted = set(paths)
    below = collections.defaultdict(list)
    for path in wanted:
        for folder in _ancestors(path):
            below[folder].append(path)
    for side in sides:
        for package in list(below):
            prefix = package + "/" if package else ""
            for statement in side.build(package):
                function = statement.function or ""
                for attribute, value in statement.attributes.items():
                    if attribute == "specs" or attribute == "srcs" and function.startswith("antt"):
                        kind = "spec"
                    elif attribute == "root":
                        kind = "rust"
                    elif function == "genrule" and attribute in ("srcs", "tools"):
                        kind = "switch"
                    elif attribute == "srcs" and function.startswith("rattle"):
                        kind = "opaque"
                    else:
                        continue
                    for string, in_glob in _strings(value):
                        string = string[1:] if string.startswith(":") else string
                        if in_glob:
                            pattern = _glob_pattern(string)
                            for path in below[package]:
                                if pattern.match(path[len(prefix) :]):
                                    found[path].append(kind)
                        elif string.startswith("//"):
                            label = "rattle/" + string[2:].replace(":", "/")
                            if label in wanted:
                                found[label].append(kind)
                        elif _join(package, string) in wanted:
                            found[_join(package, string)].append(kind)

        for path, (mode, oid) in side.files.items():
            if mode == "120000":
                target = side.repo.blob(oid).decode("utf-8", "surrogateescape")
                target = _join(posixpath.dirname(path), target)
                if target in wanted:
                    kind = kind_of_path(path)
                    if kind is None and posixpath.basename(path) in ("specs", "lemmas", "src"):
                        kind = "opaque" if posixpath.basename(path) == "src" else "spec"
                    found[target].append(kind)
                # A linked folder: its files are also reached by the link's path.
                for other in below.get(target, ()):
                    found[other].append(kind_of_path(path + other[len(target) :]))
            elif path.endswith(".bazelrc"):
                for line in side.data(path).decode("utf-8", "replace").splitlines():
                    words = line.split()
                    if len(words) == 2 and words[0] in ("import", "try-import"):
                        target = words[1].replace("%workspace%", posixpath.dirname(path) or ".")
                        found[_join("", target)].append("switch")
    return found


# --------------------------------------------------------------------------------------------------
# Findings.


def _digest(value):
    return hashlib.sha256(value.encode("utf-8", "surrogateescape")).hexdigest()


class Finding:
    def __init__(self, ack, path, what, old="", new="", details=(), also=None):
        self.ack, self.path, self.what = ack, path, what
        self.old, self.new = _digest(old) if old else "", _digest(new) if new else ""
        self.details, self.also = list(details), also

    def record(self):
        return [self.path, self.what, self.old, self.new]


def change_hash(findings):
    """The hash of the exact list of changes that need an acknowledgement."""
    records = sorted(it.record() for it in findings if it.ack)
    return hashlib.sha256(json.dumps(records).encode()).hexdigest()[:16]


def _lines(sign, text, most=8):
    lines = text.split("\n")
    out = ["%s %s" % (sign, it) for it in lines[:most]]
    if len(lines) > most:
        out.append("%s ... %d more lines" % (sign, len(lines) - most))
    return out


def _difference(old, new):
    """The lines that tell two texts of a changed item apart."""
    old_lines, new_lines = old.split("\n"), new.split("\n")
    if len(old_lines) == 1 and len(new_lines) == 1:
        start = 0
        while start < min(len(old), len(new)) and old[start] == new[start]:
            start += 1
        start = max(0, start - 60)
        return ["- " + ("..." if start else "") + old[start:], "+ " + ("..." if start else "") + new[start:]]
    removed = [it for it in old_lines if it not in new_lines]
    added = [it for it in new_lines if it not in old_lines]
    return _lines("-", "\n".join(removed)) + _lines("+", "\n".join(added))


def _describe_change(old, new):
    """What a changed item's finding says, and the lines below it."""
    parts, details = [], []
    for attribute in sorted(set(old.attributes) | set(new.attributes)):
        if (attribute in old.attributes) != (attribute in new.attributes):
            word = _attribute_text(attribute)
            parts.append("%s %s" % (word, "removed" if attribute in old.attributes else "added"))
    before, after = collections.Counter(old.clauses), collections.Counter(new.clauses)
    for counter, sign, done in ((before - after, "-", "removed"), (after - before, "+", "added")):
        for clause in counter.elements():
            parts.append("%s %s" % (clause.split()[0], done))
            details += _lines(sign, clause)
    if old.kind == "fn":
        if old.signature != new.signature:
            parts.append("signature changed")
            details += _difference(old.signature, new.signature)
        if old.body != new.body:
            parts.append("body changed, which has a contract word, macro, attribute or item, or is `const`")
    if not parts:
        parts.append("changed")
        details += _difference(old.text, new.text)
    return ", ".join(dict.fromkeys(parts)), details


def _pair(old, new):
    """Splits two lists of one name's items into removed ones, added ones, and whether only the order changed."""
    common = collections.Counter(it.text for it in old) & collections.Counter(it.text for it in new)

    def rest(items):
        left, out = collections.Counter(common), []
        for item in items:
            if left[item.text]:
                left[item.text] -= 1
            else:
                out.append(item)
        return out

    removed, added = rest(old), rest(new)
    reordered = not removed and not added and [it.text for it in old] != [it.text for it in new]
    return removed, added, reordered


def _by_key(items):
    out = collections.OrderedDict()
    for item in items:
        out.setdefault(item.key, []).append(item)
    return out


# Attributes that make the compiler assume something of a function, or say less of it.
_ASSUMED = {"partial", "unconfined", "intrinsic", "system_call", "lang", "defines", "link_name", "global_allocator", "rust_path"}


def _new_item_needs_ack(item, is_new_file):
    if item.is_foreign or item.words_of_attributes() & _ASSUMED:
        return True
    is_loose_block = item.kind == "block" and (
        not item.is_outside_trait_impl or item.name.split()[0] != "impl"
    )
    if is_new_file:
        # A new file's items can't change what another file says, but for these.
        if item.kind in ("macro", "macro_rules"):
            return True
        return item.kind == "block" and (not item.is_outside_trait_impl or item.name.split()[0] in ("unsafe", "extern"))
    if item.kind == "fn":
        # A new `const fn` can shadow one that a constant calls.
        return item.is_const
    if item.kind == "mod":
        return bool(item.attributes)
    if item.kind == "block":
        return is_loose_block or bool(item.attributes)
    return True


_ROOTS = ("src/lib.rt", "src/lib.rs", "src/main.rt", "src/main.rs")


class Contexts:
    """What surrounds a function, which gives its text its meaning."""

    def __init__(self, side):
        self.side = side

    def roots(self, package):
        roots = [_join(package, it) for it in _ROOTS]
        for statement in self.side.build(package):
            if "root" in statement.attributes:
                roots += [_join(package, string) for string, _ in _strings(statement.attributes["root"])]
        return [it for it in roots if it in self.side.files]

    def items(self, path):
        try:
            return self.side.parsed(path, parse_rattle)
        except Unreadable:
            return []

    def chain(self, path, package, depth=0):
        """The crate's root, and the `mod` lines that lead from it to a file, with their files' inner
        attributes. A package may have two crates, such as a library and a binary."""
        roots = self.roots(package)
        if path in roots:
            return (path,)
        folder, name = posixpath.split(path)
        name = name.rsplit(".", 1)[0]
        if name == "mod":
            folder, name = posixpath.split(folder)
        inline = []
        while depth < 50:
            candidates = [folder + ".rt", folder + ".rs", _join(folder, "mod.rs")]
            candidates += [it for it in roots if posixpath.dirname(it) == folder]
            for parent in candidates:
                if parent == path or parent not in self.side.files:
                    continue
                items = self.items(parent)
                # Without the module's name, so that two declarations alike in all else are equal.
                declarations = tuple(
                    (re.sub(r"\bmod %s\b" % re.escape(name), "mod", it.text), it.headers)
                    for it in items
                    if it.kind == "mod" and it.name.split()[-1:] == [name] and list(it.chain) == ["mod " + i for i in inline]
                )
                if declarations:
                    inner = tuple(it.text for it in items if it.kind == "inner")
                    return self.chain(parent, package, depth + 1) + ((declarations, inner),)
            if not folder or folder == package:
                break
            inline.insert(0, posixpath.basename(folder))
            folder = posixpath.dirname(folder)
            depth += 1
        return (("unlinked", path),)

    def of(self, path, item):
        """Named parts, so that a move can say which of them differs."""
        package = self.side.package(path)
        items = self.items(path)
        dialect = (posixpath.splitext(path)[1], tuple(it.text for it in items if it.kind == "inner"))
        chain = self.chain(path, package) if package is not None else (("unlinked", path),)
        has_unproved = any(
            {"unproved", "unproved_tests"} & set(it.attributes) for it in self.side.build(package or "")
        )
        below = path[len(package) :] if package else path
        # What the file's own items make of the names that the function and its blocks use.
        # An import's path may start at a module of the file, so its words count too.
        words = set(_WORD.findall(" ".join((item.text, *item.headers, *item.imports))))
        # A path through a child module or `super` means another thing from another place.
        relative = any("self ::" in it or "super ::" in it for it in (item.text, *item.imports)) or any(
            it.kind == "mod" and it.chain == item.chain and it.name.split()[-1] in words for it in items
        )
        namesakes = sorted(
            (it.headers[len(item.headers) :], it.text)
            for it in items
            if it is not item
            and it.chain[: len(item.chain)] == item.chain
            and it.kind not in ("use", "ghost-use", "inner", "block")
            and it.name.split()[-1] in words
        )
        return {
            "crate": package,
            "dialect or inner attributes": dialect,
            "`mod` lines": chain,
            "enclosing blocks": item.headers,
            "imports": sorted(item.imports),
            "names' meanings": namesakes,
            "place under `unproved`, `super` or a child module": below if has_unproved or relative else None,
        }


def compare_rattle(old, new, changed, unreadable):
    """Findings for all source files at once, so that a moved function is found."""
    findings, removed_fns, added_fns = [], [], []
    for path in changed:
        sides = []
        try:
            for side in (old, new):
                sides.append(side.parsed(path, parse_rattle) if path in side.files else [])
        except Unreadable as error:
            unreadable(path, str(error))
            continue
        before, after = _by_key(sides[0]), _by_key(sides[1])
        is_new_file = path not in old.files
        for key in list(before) + [it for it in after if it not in before]:
            removed, added, reordered = _pair(before.get(key, []), after.get(key, []))
            if reordered:
                items = after[key]
                findings.append(Finding(True, path, items[0].title() + ": reordered", "\0".join(it.text for it in before[key]), "\0".join(it.text for it in items)))
            for was, now in zip(removed, added):
                what, details = _describe_change(was, now)
                findings.append(Finding(True, path, "%s: %s" % (now.title(), what), was.text, now.text, details))
            count = min(len(removed), len(added))
            for item in removed[count:]:
                if item.kind == "fn":
                    removed_fns.append((path, item))
                else:
                    findings.append(Finding(True, path, item.title() + ": removed", item.text, "", _lines("-", item.text, 4)))
            for item in added[count:]:
                if item.kind == "fn":
                    added_fns.append((path, item, is_new_file))
                else:
                    ack = _new_item_needs_ack(item, is_new_file)
                    findings.append(Finding(ack, path, item.title() + ": new", "", item.text, _lines("+", item.text, 4) if ack else ()))

    old_contexts, new_contexts = Contexts(old), Contexts(new)
    waiting = collections.defaultdict(list)
    for entry in added_fns:
        waiting[entry[1].text].append(entry)
    for path, item in removed_fns:
        candidates = waiting.get(item.text)
        if not candidates:
            findings.append(Finding(True, path, item.title() + ": removed", item.text, "", _lines("-", item.text, 4)))
            continue
        context = old_contexts.of(path, item)
        best, differs, now = 0, None, None
        for index, (there, other, _) in enumerate(candidates):
            surroundings = new_contexts.of(there, other)
            unlike = [name for name in context if context[name] != surroundings[name]]
            if differs is None or len(unlike) < len(differs):
                best, differs, now = index, unlike, surroundings
        there, other, _ = candidates.pop(best)
        ack = bool(differs) or bool(other.words_of_attributes() & {"unconfined"} and there != path)
        what = "%s: moved from %s" % (other.title(), path)
        if differs:
            what += ", and its %s differ" % " and ".join(differs)
        records = [it.text + "\0" + repr(sorted(where.items())) for it, where in ((item, context), (other, now))]
        findings.append(Finding(ack, there, what, records[0] + path, records[1] + there, also=path))
    for entries in waiting.values():
        for path, item, is_new_file in entries:
            ack = _new_item_needs_ack(item, is_new_file)
            label = item.title() + ": new function"
            details = [line for clause in item.clauses for line in _lines("+", clause)]
            findings.append(Finding(ack, path, label, "", item.text, details))
    return findings


# A new definition with such a name, or in such a file, is found by the compiler with no other change.
_FOUND_BY_NAME = re.compile(r"main-lock_limit|allowances|.+-(fields|map_values|exit_level|is_parametric)")
_FOUND_BY_PATH = re.compile(r"(^|/)(Impls|Allows)(\.antt$|/)")


def _takes_over(item, used):
    """Whether a new definition can change what unchanged text means. A declaration may not hide what a
    `use` line brought, but it may hide one of the prelude's names."""
    parts = [it for it in item.name.split("\u25cc") if it]
    is_operator = "\u25cc" in item.name or not re.search("[A-Za-z]", item.name)
    return is_operator or any(it in used for it in parts)


def compare_spec(path, old, new):
    before = old.parsed(path, _parse_antt_file) if path in old.files else []
    after = new.parsed(path, _parse_antt_file) if path in new.files else []
    findings = []
    was, now = _by_key(before), _by_key(after)
    is_new_file = path not in old.files
    imports = collections.defaultdict(set)
    used = set()
    for item in after:
        if item.kind == "import":
            imports[item.chain] |= imported_names(item)
        elif item.key in was:
            used.update(_ANTT_WORD.findall(item.text))

    for key in list(was) + [it for it in now if it not in was]:
        removed, added, reordered = _pair(was.get(key, []), now.get(key, []))
        if reordered:
            findings.append(Finding(True, path, now[key][0].title() + ": reordered", "\0".join(it.text for it in was[key]), "\0".join(it.text for it in now[key])))
        for one, other in zip(removed, added):
            findings.append(Finding(True, path, other.title() + ": changed", one.text, other.text, _difference(one.text, other.text)))
        count = min(len(removed), len(added))
        for item in removed[count:]:
            findings.append(Finding(True, path, item.title() + ": removed", item.text, "", _lines("-", item.text, 4)))
        for item in added[count:]:
            shadows = any(item.name in imports[item.chain[:depth]] for depth in range(len(item.chain) + 1))
            ack = (
                item.kind in ("instance", "axiom", "symbol", "fixity", "mutual")
                or bool(_FOUND_BY_NAME.fullmatch(item.name))
                or bool(_FOUND_BY_PATH.search(path))
                or item.kind == "import" and not is_new_file
                or item.kind != "import" and (shadows or _takes_over(item, used))
                or bool(_AXIOM.search(item.text))
            )
            what = item.title() + (": new import" if item.kind == "import" else ": new")
            findings.append(Finding(ack, path, what, "", item.text, _lines("+", item.text, 4) if ack else ()))

    order = [it for it in dict.fromkeys(i.key for i in before) if it in now]
    if order != [it for it in dict.fromkeys(i.key for i in after) if it in was]:
        findings.append(Finding(True, path, "its definitions are in another order", repr(order), "\0".join(it.text for it in after)))
    return findings


def compare_proof(path, old, new):
    before = old.parsed(path, _axioms_of_file) if path in old.files else []
    after = new.parsed(path, _axioms_of_file) if path in new.files else []
    added = collections.Counter(after) - collections.Counter(before)
    return [Finding(True, path, "a new or changed axiom", "", block, _lines("+", block)) for block in added.elements()]


_BUILD_BUILTINS = set(
    "Label alias config_setting depset dict enumerate exports_files filegroup genrule glob len licenses list max min"
    " native package package_group range repr select sorted str struct subpackages zip".split()
)


def _rebinds(statement, used):
    """Whether a `load` gives a new meaning to a name that the file already has."""
    call = statement.node.value
    names = {it.value for it in call.args[1:] if isinstance(it, ast.Constant)} | {it.arg for it in call.keywords}
    return bool(names & used)


def compare_build(path, old, new):
    before = old.parsed(path, _parse_build_file) if path in old.files else []
    after = new.parsed(path, _parse_build_file) if path in new.files else []

    def dumps(statement):
        return {name: _dump(value) for name, value in statement.attributes.items()}

    def text(statement):
        return _dump(statement.node)

    def shown(statement):
        return ast.unparse(statement.node) if hasattr(ast, "unparse") else _dump(statement.node)

    def title(statement):
        if statement.key[0] == "rule":
            return "%s `%s`" % (statement.key[1], statement.key[2])
        return "a `load`" if statement.key[0] == "load" else "a statement"

    findings = []
    was, now = _by_key(before), _by_key(after)
    used = {node.id for it in before for node in ast.walk(it.node) if isinstance(node, ast.Name)} | _BUILD_BUILTINS
    for key in list(was) + [it for it in now if it not in was]:
        ones, others = was.get(key, []), now.get(key, [])
        if key[0] == "rule" and len(ones) == 1 and len(others) == 1:
            one, other = dumps(ones[0]), dumps(others[0])
            if one != other:
                names = sorted(name for name in set(one) | set(other) if one.get(name) != other.get(name))
                what = "%s: %s changed" % (title(others[0]), ", ".join(names))
                findings.append(Finding(True, path, what, text(ones[0]), text(others[0]), _difference(shown(ones[0]), shown(others[0]))))
            continue
        count = min(len(ones), len(others))
        if [text(it) for it in ones] != [text(it) for it in others[: len(ones)]] and count:
            findings.append(Finding(True, path, title(others[0]) + ": changed", "".join(map(text, ones)), "".join(map(text, others))))
            continue
        for statement in ones[count:]:
            findings.append(Finding(True, path, title(statement) + ": removed", text(statement), "", _lines("-", shown(statement))))
        for statement in others[count:]:
            # A `load` takes its names by position, which in a rule would hide what they set.
            switches = [] if statement.key[0] == "load" else sorted(SWITCH_ATTRIBUTES & set(statement.attributes))
            is_harmless = statement.key[0] == "load" and not _rebinds(statement, used) or (
                statement.key[0] == "rule" and not switches and statement.function not in ("genrule", "alias")
            ) or statement.function in ("exports_files", "licenses")
            what = title(statement) + ": new" + (", with %s" % ", ".join(switches) if switches else "")
            findings.append(Finding(not is_harmless, path, what, "", text(statement), () if is_harmless else _lines("+", shown(statement))))
    return findings


def _switch_label(path):
    if path.startswith(GUARD_FOLDER):
        return "the guard itself"
    if path.startswith(".github/"):
        return "the CI workflow and review rules"
    if path.startswith(".claude/"):
        return "the agents' settings"
    return "a proof or build switch"


def compare(repo, base, head):
    """What changed between two revisions, in the files that a reviewer has to read."""
    old, new = Side(repo, base), Side(repo, head)
    paths = sorted(it for it in set(old.files) | set(new.files) if old.files.get(it) != new.files.get(it))
    extra = references((old, new), paths) if paths else {}
    findings, sources = [], []

    def blob(side, path):
        return " ".join(side.files[path]) if path in side.files else ""

    def unreadable(path, reason):
        findings.append(Finding(True, path, "a file that the guard can't read", blob(old, path), blob(new, path), [reason]))

    for path in paths:
        modes = {side.files[path][0] for side in (old, new) if path in side.files}
        action = "added" if path not in old.files else "removed" if path not in new.files else "changed"
        if "160000" in modes:
            unreadable(path, "it is a submodule")
            continue
        if "120000" in modes:
            findings.append(Finding(True, path, "a symbolic link %s" % action, blob(old, path), blob(new, path)))
            continue
        kind = _strictest(kind_of_path(path), *extra.get(path, []))
        try:
            if kind == "switch":
                findings.append(Finding(True, path, "%s: %s" % (_switch_label(path), action), blob(old, path), blob(new, path)))
            elif kind == "opaque":
                ack = action != "added"
                findings.append(Finding(ack, path, "a source file of another kind: %s" % action, blob(old, path), blob(new, path)))
            elif kind == "rust":
                sources.append(path)
            elif kind == "spec":
                findings += compare_spec(path, old, new)
            elif kind == "proof":
                findings += compare_proof(path, old, new)
            elif kind == "build":
                folder = posixpath.dirname(path)
                if action == "added" and {"src", "specs", "lemmas", "proofs"} & set(folder.split("/")):
                    findings.append(Finding(True, path, "a new package inside a crate's folder", "", blob(new, path)))
                findings += compare_build(path, old, new)
        except Unreadable as error:
            unreadable(path, str(error))
    findings += compare_rattle(old, new, sources, unreadable)
    return findings


def compare_all(repo, head, *tips):
    """The findings of `head` against each merge base of the tips."""
    merged, seen = [], set()
    bases = repo.merge_bases(*tips)
    for base in bases:
        for finding in compare(repo, base, head):
            record = json.dumps(finding.record())
            if record not in seen:
                seen.add(record)
                merged.append(finding)
    merged.sort(key=lambda it: (not it.ack, it.path, it.what, it.new, it.old))
    return merged, bases


# --------------------------------------------------------------------------------------------------
# Reports and commands.


def _clean(text):
    """Text from the repository, made unable to move the cursor or hide."""
    text = text.encode("utf-8", "backslashreplace").decode("utf-8")
    return re.sub("[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069]", lambda it: "\\u%04x" % ord(it.group()), text)


def format_findings(findings, most=300):
    out = []
    for title, ack in (("Needs a Contract-Change line:", True), ("Listed, and needs none:", False)):
        chosen = [it for it in findings if it.ack == ack]
        if not chosen:
            continue
        out.append(title)
        for finding in chosen[:most]:
            out.append("  %s: %s" % (_clean(finding.path), _clean(finding.what)[:300]))
            out += ["      " + _clean(it)[:200] for it in finding.details[:20]]
        if len(chosen) > most:
            out.append("  ... and %d more" % (len(chosen) - most))
    return "\n".join(out)


def is_acknowledged(findings, messages):
    wanted = change_hash(findings)
    return any(wanted in ACK_LINE.findall(message) for message in messages)


def _summary(findings, bases, head_name, acknowledged):
    needing = sum(it.ack for it in findings)
    lines = [
        "Contract guard: %d change(s) need acknowledgement, %d more listed. Compared %s with %s."
        % (needing, len(findings) - needing, ", ".join(it[:12] for it in bases), head_name)
    ]
    if findings:
        lines.append(format_findings(findings))
    if needing and acknowledged:
        lines.append("Acknowledged by a commit: Contract-Change: %s" % change_hash(findings))
    elif needing:
        lines.append(
            "Not acknowledged. If each change above is meant, a commit of this branch needs the line\n"
            "    Contract-Change: %s REASON" % change_hash(findings)
        )
    return "\n".join(lines)


def _messages(repo, tips, base):
    log = repo.git("log", "--no-show-signature", "--format=%B%x00", *tips, "^" + base, "--")
    return log.decode("utf-8", "replace").replace("\r\n", "\n").split("\0")


def _print_in_ci(text):
    """Keeps GitHub from reading a line of the repository as a workflow command."""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        token = secrets.token_hex(16)
        print("::stop-commands::%s\n%s\n::%s::" % (token, text, token), flush=True)
    else:
        print(text, flush=True)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as out:
            out.write("````text\n%s\n````\n" % text.replace("````", "` ` ` `")[:500000])


def command_check(repo, options):
    if repo.is_shallow():
        raise GuardError("the clone is shallow, so the merge base may be wrong; fetch the full history")
    base, head = repo.commit(options.base), repo.commit(options.head)
    findings, bases = compare_all(repo, head, base, head)
    acknowledged = is_acknowledged(findings, _messages(repo, [head], base))
    _print_in_ci(_summary(findings, bases, head[:12], acknowledged))
    return 1 if any(it.ack for it in findings) and not acknowledged else 0


def command_commit_msg(repo, options):
    with open(options.message, encoding="utf-8", errors="replace") as file:
        message = file.read().split("------------------------ >8 ------------------------")[0]
    base = repo.commit(options.base)
    tips = [repo.commit("HEAD")]
    merge_head = os.path.join(repo.root, repo.git("rev-parse", "--git-path", "MERGE_HEAD").decode().rstrip("\n"))
    if os.path.exists(merge_head):
        with open(merge_head, encoding="ascii") as file:
            tips += file.read().split()
    index = repo.git("write-tree").decode().strip()
    findings, bases = compare_all(repo, index, base, *tips)
    if not any(it.ack for it in findings):
        return 0
    if is_acknowledged(findings, [message.replace("\r\n", "\n")] + _messages(repo, tips, base)):
        return 0
    print(_summary(findings, bases, "what is staged", False), file=sys.stderr)
    return 1


def _of_work_tree(repo, options):
    base = repo.commit(options.base)
    head = repo.commit("HEAD")
    return compare_all(repo, repo.work_tree(), base, head)


def command_file(repo, options):
    wanted = {os.path.relpath(os.path.realpath(it), os.path.realpath(repo.root)) for it in options.paths}
    findings, bases = _of_work_tree(repo, options)
    findings = [it for it in findings if it.path in wanted or it.also in wanted]
    if findings:
        print(format_findings(findings))
    return 1 if any(it.ack for it in findings) else 0


def command_edit_hook(options):
    try:
        given = json.load(sys.stdin)["tool_input"]
        path = os.path.realpath(given.get("file_path") or given["notebook_path"])
    except (ValueError, KeyError, TypeError, AttributeError):
        raise GuardError("stdin has no tool_input.file_path")
    folder = os.path.dirname(path)
    while not os.path.isdir(folder):
        folder = os.path.dirname(folder)
    inside = subprocess.run(["git", "-C", folder, "rev-parse", "--show-toplevel"], capture_output=True)
    if inside.returncode != 0:
        return 0
    repo = Repo(folder)
    try:
        wanted = os.path.relpath(path, os.path.realpath(repo.root))
        findings, _ = _of_work_tree(repo, options)
    finally:
        repo.close()
    findings = [it for it in findings if it.ack and (it.path == wanted or it.also == wanted)]
    if not findings:
        return 0
    print(
        "Contract guard: this file now differs from the merge base in what a reviewer reads.\n"
        + format_findings(findings, most=40)
        + "\nThe edit stands. A contract, spec or proof switch must not be weakened to make a proof pass."
        " If the change is meant, say so to the user; its commit needs a Contract-Change line.",
        file=sys.stderr,
    )
    return 2


def _read_malformed(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as file:
        return [it.strip() for it in file if it.strip() and not it.startswith("#")]


def command_tree(repo, options):
    """Reads each tracked file the way that a comparison would."""
    side = Side(repo, options.rev)
    malformed = set(_read_malformed(options.malformed))
    extra = references((side,), list(side.files))
    counts, failures = collections.Counter(), {}
    for path, (mode, _) in sorted(side.files.items()):
        kind = "link" if mode == "120000" else _strictest(kind_of_path(path), *extra.get(path, []))
        counts[kind or "other"] += 1
        try:
            if mode == "160000":
                raise Unreadable("it is a submodule")
            if kind == "rust":
                side.parsed(path, parse_rattle)
            elif kind == "spec":
                side.parsed(path, _parse_antt_file)
            elif kind == "proof":
                side.parsed(path, _axioms_of_file)
            elif kind == "build":
                side.parsed(path, _parse_build_file)
            else:
                side.data(path)
        except Unreadable as error:
            failures[path] = str(error)
        side._parsed.clear()
    total = sum(counts.values())
    print("read %d tracked files: %s" % (total, ", ".join("%s %d" % it for it in sorted(counts.items()))))
    print("%d can't be read, %d of them on the list" % (len(failures), len(set(failures) & malformed)))
    bad = sorted(set(failures) - malformed)
    stale = sorted(malformed - set(failures))
    for path in bad:
        print("  can't read %s: %s" % (_clean(path), _clean(failures[path])))
    for path in stale:
        print("  on the list, but read or absent: %s" % _clean(path))
    return 1 if bad or stale else 0


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, **kwargs):
        sub = commands.add_parser(name, **kwargs)
        sub.add_argument("--base", default=DEFAULT_BASE)
        return sub

    check = command("check")
    check.add_argument("--head", default="HEAD")
    command("commit-msg").add_argument("message")
    command("edit-hook")
    command("file").add_argument("paths", nargs="+")
    tree = commands.add_parser("tree")
    tree.add_argument("--rev", default="HEAD")
    tree.add_argument("--malformed", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "malformed.txt"))
    options = parser.parse_args(arguments)

    try:
        if options.command == "edit-hook":
            return command_edit_hook(options)
        repo = Repo(os.getcwd())
        try:
            run = {"check": command_check, "commit-msg": command_commit_msg, "file": command_file, "tree": command_tree}
            return run[options.command](repo, options)
        finally:
            repo.close()
    except GuardError as error:
        print("Contract guard: %s" % _clean(str(error)), file=sys.stderr)
        return 1 if options.command == "edit-hook" else 2


if __name__ == "__main__":
    sys.exit(main())
