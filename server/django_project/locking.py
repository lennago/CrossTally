"""Locking rows by number: the one pattern every writer of the project locks with.

The order in which the writers lock (inventory, locations, articles, count
positions, containers) is kept by the callers. Here stands only how a set
of rows is locked, so the reasons for it stand in one place.
"""

from django.db.models import Model, QuerySet


def nach_nummer_sperren[M: Model](queryset: QuerySet[M], *, ohne_schluessel: bool) -> list[int]:
    """Locks the rows of 'queryset' until the transaction ends. Back come their numbers, sorted.

    **By number**, in ascending order: two transactions that lock the same
    rows then take them in the same order, and neither holds one the other
    waits for. Not by 'Meta.ordering': that joins related tables (the house
    of an inventory, the area of a location, the nullable pack of a count
    position). A join locks the joined rows along, and PostgreSQL refuses to
    lock the nullable side of an outer join at all. Only the numbers are
    read, so no join comes in through the selected columns either. Whoever
    needs the rows reads them after the lock, and then sees them as they
    stand.

    **'ohne_schluessel'** locks 'FOR NO KEY UPDATE'. It keeps every other
    writer of the row waiting all the same, but not the check of a foreign
    key that points to it. A merge or a split of a product that touches a
    count position twice checks every key of that row at its commit, the
    inventory's and the location's too. Under 'FOR UPDATE' a writer that
    held the inventory and waited for the merge's article made the two wait
    for each other until PostgreSQL broke one off. A row that is itself
    re-hung or deleted (a count position) takes 'FOR UPDATE'.

    Called inside 'transaction.atomic()'. A no-op under SQLite.
    """
    return list(
        queryset.select_for_update(no_key=ohne_schluessel)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
