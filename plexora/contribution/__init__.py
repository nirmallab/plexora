"""Research contribution: parts of one project a person chooses to give.

Not telemetry. It shares no endpoint, database, bucket, token or staff role with
`plexora/telemetry`, no telemetry level turns it on or is needed for it, and it
is off everywhere by default. docs/RESEARCH_CONTRIBUTION.md says what is sent.

Two keys, both needed before anything can be sent (`permission`):

1. the organisation accepted the terms: its licence certificate carries their
   version (`LicenseState.contribution_terms`), and no managed policy says no;
2. a person turned it on for this one project, after a preview (`record`).

A project marked as holding clinical or identifiable data is refused, and so is
one with a name that looks like a record number or a date (`names`).

`bundle.build` makes the file: what the algorithms suggested and what the person
kept (`plexora/decisions.py`), histograms in fixed bins, and a small number of
image crops around corrected results. The preview reads that file and `service`
sends those same bytes, once, when the person presses Send. Nothing here runs by
itself, on a timer or in the background.

Importing this package reads nothing and imports none of its modules.
"""
