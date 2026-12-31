"""The critic: a model in its own context that argues against a claim at a gate. Code decides everything else.

    gates    whether a claim is worth a critic now
    brief    what the critic sees: the record, never the conversation
    rivals   what it may answer, how code checks that, and what an objection does to the claim

The cycle, for a host:

    if gates.due(claim, assessment, capped_by_code=...):
        seen = brief.brief(reader, claim_id, profile=..., design=..., limits=...)
        sent = rivals.packet(seen, tools)                                     # ask the model, one repair
        kept, refused = rivals.accept(answer, tools=tools, claim=seen)
        rivals.record(store, claim_id, kept, by=...)                          # also when nothing was kept
    rivals.settle(store)                                                      # after every kept result

The critic never sets a status. A technical objection that a listed tool can rule out holds the claim at weak until
that tool has run; one this data cannot test limits only what the claim may be taken to mean.
"""
