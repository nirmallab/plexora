"""Plexora's scientific intelligence: one record, one way of judging, one agenda.

Headless. Nothing here imports the page, a route or a plugin; a host (the
notebook, a script, a benchmark) implements `host.Journal` and
`host.Workbench` and the engine works through them. SCIMAP Pro, which
computes, is reached only through `_scimappro`.

    host        what a host gives the engine
    record/     the study's event log and the views projected from it
    lookups     papers, marker facts and pages, with what each search returned
    memory      notes about the person, kept across studies
    computer    commands and files on this computer, by permission class
    folders     the folder those commands work in
    paths       where the engine keeps what is not one study's
"""
