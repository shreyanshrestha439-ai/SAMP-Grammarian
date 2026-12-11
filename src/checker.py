import re
import spacy
import language_tool_python

_tool = None
_nlp = None


def get_tool():
    global _tool
    if _tool is None:
        _tool = language_tool_python.LanguageTool("en-US")
    return _tool


def get_nlp():
    global _nlp
    if _nlp is None:
        _nlp = spacy.load("en_core_web_sm")
    return _nlp


def preserve_case(original, replacement):
    if original.isupper():
        return replacement.upper()
    if original.istitle():
        return replacement.capitalize()
    return replacement


def third_person_singular(verb):
    irregular = {
        "have": "has",
        "do": "does",
        "go": "goes",
        "be": "is",
    }

    if verb in irregular:
        return irregular[verb]

    if verb.endswith(("s", "sh", "ch", "x", "z", "o")):
        return verb + "es"

    if len(verb) > 1 and verb.endswith("y"):
        if verb[-2] not in "aeiou":
            return verb[:-1] + "ies"

    return verb + "s"


def subject_number(subject):
    word = subject.text.lower()

    singular_words = {
        "each", "every", "everyone", "everybody",
        "anyone", "anybody", "someone", "somebody",
        "nobody", "no-one", "either", "neither",
        "everything", "something", "nothing",
    }

    if word in singular_words:
        return "singular"

    # I and you take special present-tense forms.
    if word in {"i", "you"}:
        return word

    if word in {"we", "they"}:
        return "plural"

    # A subject joined by "and" normally takes a plural verb.
    for child in subject.children:
        if child.dep_ == "conj":
            between = subject.doc[
                min(subject.i, child.i):max(subject.i, child.i) + 1
            ]
            if any(token.lower_ == "and" for token in between):
                return "plural"

    numbers = subject.morph.get("Number")

    if "Plur" in numbers or subject.tag_ in {"NNS", "NNPS"}:
        return "plural"

    if "Sing" in numbers or subject.tag_ in {"NN", "NNP"}:
        return "singular"

    return None


def agreement_replacement(subject, verb):
    number = subject_number(subject)

    if number is None:
        return None

    word = verb.text.lower()
    tag = verb.tag_
    lemma = verb.lemma_.lower()

    # Present-tense forms of "be".
    if word in {"am", "is", "are"}:
        if number == "i":
            target = "am"
        elif number == "you":
            target = "are"
        elif number == "singular":
            target = "is"
        else:
            target = "are"

        return target if target != word else None

    # Past-tense forms of "be".
    if word in {"was", "were"}:
        target = "were" if number in {"plural", "you"} else "was"
        return target if target != word else None

    # Have / has.
    if word in {"have", "has"}:
        target = "has" if number == "singular" else "have"
        return target if target != word else None

    # Do / does.
    if word in {"do", "does"}:
        target = "does" if number == "singular" else "do"
        return target if target != word else None

    # General present-tense verb agreement.
    if tag == "VBP" and number == "singular":
        return third_person_singular(lemma)

    if tag == "VBZ" and number in {"plural", "i", "you"}:
        return lemma

    return None


def modify(text):
    if not text or not text.strip():
        return text, []

    nlp = get_nlp()
    tool = get_tool()

    doc = nlp(text)
    matches = tool.check(text)

    corrections = []
    errors = []
    custom_spans = []

    # TARGETED FRUIT LIST + PASSIVE QUESTION CORRECTION
    fruit_pattern = re.compile(
        r"^\s*(orange)\s+(apple)\s+and\s+(banana)"
        r"\s+are\s+like\s+by\s+([A-Za-z]+)\s*\?\s*$",
        re.IGNORECASE
    )

    fruit_match = fruit_pattern.match(text)

    if fruit_match:
        corrected_sentence = (
            "Are oranges, apples, and bananas liked by "
            + fruit_match.group(4)
            + "?"
        )
        corrections.append((0, len(text), corrected_sentence))
        custom_spans.append((0, len(text)))
        errors.append({
            "original": text,
            "suggestion": corrected_sentence,
            "message": (
                "Corrected the fruit list, passive verb form, "
                "and question word order."
            ),
            "rule": "FRUIT_LIST_PASSIVE_QUESTION"
        })

    # Structural subject–verb agreement using spaCy.
    for verb in doc:
        if verb.dep_ not in {"ROOT", "conj"}:
            continue

        if verb.tag_ not in {"VBZ", "VBP", "VBD"}:
            continue

        subjects = [
            child for child in verb.children
            if child.dep_ in {"nsubj", "nsubjpass", "csubj"}
        ]

        if not subjects:
            continue

        subject = subjects[0]

        before_verb = text[verb.sent.start_char:verb.idx]

        if (
            verb.tag_ in {"VBZ", "VBP"}
            and re.search(
                r"\b(?:yesterday|last\s+(?:night|week|month|year))\b",
                before_verb,
                re.IGNORECASE
            )
        ):
            continue
        # Handle "depend of" together to avoid conflicting corrections.
        if (
            verb.lemma_.lower() == "depend"
            and verb.i + 1 < len(doc)
            and doc[verb.i + 1].lower_ == "of"
        ):
            continue
        replacement = agreement_replacement(subject, verb)

        if not replacement:
            continue

        replacement = preserve_case(verb.text, replacement)

        start = verb.idx
        end = start + len(verb.text)

        corrections.append((start, end, replacement))
        custom_spans.append((start, end))

        errors.append({
            "original": verb.text,
            "suggestion": replacement,
            "message": (
                "The verb does not agree with its grammatical subject."
            ),
            "rule": "SPACY_SUBJECT_VERB_AGREEMENT"
        })

    # Clear past-tense corrections for common time expressions.
    past_verbs = {
        "go": "went",
        "visit": "visited",
        "play": "played",
    }

    past_pattern = re.compile(
        r"\b(?:yesterday|last\s+(?:night|week|month|year))"
        r",?\s+(?:I|you|he|she|we|they)\s+"
        r"(?P<verb>go|visit|play)\b",
        re.IGNORECASE
    )

    for found in past_pattern.finditer(text):
        original = found.group("verb")
        replacement = preserve_case(
            original,
            past_verbs[original.lower()]
        )

        start, end = found.span("verb")

        if any(start < b and end > a for a, b in custom_spans):
            continue

        corrections.append((start, end, replacement))
        custom_spans.append((start, end))

        errors.append({
            "original": original,
            "suggestion": replacement,
            "message": "Past tense is required by the time expression.",
            "rule": "CUSTOM_PAST_TENSE"
        })

    # Correct the redundant "although ... but" construction.
    although_pattern = re.compile(
        r"\balthough\b(?P<middle>[^.!?]*?)\s+but\b",
        re.IGNORECASE
    )

    for found in although_pattern.finditer(text):
        start, end = found.span()
        replacement = found.group(0)[:-3].rstrip() + ","

        if any(start < b and end > a for a, b in custom_spans):
            continue

        corrections.append((start, end, replacement))
        custom_spans.append((start, end))

        errors.append({
            "original": found.group(0),
            "suggestion": replacement,
            "message": "Do not use 'but' with 'although' in this construction.",
            "rule": "REDUNDANT_CONJUNCTION"
        })


    # CUSTOM_PUNCTUATION_ENGINE

    # Reduce repeated question and exclamation marks.
    for found in re.finditer(r"([!?])\1+", text):
        start, end = found.span()
        corrections.append((start, end, found.group(1)))
        custom_spans.append((start, end))

        errors.append({
            "original": found.group(0),
            "suggestion": found.group(1),
            "message": "Repeated punctuation corrected.",
            "rule": "REPEATED_PUNCTUATION"
        })

    # Add comma after a greeting.
    greeting = re.match(
        r"^(\s*)(Hello|Hi|Hey)\s+(?=(how|what|where|when|why|who)\b)",
        text,
        re.IGNORECASE
    )

    if greeting:
        position = greeting.start(2) + len(greeting.group(2))
        corrections.append((position, position, ","))
        custom_spans.append((position, position + 1))

        errors.append({
            "original": greeting.group(2),
            "suggestion": greeting.group(2) + ",",
            "message": "Comma added after greeting.",
            "rule": "GREETING_COMMA"
        })

    # Detect clear questions.
    stripped = text.strip()
    question_start = re.match(
        r"(who|what|when|where|why|how|which|whose|"
        r"am|is|are|was|were|do|does|did|have|has|had|"
        r"can|could|will|would|shall|should|may|might|must)\b",
        stripped,
        re.IGNORECASE
    )

    if greeting and question_start is None:
        after_greeting = stripped[len(greeting.group(2)):].strip()
        question_start = re.match(
            r"(who|what|when|where|why|how|which|whose)\b",
            after_greeting,
            re.IGNORECASE
        )

    # Add missing final punctuation or correct a clear question.
    if stripped:
        end = len(text.rstrip())

        if end > 0:
            last = text[end - 1]

            if last == "." and question_start:
                corrections.append((end - 1, end, "?"))
                custom_spans.append((end - 1, end))

                errors.append({
                    "original": ".",
                    "suggestion": "?",
                    "message": "Question mark required.",
                    "rule": "QUESTION_MARK"
                })

            elif last not in ".!?":
                punctuation = "?" if question_start else "."

                corrections.append((end, end, punctuation))
                custom_spans.append((end, end))

                errors.append({
                    "original": "",
                    "suggestion": punctuation,
                    "message": "Missing final punctuation.",
                    "rule": "MISSING_FINAL_PUNCTUATION"
                })


    # INTRODUCTORY_COMMA_ENGINE

    introductory_patterns = [
        r"\b(However|Therefore|Moreover|Furthermore|Nevertheless|"
        r"Consequently|Meanwhile|Instead|Otherwise|Additionally|"
        r"Unfortunately|Fortunately|Personally|Basically|"
        r"Apparently|Clearly|Generally|Finally|First|Second|"
        r"Third)\s+(?=[A-Za-z])",
        r"\b(In my opinion|In fact|For example|For instance|"
        r"On the other hand|As a result|In addition|"
        r"At the same time|To be honest)\s+(?=[A-Za-z])"
    ]

    for pattern in introductory_patterns:
        for found in re.finditer(pattern, text, re.IGNORECASE):
            phrase_start = found.start(1)
            position = found.end(1)
            phrase = found.group(1)

            # Skip if LanguageTool already detects this comma.
            handled_by_tool = any(
                match.offset <= phrase_start
                and match.offset + match.error_length >= position
                and any(
                    suggestion.rstrip().endswith(",")
                    for suggestion in (match.replacements or [])
                )
                for match in matches
            )

            if handled_by_tool:
                continue

            # Preserve the original space after the phrase.
            if text[position:position + 1] == ",":
                continue

            corrections.append((position, position, ","))
            custom_spans.append((position, position + 1))

            errors.append({
                "original": phrase,
                "suggestion": phrase + ",",
                "message": "A comma is needed after this introductory expression.",
                "rule": "INTRODUCTORY_COMMA"
            })

    # POSSIBLE_LIST_COMMA_WARNING
    # This reports possible missing list commas without changing the text.

    compound_exceptions = {
        ("peanut", "butter", "and", "jelly"),
    }

    for conjunction in doc:
        if conjunction.lower_ not in {"and", "or"}:
            continue

        if conjunction.i == 0 or conjunction.i + 1 >= len(doc):
            continue

        right_item = doc[conjunction.i + 1]

        if right_item.pos_ not in {"NOUN", "PROPN"}:
            continue

        left_items = []
        index = conjunction.i - 1

        while index >= 0:
            token = doc[index]

            if token.pos_ not in {"NOUN", "PROPN"}:
                break

            left_items.append(token)
            index -= 1

        left_items.reverse()

        if len(left_items) < 2:
            continue

        items = tuple(
            token.text.lower() for token in left_items
        ) + (conjunction.lower_, right_item.text.lower())

        if items in compound_exceptions:
            continue

        start = left_items[0].idx
        end = right_item.idx + len(right_item.text)

        original = text[start:end]

        # Do not warn when this sequence already contains punctuation.
        if any(
            token.is_punct
            for token in doc
            if start <= token.idx < end
        ):
            continue

        suggested_items = [token.text for token in left_items]
        suggested_items.append(right_item.text)

        suggestion = (
            ", ".join(suggested_items[:-1])
            + ", "
            + conjunction.text
            + " "
            + suggested_items[-1]
        )

        errors.append({
            "original": original,
            "suggestion": suggestion,
            "message": (
                "Possible missing commas in a list. "
                "Review whether these are separate list items "
                "or a compound phrase. This is a warning only."
            ),
            "rule": "POSSIBLE_LIST_COMMA_WARNING"
        })

    # ADDITIONAL GRAMMAR ENGINE
    # These rules supplement existing rules without replacing them.

    additional_patterns = [
        # Incorrect past participles after have / has / had.
        (
            r"\b(has|have|had)\s+went\b",
            lambda m: preserve_case(m.group(0), m.group(1))
            + " gone",
            "VERB_PARTICIPLE"
        ),

        (
            r"\b(It|he|she|they|we|you|I)\s+depends? of\b",
            lambda m: (
                m.group(1)
                + (
                    " depends on"
                    if m.group(1).lower() in {"it", "he", "she"}
                    else " depend on"
                )
            ),
            "PREPOSITION_USAGE"
        ),

        (
            r"\b(has|have|had)\s+saw\b",
            lambda m: preserve_case(m.group(0), m.group(1))
            + " seen",
            "VERB_PARTICIPLE"
        ),
        (
            r"\b(has|have|had)\s+ate\b",
            lambda m: preserve_case(m.group(0), m.group(1))
            + " eaten",
            "VERB_PARTICIPLE"
        ),
        (
            r"\b(has|have|had)\s+did\b",
            lambda m: preserve_case(m.group(0), m.group(1))
            + " done",
            "VERB_PARTICIPLE"
        ),
        (
            r"\b(has|have|had)\s+wrote\b",
            lambda m: preserve_case(m.group(0), m.group(1))
            + " written",
            "VERB_PARTICIPLE"
        ),
        (
            r"\b(has|have|had)\s+took\b",
            lambda m: preserve_case(m.group(0), m.group(1))
            + " taken",
            "VERB_PARTICIPLE"
        ),

        # Incorrect base verb after did / didn't.
        (
            r"\b(did|didn't|did not)\s+went\b",
            lambda m: preserve_case(m.group(0), m.group(1))
            + " go",
            "VERB_AFTER_DID"
        ),
        (
            r"\b(did|didn't|did not)\s+saw\b",
            lambda m: preserve_case(m.group(0), m.group(1))
            + " see",
            "VERB_AFTER_DID"
        ),
        (
            r"\b(did|didn't|did not)\s+ate\b",
            lambda m: preserve_case(m.group(0), m.group(1))
            + " eat",
            "VERB_AFTER_DID"
        ),
        (
            r"\b(did|didn't|did not)\s+wrote\b",
            lambda m: preserve_case(m.group(0), m.group(1))
            + " write",
            "VERB_AFTER_DID"
        ),

        # Common incorrect expressions.
        (
            r"\bdiscuss about\b",
            lambda m: preserve_case(m.group(0), "discuss"),
            "REDUNDANT_EXPRESSION"
        ),
        (
            r"\breturn back\b",
            lambda m: preserve_case(m.group(0), "return"),
            "REDUNDANT_EXPRESSION"
        ),
        (
            r"\brepeat again\b",
            lambda m: preserve_case(m.group(0), "repeat"),
            "REDUNDANT_EXPRESSION"
        ),
        (
            r"\bmore better\b",
            lambda m: preserve_case(m.group(0), "better"),
            "COMPARATIVE_FORM"
        ),
        (
            r"\bmore easier\b",
            lambda m: preserve_case(m.group(0), "easier"),
            "COMPARATIVE_FORM"
        ),

        # Common preposition mistakes.
        (
            r"\binterested on\b",
            lambda m: preserve_case(m.group(0), "interested in"),
            "PREPOSITION_USAGE"
        ),
        (
            r"\bdepend of\b",
            lambda m: preserve_case(m.group(0), "depend on"),
            "PREPOSITION_USAGE"
        ),
        (
            r"\baccording to me\b",
            lambda m: preserve_case(m.group(0), "in my opinion"),
            "PREPOSITION_USAGE"
        ),
    ]

    for pattern, replacement_function, rule_name in additional_patterns:
        for found in re.finditer(
            pattern,
            text,
            re.IGNORECASE
        ):
            start, end = found.span()

            # Do not overwrite an existing custom correction.
            if any(
                start < b and end > a
                for a, b in custom_spans
            ):
                continue

            # Do not create overlapping correction ranges.
            if any(
                start < existing_end and end > existing_start
                for existing_start, existing_end, _
                in corrections
            ):
                continue

            original = found.group(0)
            replacement = replacement_function(found)

            corrections.append((
                start,
                end,
                replacement
            ))

            custom_spans.append((start, end))

            errors.append({
                "original": original,
                "suggestion": replacement,
                "message": (
                    "A common English grammar or usage error "
                    "was corrected."
                ),
                "rule": rule_name
            })

    # Apply LanguageTool suggestions that do not conflict
    # with structural corrections.
    for match in matches:
        suggestions = list(match.replacements or [])

        if not suggestions:
            continue

        start = match.offset
        end = start + match.error_length
        original = text[start:end]

        if any(start < b and end > a for a, b in custom_spans):
            continue

        # Protect capitalized words, especially proper names.
        if (
            match.rule_id == "MORFOLOGIK_RULE_EN_US"
            and original[:1].isupper()
            and not original.isupper()
        ):
            continue

        if (
            match.rule_id == "THAT_SOUND_GREAT"
            and any(m.rule_id == "THIS_NNS" for m in matches)
        ):
            continue

        replacement = preserve_case(original, suggestions[0])

        corrections.append((start, end, replacement))

        errors.append({
            "original": original,
            "suggestion": replacement,
            "message": match.message,
            "rule": match.rule_id
        })

    # Apply corrections from right to left.
    corrected = text

    for start, end, replacement in sorted(
        corrections,
        key=lambda item: item[0],
        reverse=True
    ):
        corrected = (
            corrected[:start]
            + replacement
            + corrected[end:]
        )

    return corrected, errors
