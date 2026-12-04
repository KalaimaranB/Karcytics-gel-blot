"""Every citation a method names is registered, traceable, and reaches the methods text (5.7)."""

import pytest
from karcytics_sdk.plugin.citations import get

from karcytics_plugins.gel_blot import citations
from karcytics_plugins.gel_blot.analysis.derive import REGISTRIES

METHODS = [(family, m) for family, registry in REGISTRIES.items() for m in registry.methods()]


@pytest.mark.parametrize(("family", "method"), METHODS, ids=lambda v: getattr(v, "id", v))
def test_every_cited_key_is_registered(family, method):
    for key in method.citations:
        assert get(key).key == key  # get() raises for an unregistered key


@pytest.mark.parametrize(("family", "method"), METHODS, ids=lambda v: getattr(v, "id", v))
def test_the_methods_step_cites_what_the_method_does(family, method):
    from karcytics_sdk.plugin.params import defaults

    step = method.describe(defaults(method.parameters()))
    assert set(step.citations) <= set(method.citations)


def test_every_registered_paper_has_a_doi_or_says_why_not():
    for c in citations.CITATIONS:
        assert c.doi or c.kind == "misc", c.key
