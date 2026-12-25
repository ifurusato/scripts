#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Copyright 2026 by Ichiro Furusato. All rights reserved.
# This file is released under the MIT License.
# Please see the LICENSE file included as part of this package.
#
# author:   Ichiro Furusato
# created:  2026-12-25
# modified: 2026-12-25
#
# DESCRIPTION ┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈
#
# This uses a tiny language model to scramble the words inside <p> elements of
# an HTML file, keeping markup.
#   
# Only the text of paragraph elements are modified, everything else is copied 
# from the source unchanged, including attributes, entities and whitespace.
#   
# Rules:
#   
#     * An inline element holding two or more words (<em>very old house</em>)
#       stays where it is, and its words are shuffled among themselves.
#     * An inline element holding one word travels with that word.
#     * All other nouns, verbs, adjectives and adverbs swap places with words
#       of the same grammatical form in the same paragraph.
#
# This is understandably an imperfect process, but that doesn't really matter.
#
# INSTALLATION ┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈
#
# Use this as the contents of your requirements.txt file:
#
#    spacy>=3.8,<3.9
#    en_core_web_sm @ https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl
#
# Then execute:
# 
#   python3 -m venv .venv
#   .venv/bin/python -m pip install -r requirements.txt
#
# Then run the script via:
#
#   .venv/bin/python scramble.py in.html out.html
#

import argparse
import html
import os
import random
import re
import sys
from html.parser import HTMLParser

import spacy

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
        "meta", "source", "track", "wbr"}
PROTECTED = {"code", "kbd", "samp", "var", "pre", "script", "style", "math", "svg"}
BLOCK = {"address", "article", "aside", "blockquote", "body", "div", "dl",
         "fieldset", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5",
         "h6", "header", "hr", "html", "main", "nav", "ol", "p", "pre",
         "section", "table", "ul", "li", "td", "th", "tr"}
ENTITY = re.compile(r"&(?:#\d+|#[xX][0-9a-fA-F]+|[a-zA-Z][a-zA-Z0-9]*);")
MOVABLE = {"NOUN", "VERB", "ADJ", "ADV"}

class Tokenizer(HTMLParser):
    """
    Records where every tag, comment and text run starts in the source.
    """

    def __init__(self, source):
        super().__init__(convert_charrefs=False)
        self.line_starts = [0] + [m.end() for m in re.finditer("\n", source)]
        self.events = []
        self.feed(source)
        self.close()

    def _add(self, kind, name=None):
        line, col = self.getpos()
        self.events.append((self.line_starts[line - 1] + col, kind, name))

    def handle_starttag(self, tag, attrs):
        self._add("start", tag)

    def handle_startendtag(self, tag, attrs):
        self._add("empty", tag)

    def handle_endtag(self, tag):
        self._add("end", tag)

    def handle_data(self, data):
        self._add("text")

    def handle_entityref(self, name):
        self._add("text")

    def handle_charref(self, name):
        self._add("text")

    def handle_comment(self, data):
        self._add("other")

    def handle_decl(self, decl):
        self._add("other")

    def handle_pi(self, data):
        self._add("other")

    def unknown_decl(self, data):
        self._add("other")


def paragraphs(source):
    """
    Yield the list of (start, end, kind, name) tokens inside each <p>.
    """
    events = Tokenizer(source).events
    ends = [e[0] for e in events[1:]] + [len(source)]
    current = None
    for (start, kind, name), end in zip(events, ends):
        closes = (kind == "end" and name in BLOCK) or (
            kind in ("start", "empty") and name in BLOCK)
        if current is not None and closes:      # </p> may be omitted
            yield current
            current = None
        if kind == "start" and name == "p":
            current = []
        elif current is not None:
            current.append((start, end, kind, name))
    if current is not None:
        yield current


class Paragraph:
    def __init__(self, source, tokens):
        self.source = source
        self.chars = []       # (decoded char, raw start, raw end, element ids)
        self.elements = []    # {"open": (s, e), "close": (s, e) or None}
        self.protected = []   # one flag per char
        stack = []
        for start, end, kind, name in tokens:
            if kind == "text":
                self._add_text(start, end, stack)
            elif kind == "start" and name not in VOID:
                self.elements.append({"name": name, "open": (start, end), "close": None})
                stack.append(len(self.elements) - 1)
            elif kind == "end":
                for depth in range(len(stack) - 1, -1, -1):
                    element = self.elements[stack[depth]]
                    if element["name"] == name:
                        element["close"] = (start, end)
                        del stack[depth:]
                        break
            elif name == "br":
                self._add_char(" ", start, start, stack)
        self.text = "".join(c[0] for c in self.chars)

    def _add_char(self, char, start, end, stack):
        self.chars.append((char, start, end, tuple(stack)))
        self.protected.append(any(self.elements[i]["name"] in PROTECTED for i in stack))

    def _add_text(self, start, end, stack):
        pos = start
        while pos < end:
            match = ENTITY.match(self.source, pos, end)
            if match:
                for char in html.unescape(match.group()):
                    self._add_char(char, pos, match.end(), stack)
                pos = match.end()
            else:
                self._add_char(self.source[pos], pos, pos + 1, stack)
                pos += 1


def find_words(para, doc):
    """
    Whole words that are safe to move (no contractions or hyphenations).
    """
    words = []
    for tok in doc:
        a, b = tok.idx, tok.idx + len(tok.text)
        if not tok.text.isalpha() or any(para.protected[a:b]):
            continue
        before, after = para.text[max(a - 2, 0):a], para.text[b:b + 3]
        if re.search(r"(\w['’]|\w-)$", before) or re.match(r"-\w|n['’]t", after):
            continue
        words.append(tok)
    return words


def cycle(items):
    """
    Shuffle so that no item keeps its own position (Sattolo's algorithm).
    """
    items = list(items)
    for i in range(len(items) - 1, 0, -1):
        j = random.randrange(i)
        items[i], items[j] = items[j], items[i]
    return items


def scramble_paragraph(para, nlp):
    """
    Return a list of (raw start, raw end, replacement) edits.
    """
    doc = nlp(para.text.replace("\n", " ").replace("\r", " ").replace("\t", " "))
    words = find_words(para, doc)
    spans = [(w.idx, w.idx + len(w.text)) for w in words]

    covered = {}                      # element id -> indexes of words it touches
    for n, (a, b) in enumerate(spans):
        for i in {i for c in para.chars[a:b] for i in c[3]}:
            covered.setdefault(i, set()).add(n)

    # A one-word element that also holds punctuation, a number or an image
    # cannot travel without losing something, so its word stays put.
    def source_between(start, end):
        return para.source[start:end]

    pinned = set()
    for i, ns in covered.items():
        element = para.elements[i]
        if len(ns) == 1 and element["close"]:
            text = "".join(c[0] for c in para.chars if i in c[3]).strip()
            inner = source_between(element["open"][1], element["close"][0])
            if text != words[min(ns)].text or re.search(r"<(img|input|br|wbr|embed)\b", inner, re.I):
                pinned |= ns

    # Each word belongs to its innermost multi-word element, or the paragraph.
    pools = {}
    for n, (word, (a, b)) in enumerate(zip(words, spans)):
        phrases = [i for i in para.chars[a][3] if len(covered.get(i, ())) > 1]
        if phrases:
            pools.setdefault(("phrase", phrases[-1]), []).append(n)
        elif (n not in pinned and word.pos_ in MOVABLE and not word.is_stop and not word.ent_type_):
            pools.setdefault(("grammar", word.tag_), []).append(n)

    arrives = {}                      # slot index -> index of the word put there
    for slots in pools.values():
        if len(slots) > 1:
            arrives.update(zip(slots, cycle(slots)))

    # Single-word elements go wherever their word goes.
    travelling = {i for i, ns in covered.items()
                  if len(ns) == 1 and next(iter(ns)) in arrives
                  and para.elements[i]["close"]}

    def raw(span):
        return para.source[span[0]:span[1]]

    def render(n):
        a, b = spans[n]
        out, open_ids, last = [], [], None
        for _, start, end, ids in para.chars[a:b]:
            wanted = [i for i in ids if i in travelling]
            keep = 0
            while keep < min(len(open_ids), len(wanted)) and open_ids[keep] == wanted[keep]:
                keep += 1
            out += [raw(para.elements[i]["close"]) for i in reversed(open_ids[keep:])]
            out += [raw(para.elements[i]["open"]) for i in wanted[keep:]]
            open_ids = wanted
            if (start, end) != last:
                out.append(para.source[start:end])
                last = (start, end)
        out += [raw(para.elements[i]["close"]) for i in reversed(open_ids)]
        return "".join(out)

    def starts_sentence(word):
        for prev in reversed(list(doc[word.sent.start:word.i])):
            if not (prev.is_punct or prev.is_space):
                return False
        return True

    def recase(text, source_word, slot_word):
        word = source_word.text
        if word == "I" or (len(word) > 1 and word.isupper()) or source_word.pos_ == "PROPN":
            return text
        first = re.search(r"(?:^|>)(&\w+;|[^<>&])", text)   # first visible letter
        if not first or first.group(1).startswith("&"):
            return text
        at = first.start(1)
        if starts_sentence(slot_word):
            return text[:at] + text[at].upper() + text[at + 1:]
        if starts_sentence(source_word):
            return text[:at] + text[at].lower() + text[at + 1:]
        return text

    edits = []
    for slot, incoming in arrives.items():
        a, b = spans[slot]
        start, end = para.chars[a][1], para.chars[b - 1][2]
        # Tags that stay put but sit inside this word are kept after it.
        kept = "".join(
            raw(tag) for i, el in enumerate(para.elements) if i not in travelling
            for tag in (el["open"], el["close"]) if tag and start <= tag[0] < end)
        edits.append((start, end, recase(render(incoming), words[incoming], words[slot]) + kept))

    # Remove travelling tags from where they were (unless inside a replaced word).
    for i in travelling:
        for tag in (para.elements[i]["open"], para.elements[i]["close"]):
            if not any(s <= tag[0] < e for s, e, _ in edits):
                edits.append((tag[0], tag[1], ""))

    # Fix "a" / "an" in front of moved words.
    for slot, incoming in arrives.items():
        i = words[slot].i
        if i and doc[i - 1].lower_ in ("a", "an"):
            article = doc[i - 1]
            new = "an" if words[incoming].lower_[0] in "aeiou" else "a"
            if article.text[0].isupper():
                new = new.capitalize()
            a = article.idx
            start, end = para.chars[a][1], para.chars[a + len(article.text) - 1][2]
            if new != article.text and para.source[start:end] == article.text:
                edits.append((start, end, new))
    return edits


def scramble_html(source, nlp):
    edits = []
    for tokens in paragraphs(source):
        edits += scramble_paragraph(Paragraph(source, tokens), nlp)
    out, pos = [], 0
    for start, end, text in sorted(edits, key=lambda e: (e[0], e[1])):
        out += [source[pos:start], text]
        pos = end
    out.append(source[pos:])
    return "".join(out)


def main():
    ap = argparse.ArgumentParser(description="Scramble the text of <p> elements.")
    ap.add_argument("source", help="HTML file to read (UTF-8)")
    ap.add_argument("target", help="file to create; must not already exist")
    ap.add_argument("--model", default="en_core_web_sm", help="spaCy model")
    args = ap.parse_args()

    if not os.path.isfile(args.source):
        ap.error(f"source file does not exist: {args.source}")
    if os.path.lexists(args.target):
        ap.error(f"target file already exists: {args.target}")

    try:
        with open(args.source, encoding="utf-8", newline="") as f:
            source = f.read()
        result = scramble_html(source, spacy.load(args.model))
        # Mode "x" refuses to overwrite, even if the file has just appeared.
        with open(args.target, "x", encoding="utf-8", newline="") as f:
            f.write(result)
    except (OSError, UnicodeDecodeError) as err:
        sys.exit(f"{ap.prog}: error: {err}")


if __name__ == "__main__":
    main()

#EOF
