"""What is next: the moves worth making, in tiers, and when to stop. Computed each time, never stored.

    moves.compute(situation)          every move open now, best first, each with one line of why
    moves.pick(moves, ...)            the move a run makes next, or None
    moves.discriminating(question)    the declared tests whose rivals expect opposite results
    stop.check(...)                   whether a run stops, and why, in the order the plan gives
    first_look.recipe(facts, steps)   the descriptive look a new dataset gets before any question is framed

No weights and no model. A tier says what kind of move it is; within a tier, a pin comes first, then a test that
tells rivals apart, then the order the questions were chosen in. Only pins and dismissals are kept, by the host.

    tier 0  first look     nothing has been run on the data yet
    tier 1  fix            something under a result is wrong or out of date: rerun it, or run the check that could
                           explain it away
    tier 2  tell apart     frame the question, add a rival, declare each test and what every rival expects, then run
                           the tests, those whose rivals disagree first
    tier 3  firm up        a trend or a find nobody declared first needs a declared test in other patients; a result
                           in one cohort needs a robustness check
    tier 4  fill in        lookups for what the study does not know, ideas that can be tested here

A situation is plain data a host builds (the notebook's from its ledger); its shape is in `moves.compute`.
"""

from . import first_look, moves, stop

__all__ = ["first_look", "moves", "stop"]
