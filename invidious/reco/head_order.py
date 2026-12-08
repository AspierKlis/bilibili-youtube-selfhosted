"""Rotate established interests across the first two homepage positions."""

from __future__ import annotations

from collections import Counter

HEAD_HISTORY_PAGES = 6
HEAD_SLOTS = 2
HEAD_MIN_RELATIVE_SCORE = 0.70


def _topic(card: dict) -> str:
    return str(card.get("_l3_label") or card.get("genre") or card.get("tname") or "")


def _domain(card: dict) -> str:
    domain = card.get("_domain") or card.get("reco_domain") or card.get("domain")
    return str(domain) if domain and domain != "other" else _topic(card)


def reorder_head(cards: list[dict], previous: list[dict], history: list[dict]) -> list[dict]:
    head = [card for card in cards if card.get("_track") == "P"]
    rest = [card for card in cards if card.get("_track") != "P"]
    topics_by_slot = [Counter() for _ in range(HEAD_SLOTS)]
    domains_by_slot = [Counter() for _ in range(HEAD_SLOTS)]
    for entry in history:
        slot = int(entry.get("slate_pos") or 0)
        if 0 <= slot < HEAD_SLOTS:
            topics_by_slot[slot][_topic(entry)] += 1
            domains_by_slot[slot][_domain(entry)] += 1
    previous_topics = [_topic(card) for card in previous]
    previous_domains = [_domain(card) for card in previous]

    while len(head) < HEAD_SLOTS and rest:
        slot = len(head)
        used_domains = {_domain(card) for card in head}
        candidates = [card for card in rest if card.get("_head_interest") and _topic(card)]
        if not candidates:
            break
        minimum = max(card.get("_score", 0.0) for card in candidates) * HEAD_MIN_RELATIVE_SCORE
        candidates = [card for card in candidates if card.get("_score", 0.0) >= minimum]

        def cost(card, slot=slot, used_domains=used_domains):
            topic = _topic(card)
            domain = _domain(card)
            return (
                domain in used_domains,
                slot < len(previous_domains) and domain == previous_domains[slot],
                domains_by_slot[slot][domain],
                sum(counts[domain] for counts in domains_by_slot),
                slot < len(previous_topics) and topic == previous_topics[slot],
                topics_by_slot[slot][topic],
            )

        selected = min(candidates, key=cost)
        head.append(selected)
        rest.remove(selected)
    return head + rest
