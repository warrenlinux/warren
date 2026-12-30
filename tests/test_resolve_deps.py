"""resolve_deps.py: the first label with a provider answers."""
import io

import pytest

pytest.importorskip("conary.conaryclient")

import resolve_deps  # noqa: E402

PROVIDERS = {"ours": {"a: x": ["python3:lib"]},
             "capsules": {"a: x": ["python3-libs:rpm"], "a: y": ["rpm:rpm"]}}


def test_the_first_label_with_a_provider_answers(monkeypatch, capsys):
    asked = []

    def resolve(cfg, label, lines):
        asked.append((label, list(lines)))
        return {line: PROVIDERS[label].get(line, []) for line in lines}
    monkeypatch.setattr(resolve_deps, "resolve", resolve)
    monkeypatch.setattr(resolve_deps.conarycfg, "ConaryConfiguration",
                        lambda *a: None)
    monkeypatch.setattr("sys.stdin", io.StringIO("a: x\na: y\n\na: z\n"))
    assert resolve_deps.main(["ours", "capsules"]) == 0
    assert capsys.readouterr().out == \
        "a: x\tpython3:lib\na: y\trpm:rpm\na: z\t\n"
    # what is found is not asked for again
    assert asked == [("ours", ["a: x", "a: y", "a: z"]),
                     ("capsules", ["a: y", "a: z"])]


def test_a_label_is_needed(capsys):
    assert resolve_deps.main([]) == 2
