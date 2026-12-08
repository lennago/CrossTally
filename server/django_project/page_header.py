"""The header bar of every page, as one component: '{% load kopfleiste %}'.

    {% kopfleiste "satz" %}
        <h1 class="h3 mb-1">…</h1>
        <div class="text-body-secondary small">…</div>
    {% knoepfe %}
        <a href="…" class="btn btn-sm btn-outline-secondary">…</a>
    {% endkopfleiste %}

The page writes only what differs, its title and its buttons. Where they stand
and how the bar sticks is said once, in 'components/page_header.html'. Until
12/2026 forty-one templates copied the bar in six spellings of its classes.

A tag and not an include: an include cannot take a piece of the page, and the
skeletons ('components/form_page.html' and its kin) fill their header from
blocks of the page that extends them. A block rendered inside an included
template no longer sees those overrides, inside this tag it does.

    art:       "liste" (title with count, one button), "satz" (a record's page:
               title with a line below, a row of buttons) or "schlicht" (only
               the title, the default)
    abstand:   the space below, as Bootstrap's 'mb-*' number, where the page
               needs another than the kind's own
    kuerzbar:  the title gives way to the buttons and is shortened ('kopf-titel')
"""

from django import template
from django.template import Engine
from django.template.base import FilterExpression, NodeList, Parser, Token
from django.utils.safestring import mark_safe

register = template.Library()

BAUSTEIN = "components/page_header.html"
ARTEN = ("liste", "satz", "schlicht")
OPTIONEN = ("abstand", "kuerzbar")


class KopfleisteNode(template.Node):
    def __init__(
        self,
        art: str,
        optionen: dict[str, FilterExpression],
        titel: NodeList,
        knoepfe: NodeList | None,
    ):
        self.art = art
        self.optionen = optionen
        self.titel = titel
        self.knoepfe = knoepfe

    def render(self, context) -> str:
        werte = {name: None for name in OPTIONEN} | {
            name: wert.resolve(context) for name, wert in self.optionen.items()
        }
        # Both parts are rendered by the page's own template engine, escaped as
        # anywhere else on it. Only the result is marked, so the component does
        # not escape the markup a second time.
        titel = mark_safe(self.titel.render(context).strip())
        knoepfe = mark_safe(self.knoepfe.render(context).strip() if self.knoepfe else "")
        motor = context.template.engine if context.template else Engine.get_default()
        vorlage = motor.get_template(BAUSTEIN)
        with context.push(art=self.art, titel=titel, knoepfe=knoepfe, **werte):
            return vorlage.render(context)


@register.tag
def kopfleiste(parser: Parser, token: Token) -> KopfleisteNode:
    art = "schlicht"
    optionen: dict[str, FilterExpression] = {}
    for teil in token.split_contents()[1:]:
        name, gleich, wert = teil.partition("=")
        if gleich:
            if name not in OPTIONEN:
                raise template.TemplateSyntaxError(f"kopfleiste kennt „{name}“ nicht.")
            optionen[name] = parser.compile_filter(wert)
        elif (art := teil.strip("\"'")) not in ARTEN:
            raise template.TemplateSyntaxError(f"kopfleiste kennt die Art „{art}“ nicht.")
    titel = parser.parse(("knoepfe", "endkopfleiste"))
    knoepfe = None
    if parser.next_token().contents == "knoepfe":
        knoepfe = parser.parse(("endkopfleiste",))
        parser.delete_first_token()
    return KopfleisteNode(art, optionen, titel, knoepfe)
