from pydantic import BaseModel, Field

from .event import NostrEvent


class NostrFilter(BaseModel):
    e: list[str] = Field(default=[], alias="#e")
    p: list[str] = Field(default=[], alias="#p")
    d: list[str] = Field(default=[], alias="#d")
    ids: list[str] = []
    authors: list[str] = []
    kinds: list[int] = []
    subscription_id: str | None = None
    since: int | None = None
    until: int | None = None
    limit: int | None = None

    def matches(self, e: NostrEvent) -> bool:
        # todo: starts with
        if len(self.ids) != 0 and e.id not in self.ids:
            return False
        if len(self.authors) != 0 and e.pubkey not in self.authors:
            return False
        if len(self.kinds) != 0 and e.kind not in self.kinds:
            return False

        if self.since and e.created_at < self.since:
            return False
        if self.until and self.until > 0 and e.created_at > self.until:
            return False

        # Check tag filters - only fail if filter is specified and no match found
        if not self.tag_in_list(e.tags, "e"):
            return False
        if not self.tag_in_list(e.tags, "p"):
            return False
        if not self.tag_in_list(e.tags, "d"):
            return False

        return True

    def tag_in_list(self, event_tags, tag_name) -> bool:
        filter_tags = dict(self).get(tag_name, [])
        if len(filter_tags) == 0:
            return True

        event_tag_values = [t[1] for t in event_tags if t[0] == tag_name]

        common_tags = [
            event_tag for event_tag in event_tag_values if event_tag in filter_tags
        ]
        if len(common_tags) == 0:
            return False
        return True

    def is_empty(self):
        return (
            len(self.ids) == 0
            and len(self.authors) == 0
            and len(self.kinds) == 0
            and len(self.e) == 0
            and len(self.p) == 0
            and (not self.since)
            and (not self.until)
        )

    @property
    def is_addressable(self) -> bool:
        return all(30000 <= k < 40000 for k in self.kinds) and len(self.kinds) > 0

    def enforce_limit(self, limit: int):
        if not self.limit or self.limit > limit:
            self.limit = limit

    def to_sql_components(self, relay_id: str) -> tuple[list[str], list[str], dict]:
        inner_joins: list[str] = []
        where = ["deleted=false", "nostrrelay.events.relay_id = :relay_id"]
        values: dict = {"relay_id": relay_id}

        def bind_in(items: list, prefix: str) -> str:
            # Bind every client-controlled element as a named parameter so the
            # values travel in `values` and never touch the SQL string. Returns
            # the placeholder list for an `IN (...)` clause, e.g. ":ids_0, :ids_1".
            placeholders = []
            for i, item in enumerate(items):
                key = f"{prefix}_{i}"
                values[key] = item
                placeholders.append(f":{key}")
            return ", ".join(placeholders)

        if len(self.e):
            e_ph = bind_in(self.e, "e_tag")
            inner_joins.append(
                "INNER JOIN nostrrelay.event_tags e_tags "
                "ON nostrrelay.events.id = e_tags.event_id "
                "AND nostrrelay.events.relay_id = e_tags.relay_id"
            )
            where.append(f" (e_tags.value in ({e_ph}) AND e_tags.name = 'e')")

        if len(self.p):
            p_ph = bind_in(self.p, "p_tag")
            inner_joins.append(
                "INNER JOIN nostrrelay.event_tags p_tags "
                "ON nostrrelay.events.id = p_tags.event_id "
                "AND nostrrelay.events.relay_id = p_tags.relay_id"
            )
            where.append(f" p_tags.value in ({p_ph}) AND p_tags.name = 'p'")

        if len(self.d):
            d_ph = bind_in(self.d, "d_tag")
            d_join = (
                "INNER JOIN nostrrelay.event_tags d_tags "
                "ON nostrrelay.events.id = d_tags.event_id "
                "AND nostrrelay.events.relay_id = d_tags.relay_id"
            )
            d_where = f" d_tags.value in ({d_ph}) AND d_tags.name = 'd'"

            inner_joins.append(d_join)
            where.append(d_where)

        if len(self.ids) != 0:
            where.append(f"id IN ({bind_in(self.ids, 'ids')})")

        if len(self.authors) != 0:
            where.append(f"pubkey IN ({bind_in(self.authors, 'authors')})")

        if len(self.kinds) != 0:
            where.append(f"kind IN ({bind_in(self.kinds, 'kinds')})")

        if self.since:
            where.append("created_at >= :since")
            values["since"] = self.since

        if self.until:
            where.append("created_at < :until")
            values["until"] = self.until

        return inner_joins, where, values
