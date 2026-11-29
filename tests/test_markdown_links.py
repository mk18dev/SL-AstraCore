"""Wiki links: what a markdown file contributes to the graph.

`[[Target]]` used to be matched by a regex that nothing ever applied, and the
concepts the adapter produced were never promoted to nodes. These tests fix the
semantics that make the feature real: a link to a file becomes a code link, a
link to a heading becomes a concept link, the label and anchor are not part of
the target, and a link belongs to the section it was written in.
"""

from __future__ import annotations

from astra.parser.markdown_adapter import MarkdownParserAdapter


def _concepts(body: str) -> dict[str, object]:
    result = MarkdownParserAdapter().parse("notes.md", body)
    return {concept.name: concept for concept in result.vault_concepts}


def test_a_link_to_a_file_is_a_code_link():
    concepts = _concepts("# Billing\n\nSee [[astra/cli.py]].\n")
    assert concepts["Billing"].linked_code_paths == ("astra/cli.py",)
    assert concepts["Billing"].related_concepts == ()


def test_a_link_to_a_heading_is_a_concept_link():
    concepts = _concepts("# Billing\n\nSee [[Charging]].\n")
    assert concepts["Billing"].related_concepts == ("Charging",)
    assert concepts["Billing"].linked_code_paths == ()


def test_a_label_is_not_part_of_the_target():
    concepts = _concepts("# Billing\n\nSee [[Charging|how charges work]].\n")
    assert concepts["Billing"].related_concepts == ("Charging",)


def test_an_anchor_is_not_part_of_the_target():
    concepts = _concepts("# Billing\n\nSee [[Charging#retries]].\n")
    assert concepts["Billing"].related_concepts == ("Charging",)


def test_a_link_belongs_to_the_section_it_was_written_in():
    concepts = _concepts(
        "# Billing\n"
        "\n"
        "See [[Charging]].\n"
        "\n"
        "## Charging\n"
        "\n"
        "See [[Refunds]].\n"
    )
    assert concepts["Billing"].related_concepts == ("Charging",)
    assert concepts["Charging"].related_concepts == ("Refunds",)


def test_repeated_links_are_recorded_once():
    concepts = _concepts("# Billing\n\n[[Charging]] and [[Charging]].\n")
    assert concepts["Billing"].related_concepts == ("Charging",)


def test_a_file_with_no_links_still_produces_its_headings():
    concepts = _concepts("# Billing\n\nPlain prose.\n\n## Refunds\n\nMore prose.\n")
    assert set(concepts) == {"Billing", "Refunds"}
    assert all(c.related_concepts == () for c in concepts.values())
    assert all(c.linked_code_paths == () for c in concepts.values())


def test_more_links_make_a_stronger_concept_but_never_past_one():
    weak = _concepts("# A\n\nNo links.\n")["A"]
    strong = _concepts("# A\n\n[[b]] [[c]] [[d]] [[e]] [[f]] [[g]] [[h]] [[i]]\n")["A"]
    assert weak.strength < strong.strength
    assert strong.strength <= 1.0
