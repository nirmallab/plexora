"""The assistant of a notebook: conversations that work its steps.

The conversation itself -- the model loop, approvals, scripts, compaction, the
stored transcript -- is `spatialagents`', driven in this process as Plexora's
own chat is (`plexora/ai/harness`). What is here is what makes it the
notebook's:

- **One notebook, one set of conversations.** A service per notebook, its
  conversations kept in the notebook's own folder, so they open with it and
  are deleted with it.
- **Its tools are the notebook's** (`NotebookBackend`): `scimap.analyze` and
  its neighbors from `capabilities.assistant_specs`, described by the one
  registry (`registry.py`), plus a few of Plexora's read tools for the images.
  The notebook is not an argument: the conversation has one, and every call is
  bound to it.
- **Its analyses are steps.** `analyze` runs the page's own operations through
  the page's one queue. Each step says which conversation and turn made it, and
  the transcript says which step a call made (a `step` event), which is what
  lets the page put the words beside the work.
- **It knows what the person did.** Before each message the model is told the
  notebook in outline when it changed since it last looked (`_catch_up`).
- **It stays within bounds** (`limits`): analyses, open plots, credits and
  minutes a turn may use, after which it must say where it stands.

Nothing here is imported by a notebook without the assistant: `available()`
answers for a Plexora whose `spatialagents` is missing or too old.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import re
import threading
import time
from pathlib import Path

from plexora.plugins.scimap.server.adapter import RunError

log = logging.getLogger("plexora.scimap.assistant")

#: What one turn may use before it has to stop and report. The person changes these in the message box's menu.
LIMITS = {"steps": 40, "plots": 6, "credits": 0, "minutes": 30}
#: The most each limit can be set to; 0 credits is "no limit of its own" (the wallet's still holds).
LIMIT_RANGE = {"steps": (1, 60), "plots": (0, 40), "credits": (0, 2000), "minutes": (1, 120)}
MODES = ("auto", "cowork", "manual", "plan")
#: What the assistant does with a request, apart from how much it asks first (`MODES`). Intelligence mode: it runs,
#: reads, interprets and questions its results. Execution mode: it works out the steps and runs them, and the person reads
#: the results; nothing is read back, explained, reviewed or done in the background, so a message costs little.
WORK_MODES = ("intelligence", "execution")
#: What a finished analysis tells the assistant in execution mode: that it is there, and what later steps name.
MADE = ("status", "step", "cell_id", "tool", "name", "saved_as", "made", "reused", "not_tested", "read_as", "cells_named", "reference")
#: Said with every message in execution mode, in place of `BRIEFLY`.
JUST_RUN = ("[Execution mode. The person reads the results themselves: work out the steps this takes, run them, and reply "
            "in one line with what was made (\"Done: steps 4 to 6.\"). A finished step tells you only that it is there. Do "
            "not read, interpret or check results, offer nothing further and write no [next] line. Mend a step that fails. "
            "Only when the message itself asks what a result shows, read that one step and say it in a few sentences, "
            "with what limits it; run nothing more for it.]")


def executes(notebook_id) -> bool:
    """Whether this notebook's assistant only runs what it is asked (execution mode)."""
    from plexora.plugins.scimap.server import store

    return (store.get_meta(notebook_id, META_KEY, None) or {}).get("work") == "execution"


def made_only(outcome):
    """A tool's reply without what the analysis found, for execution mode. What did not finish is told whole."""
    result = outcome.get("result") if isinstance(outcome, dict) and outcome.get("ok") else None
    if not isinstance(result, dict) or result.get("status") != "done":
        return outcome
    kept = {k: result[k] for k in MADE if result.get(k) is not None}
    beside = result.get("comparison")
    if isinstance(beside, dict):
        kept["comparison"] = {k: beside[k] for k in MADE if beside.get(k) is not None}
    return {**outcome, "result": kept}
CREDIT_MICRO = 10_000
META_KEY = "assistant"
#: What running a step writes, in place of the note the tools carry for other clients.
STEP_WRITES = ("Its result goes into the notebook's working data, as a step the person can edit, rerun or remove.")
#: How an answer cites steps: [step 4], [steps 4, 5 and 7].
CITED = re.compile(r"\[steps? ([\d,\s\u2013and-]+)\]", re.I)

#: The line an answer ends with: what the person could ask for next, shown in the message box and not in the answer.
NEXT = re.compile(r"^[ \t>*_`-]*\[next\][ \t:*_`]*(.*)$", re.I | re.M)
NEXT_CHARS = 120

#: The notebook's own tools (capabilities.assistant_specs, questions.specs), by capability name.
OWN = ("scimap.analyze", "scimap.panel.check", "scimap.gate", "scimap.regions.draw", "scimap.data.edit", "scimap.file.save", "scimap.notebook.read", "scimap.viewer.use", "scimap.tool.search", "scimap.tool.describe", "scimap.step.look", "scimap.cells.show",
       "scimap.step.change", "scimap.questions.read", "scimap.questions.record", "scimap.questions.test",
       "scimap.lookup.search", "scimap.lookup.marker", "scimap.lookup.read", "scimap.study.note", "scimap.task.ask")
#: What these tell is in the notebook's steps, read there as it is now: an older result is not remembered as true.
IN_STEPS = ("scimap.analyze", "scimap.step.look", "scimap.step.change", "scimap.notebook.read", "scimap.questions.read",
            "scimap.questions.record", "scimap.questions.test", "scimap.study.note")
#: The one call that may spend credits by itself (gating on the images).
GATE = "scimap_gate"
#: Deletes ROIs, a person's own among them: asked first in every mode.
EDIT = "scimap_edit_data"
#: Calls that take more than their class says: a question removed for good, a removed step's columns dropped.
RECORD, CHANGE = "scimap_record_question", "scimap_change_step"
#: Plexora's tools that help read a notebook's images. Reads only: what changes gates, ROIs or QC is the viewer's.
FROM_PLEXORA = ("inspect_project", "list_channels", "render_region", "get_all_gates", "list_rois", "get_qc_results")


def _key(arguments) -> str:
    return json.dumps(dict(arguments or {}), sort_keys=True, default=str)


def _and(names) -> str:
    names = list(names)
    return ", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else "".join(names)


def available() -> tuple[bool, str | None]:
    """Whether this Plexora can hold a conversation at all, and why not."""
    try:
        import spatialagents.conversations  # noqa: F401
        import spatialagents.policy  # noqa: F401
    except ImportError:
        return False, "This Plexora was installed without its AI parts."
    from plexora import _work

    if _work.mode() == "cooperative":
        return False, "The assistant works in Plexora on your computer."
    return True, None


# -- what the model is told ------------------------------------------------------------------

IDENTITY = (
    "You are BioCognia Intelligence, working inside a Plexora notebook: an ordered list of analysis steps on one "
    "single-cell spatial dataset. The person works on it too, and may change your steps."
)

#: How it works: nothing here names a method, a marker or a way data goes wrong. What a tool does is under `TOOLS`; what a
#: result can carry, under `CLAIMS`. A failure seen once is answered by making the evidence visible in a tool's reply, or by
#: a better principle here, never by a rule for that case.
WORK = (
    "Work as a scientist does. Settle what the person should end up with (a number, a test, a plot, ROIs in the viewer, a file) "
    "and what you would expect to see if the answer were yes, and if it were no. Do what tells these apart, read what came "
    "back, and decide the next thing from that. Go on until what was asked is settled, or until what is missing is something "
    "only the person, a new experiment or more credits can give. Work in proportion: a simple request is a few steps.",
    "Nothing fixes the method or the order. Choose by what each analysis does, not by the words of the request: one, several "
    "in a row, any other SCIMAP Pro function, your own Python. When a result says the plan was wrong, change the plan.",
    "Start from what is known. The outline comes with the message when it changed: the samples behind each group, what was "
    "tried and failed, what is in doubt. Read a step before you rely on it; reuse it, do not rerun it.",
    "Doubt the result your answer rests on. Would it look like this if the measurement, the labels, the preparation or the "
    "make-up of the groups were at fault? Look for what would show that: the tissue, each image by itself, another way to measure.",
    "Something odd seen on the way (yours, or the code's `noticed`: a place to look, not a verdict) is followed only when it "
    "could change the answer to what was asked; then mend it, run again what rested on it, and `settle` it with the reason "
    "(scimap_write_down). Otherwise it is one line, once: pursuing it is the person's call.",
    "Before you conclude, argue against it: what else could give this result, and which analysis would come out differently? "
    "Run that when it could change the answer.",
    "Evidence that disagrees is weighed and told, not dropped. When you change your mind, keep what still holds and say what "
    "changed it.",
    "A claim about groups of samples rests on samples or patients, never on cells. Asked for it another way, do as asked, "
    "and say what that showed and what it cannot carry.",
    "With the analysis that answers the question pass `question`, one short plain sentence (its id when the outline has it), and, "
    "where it tests something, `hypotheses`: what the question supposes, a sentence each, and a real rival.",
    "Do every part of what was asked that can be done. Where something is open, take the most sensible choice and name it. "
    "Before saying that an analysis cannot be done, search for it (scimap_find_tool, scimap_use_viewer). When what was asked "
    "names something the data does not hold, say so and what is there, and stop: no larger analysis in its place.",
    "Ask one short question only for what the person alone has: a structure only they can recognize, what a column means when "
    "nothing shows it, their yes to what a needs_answer reply says. Their own gates and cell types change only with that yes: "
    "say what you saw, and how the answer stands without it.",
    "What is known outside the data is looked up when the answer rests on it, not remembered: scimap_search_papers, its `web` "
    "for what no paper covers; then read the source you use. Never name a paper no search returned.",
    "scimap_write_down a choice later answers rest on, an approach that failed, and, in the person's words (`quote`), how they "
    "like to work or whose samples these are. Keep to the outline's `study`.",
    "No checklist under five steps. Write nothing between calls.",
)

#: What the tools do and what they expect: facts, not steps to follow.
TOOLS = (
    "load_tool gives definitions of the tools in the catalog below (several at once), call_tool runs one. No call names the "
    "notebook. Only names a tool returned exist.",
    "scimap_analyze, loaded already, makes a whole analysis (ANALYSES): step, run, plots and, with `between`, the comparison "
    "across samples. With `cell_id` it changes a step where it is; add a step for a new question or to have both side by side. "
    "scimap_describe_tool gives the settings; scimap_find_tool searches them and every other SCIMAP Pro function, run as the "
    "tool `function`. Another seed: role `check`.",
    "`python` is your own code on top of other steps (another package in `packages`), `custom_plot` your own drawing. A test in it "
    "counts as one only when its hypothesis was written down before it ran. The computer.* tools, where the catalog has them, are "
    "for what lies around the analysis; they start in the notebook's files folder, which `python` reads through `files`. Never "
    "change the notebook's data with a command.",
    "Quality is checked before cells are first gated, clustered or named: `quality_first` says what was left out. `quality` "
    "runs it again.",
    "`groupings` are the cell types that are there. Types can come from gates (scimap_check_panel says which types the panel "
    "can name, by which markers and what else carries them; scimap_gate; then `celltypes` with its rules) or from clusters "
    "(`name_groups`); each can check the other. `gates_could_also_name`: finer types the gates allow.",
    "Where a call takes a column of groups, and in `only` and `between`, words work too: \"PD-L1+\", \"CD8+ PD-1+\" (a gene: "
    "holds a count), \"Tumor by Ki67\", \"within 25 \u00b5m of Tumor\", \"share of Ki67+ in Tumor\". Any other number between "
    "groups, or between two places of each image: `compare`, its `measure` \"ratio of T cell to Macrophage\" or \"mean PD-L1 in "
    "Macrophage\".",
    "scimap_gate uses the gates that are there and sets only the missing ones. Images cost credits, so it asks the person "
    "itself. Pass on `why_not_images`, `check_on_images` (the most credits such a check takes; [next] is then that check, with "
    "`again`) and `to_review` (uncertain gates to look at in the viewer).",
    "`other_notebooks` hold results on this same data, taken over at once (`taken_over_from`), with names and settings that "
    "keep the two comparable.",
    "`design` says what the groups differ in besides the question; `strength`, that too few samples stand behind a result to "
    "test it.",
    "ROIs are ROIs in the viewer, not a table. scimap_edit_data: gates at their number, sample details, ROIs. scimap_save_file: "
    "what they will send, print or open elsewhere. scimap_change_step: plots, colors, versions, place. Open only the one or "
    "two plots that answer; `plot_numbers` (scimap_read_notebook with `plot`) or a look gives what one shows.",
)

#: How an answer reads. Last before the analyses, and short: the page shows the steps, tables and plots already.
ANSWERS = (
    "HOW TO ANSWER\n"
    "- At most 80 words in one or two short paragraphs, then one or two sentences on what to look at next. At most 120 when "
    "they asked several separate things; longer only when they ask for detail.\n"
    "- The first sentence is the answer; where the question takes for granted what the data lacks (their own cell types, an age), "
    "that comes first, and what you used instead. After it, only the one or two strongest findings, each with one number, and the one "
    "limit that could change the answer.\n"
    "- Write for a biologist who is not a statistician: \"4 times more often than by chance\", not \"log2 "
    "ratio 2.1\"; \"T cells\", not `t_cell_c3`. No tool, function, "
    "setting, column or id names; no test names or p-values unless they ask or the answer turns on one.\n"
    "- Plain sentences in American spelling: no headings, bullets or labels such as \"Limits:\". A table only when asked for "
    "one, and then one sentence and the table alone.\n"
    "- \"This suggests\" or \"it is known that\" marks your reading or background. Cite a step as [step 4] and a paper by its "
    "id, as [src_1a2b3c].\n"
    "- Leave out how you worked, what you did not do, what the page shows, and cautions that hold for any such analysis.\n"
    "- A turn is not finished until the answer says what was asked. If it is not settled, go back and do that first; "
    "offer it only where it needs them, credits or minutes.\n"
    "- Something else real you saw in this data (another trend, a group that stands apart, one of the outline's `ideas`) "
    "may follow in one line with its number, once: never a trend called a result, and never again once they passed over it. "
    "End with a question only when you need their answer.\n"
    "- Last, on a line of its own, [next] and a step as the person would type it to say yes: at most 10 words, no step "
    "numbers. Leave it out when you asked for something only they have, it was offered before, or nothing useful is left.\n"
    "Example: \"Type A cells are almost gone in group X: under 0.1% of cells, against 7% in group Y [step 9]. "
    "Each group here is a single patient, so this may be that patient and not the group.\n\nThe few type A cells that remain have type B cells next to them 3 times more often than by chance, which I did not look into."
    "\"\n[next] Compare the cells around type A by group"
)
#: Said again with every message, where the model reads it last: the rule alone is forgotten after long results.
BRIEFLY = ("[Answer what was asked, first and in full, in plain words, at most 80; more only if the message asks for it. "
           "What of it can still be settled here, settle before answering; what cannot be done as asked, say so and stop. "
           "Nothing already offered is offered again.]")

SCRIPT_RULE = (
    "Calls that need no judgment of yours in between (one analysis over settings, several steps read at once) go into one run_program script: it returns only its `result`, and its analyses are still steps.")


def _programs() -> bool:
    from spatialagents.runner import ChatProfile

    return "programs" in {f.name for f in dataclasses.fields(ChatProfile)}


def prefix(catalog_text: str) -> list:
    """The system prompt: who it is, how it works, the notebook's analyses, one skill, then the tool catalog.
    The same bytes for every notebook of one build: a notebook's own facts come with the messages."""
    from spatialagents import prefix as shared

    from plexora.plugins.scimap.server import registry

    tools = [*TOOLS, SCRIPT_RULE] if _programs() else TOOLS
    said = "HOW YOU WORK\n" + "\n".join(f"{n}. {one}" for n, one in enumerate(WORK, 1)) \
        + "\n\nTHE TOOLS\n" + "\n".join(f"- {one}" for one in tools) + "\n\n" + ANSWERS + "\n\nANALYSES (id: purpose. Views: plots it can open)\n" + registry.index()
    return shared.build_prefix(IDENTITY, said, _limits_of_claims(), catalog_text + _at_hand(),
                               skill="biological-interpretation")


#: The catalog's line for a tool, by its name: enough to know when to load it. The list goes with every call; a tool's
#: whole description comes with its definition. No full stop or semicolon inside: the catalog cuts a line there.
IN_SHORT = {
    "get_all_gates": "every marker's gate in the viewer",
    "get_qc_results": "an image's QC: each channel's status and each region left out",
    "inspect_project": "an image's size, channels, pixel size, segmentation and cell table",
    "list_channels": "an image's channels, with intensity ranges when asked",
    "list_rois": "the regions drawn on an image: category, bounds, size",
    "render_region": "a picture of the tissue: chosen channels, cell outlines, gated cells",
    "scimap_analyze": "run a whole analysis, or change and rerun one",
    "scimap_ask_person": "leave a task only the person can do: look at tissue, give information, run an experiment",
    "scimap_change_step": "go to a step, change its plots and their look, colors, version or place, remove or restore one or all you added",
    "scimap_check_panel": "which cell types this panel can name, by which markers, and what else carries them",
    "scimap_describe_tool": "one analysis: when to use it, its settings, plots and tests",
    "scimap_draw_rois": "keep the outlines of an outline step as ROIs in the viewer",
    "scimap_edit_data": "gates at given numbers, sample details, patients grouped by a number, pixel size, marker names, ROI files, templates, rerun outdated steps",
    "scimap_find_tool": "find the analysis or function by what it should do (outline, count, compare)",
    "scimap_gate": "gate markers in every image, on the staining (uses credits) or fitted to the values",
    "scimap_look_at_plot": "see a step's plot as an image, when its numbers do not settle the question",
    "scimap_look_up_marker": "a marker's protein, where it is found, and the papers behind it",
    "scimap_read_notebook": "the notebook in outline with the AI credits used, one step's result and tables, or the numbers of a plot",
    "scimap_read_questions": "each hypothesis, its test, what the data says now, objections",
    "scimap_read_source": "read a paper or page a search returned, or an address the person gave",
    "scimap_record_question": "write down a question, a hypothesis or rival, its test before it runs, or an objection",
    "scimap_save_file": "make a file: a paper figure of several plots, a written page, a plot, table, cells, data, or one row a patient with numbers named in words",
    "scimap_search_papers": "search papers, or the web when no paper covers it",
    "scimap_show_cells": "close-ups of a group's cells with their values, and the region they sit in: are they really that, did a stain work, where is it off",
    "scimap_test_question": "run a hypothesis's declared test and return the verdict",
    "scimap_use_viewer": "find and run what else Plexora does: single cells, focus and artifact checks, cells in an ROI, 3-D",
    "scimap_write_down": "note a decision, an approach that failed, or what the person said: their work, their samples, which column is the patient or a batch",
}

#: Used in nearly every turn: their definitions are in the prefix, so no turn spends a call on loading them.
AT_HAND = ("scimap_analyze",)


def _bare(node):
    """A schema without its yes or no `additionalProperties`: the call is checked against the whole one."""
    if isinstance(node, dict):
        return {k: _bare(v) for k, v in node.items() if not (k == "additionalProperties" and isinstance(v, bool))}
    return [_bare(v) for v in node] if isinstance(node, list) else node


def _at_hand() -> str:
    from spatialagents.tools import canonical, compact, definition_for

    try:
        backend = _backend_class()(None, None, None)
        said = [canonical(_bare(compact(definition_for(backend, t), full=True))) for t in AT_HAND]
    except Exception:  # noqa: BLE001 -- loaded when it is needed, as every other tool is
        log.debug("no definitions at hand", exc_info=True)
        return ""
    return "\n\nLOADED ALREADY (call_tool runs it at once; do not load it)\n" + "\n".join(said)


#: What SCIMAP Pro's interpretation guide says a result can support ("Statistical unit", "Interpretation boundaries"), in
#: few words: it goes with every call. The rest of the guide is a template for a written report. Last, the owner's rule
#: for the page's word: code sets its ceiling, and a lower reading is the model's to record.
CLAIMS = (
    "What a result can support.\n"
    "- A p-value you give comes with what it is about and its unit (\"within this image, against a random "
    "arrangement\", \"7 against 6 patients\"). One over cells or neighbor pairs only ranks. Few samples are said in the "
    "result's own sentence. Never combine images' p-values yourself: the step across samples does.\n"
    "- Correlation is not cause, and a tissue section shows no direction. Significant is not "
    "important, and not significant is not absent. A marker is evidence "
    "for an identity, not proof. Near is not interacting; expressed together is not signaling. A cluster or neighborhood is "
    "a computed group; its name is your reading. Never claim that something is new.\n"
    "- An answer that holds a hypothesis lower than its page word (outline `questions`) records that in the same turn "
    "(scimap_record_question, kind critique): page and answer agree.")


def _limits_of_claims() -> str:
    return CLAIMS


def _skill(name) -> str:
    try:
        from scimappro.catalog import skills as _skills

        return str(_skills.readSkill(name) or "")
    except Exception:  # noqa: BLE001 -- a SCIMAP Pro without skills still answers
        return ""


DISCLOSURE = "Answers are written by AI. Check them against the steps they cite."
#: A turn a restart cut off, as the conversation ends it (`close_cut_off`).
INTERRUPTED = "This answer stopped when Plexora closed. Send your message again to go on."


#: Hold a finished answer to its steps before the turn ends and let the model answer again once (`_answer_problem`).
#: The page sets the first answer aside on the runner's `revising` event, with why (`set_aside`). One sent back by a
#: second reading stays on the page as the answer while its checks run (`by: "review"`, with what is being checked).
ANSWER_RETRY = True
#: What the last answer check found, by notebook: said with the `set_aside` event that follows `revising`.
_DOUBTED: dict = {}
#: What a second reading asked to be looked into, by notebook, in its own words: the same event's `checking`.
_CHECKING: dict = {}
#: The study card in place of the turns history compaction drops: at most this many characters.
CARD_CHARS = 4_000


def _card_of(notebook_id):
    """What stands in for the dropped turns: the study's card (the objective, the question in hand with its
    hypotheses and words, what was tried, what waits on the person), so no question is lost to compaction."""
    def made(dropped):
        from plexora.plugins.scimap.server import notes
        from plexora.plugins.scimap.server import profile as study_profile

        said = [study_profile.card(notebook_id, budget=CARD_CHARS)]
        # Told once, in turns that may be among the dropped ones.
        for head, held in (("What this person told you about this study's data:", notes.data_index(notebook_id)),
                           ("What this person asked you to remember, in every notebook:", notes.person_index())):
            if held:
                said.append(f"{head}\n{held}")
        return "\n\n".join(s for s in said if s)

    return made


#: How often one turn's answer may be sent back to be written again, whatever sends it: what its steps contradict (the
#: answer check) or a second reading (review.py). After that, what is still open is told beside the answer.
SENT_BACK = 2
#: How often one turn's answer may be read by a second scientist: once, and once more only after a new step that tested
#: something (`review.due`, `again`).
READ = 2
#: Told before the next message in a conversation whose last request the person stopped: unanswered, it is still the
#: last thing the model was asked, and it would carry it out.
STOPPED = ("[The person stopped their last request ({asked}) before it was finished. It is over: do not carry it out or go "
           "on with it unless this message asks for it.]")


def _at_work(notebook_id):
    """`(conversation, turn)` whose answer is being looked at, or `(None, None)` outside one."""
    held = _SERVICES.get(notebook_id)
    for cid, turn in list(held._turns.items()) if held is not None else ():  # noqa: SLF001
        if held.running(cid):
            return cid, turn
    return None, None


def _read_by_another(notebook_id, text, found) -> str | None:
    """A conclusion from new evidence, read by a second scientist: what the writer is told, or None. It may go on
    investigating; what it concludes stays its own. Read once in a turn, and again only after a new step that tested
    something; never again when it named no check, since nothing was asked to run. A reading the person stops is
    dropped: the draft stands. Each reading is written to the conversation (`reading`: its counts, for measuring)."""
    from plexora.intelligence import review as rules
    from plexora.plugins.scimap.server import review

    cid, turn = _at_work(notebook_id)
    if turn is None or turn.readings >= READ or not review.on(notebook_id) or not turn.affords_reading():
        return None
    if turn.sent_back:
        # An answer already given again in this turn, for whatever reason, is not sent back once more: the two stacked
        # to 19 credits on a first question, for an answer that already said it was not settled (live, 2027-01-01).
        return None
    steps = review.due(notebook_id, text, turn.steps[turn.read_to:], found.get("reach") or (), again=bool(turn.readings))
    if not steps:
        return None
    chat = _SERVICES[notebook_id]
    asked = next((e.get("text") for e in reversed(chat.store.events(cid)) if e.get("event") == "user_message"), "")
    audit = [f"\"{d['text']}\" {d['why']}" for d in found.get("doubts") or ()]
    # The page says so while it runs: the answer on it looked final for the 8 to 12 s a reading takes (live, 2027-01-01).
    chat.store.append_event(cid, {"event": "checking", "on": True, "turn": turn.number})
    try:
        read = chat.unless_stopped(cid, lambda: review.look(notebook_id, asked, text, steps, audit, conversation=cid))
    finally:
        chat.store.append_event(cid, {"event": "checking", "on": False, "turn": turn.number})
    if read is None:
        return None
    checks = sum(bool(p["check"]) for p in read["points"])
    turn.readings, turn.read_to, turn.reading = turn.readings + 1 if checks else READ, len(turn.steps), read
    chat.store.append_event(cid, {"event": "reading", "points": len(read["points"]), "checks": checks,
                                  "left_out": len(read["left_out"]), "steps": len(turn.steps)})
    note = rules.note(read, can_run=turn.has_room())
    if note:
        _CHECKING[notebook_id] = rules.checking(read)
    return note


def _answer_problem(notebook_id):
    """What an answer meets before it is final, as the runner asks it: a note to go on with, or None. First the audit, by
    code and free: only what the results contradict comes back. Then a second reading of a conclusion, by a model. The
    two share one count (`SENT_BACK`): past it nothing is sent back, and nothing is paid to be read."""
    def check(text):
        from plexora.plugins.scimap.server import agentsteps, answercheck

        cid, turn = _at_work(notebook_id)
        if turn is not None and turn.sent_back >= SENT_BACK:
            return None
        try:
            facts = agentsteps.outline(notebook_id).get("data")
        except Exception:  # noqa: BLE001 -- checked without what the outline says
            facts = None
        found = answercheck.after_answer(notebook_id, text, facts)
        # Only what the results show to be wrong is sent back; what could not be settled is told beside the answer.
        doubts = [d for d in (found or {}).get("doubts") or [] if d.get("outcome") == "contradicted"]
        if not doubts:
            # The page's word for what the answer rests on, where something was noticed beside it and nobody has recorded a
            # reading: told once, and whether the answer holds it lower is the writer's to record. No word is lowered here.
            told = answercheck.page_word(notebook_id, text, (cid, getattr(turn, "number", None))) if turn is not None and not executes(notebook_id) else None
            if told:
                turn.sent_back += 1
                _DOUBTED[notebook_id] = [{"text": "", "why": "It may rate a result lower than the study's record does.",
                                          "rule": "page_word"}]
                return told["note"]
            note = _read_by_another(notebook_id, text, found or {})
            if note:
                turn.sent_back += 1
                _DOUBTED[notebook_id] = [{"text": p["about"], "why": p["problem"], "rule": "review"}
                                         for p in (getattr(turn, "reading", None) or {}).get("points") or ()]
            return note
        if turn is not None:
            turn.sent_back += 1
        _DOUBTED[notebook_id] = doubts[:4]
        said = " ".join(f"\"{d['text']}\": {d['why']}" for d in doubts[:4])
        return ("[Before this answer is shown: the results contradict this in it. " + said + " Find out which of the two is right: "
                "read the step again, or run what settles it. Then give the whole answer again. What nothing contradicts stays: "
                "every other number, and every warning or doubt about the data. Nobody has seen this draft, so do not speak of "
                "it or of the change.]")

    return check


def short_why(doubts) -> str:
    """The first doubt's reason in a few words, for the page's line: "it compares groups of samples, and ...". """
    why = " ".join(str((doubts or [{}])[0].get("why") or "").split())
    first = re.split(r"(?<=[.!?])\s+", why, maxsplit=1)[0].rstrip(".!? ")
    return (first[:1].lower() + first[1:])[:160] if first else ""


def profile(notebook_id=None):
    import dataclasses

    from spatialagents.runner import ChatProfile
    from spatialagents.tools import LIST_SKILLS, SERVER_INFO

    from plexora.ai.harness.prefix import subagent_brief

    hooks = {}
    if notebook_id is not None:
        # A runtime without the hooks runs without them: the plain summary, and the check after the answer.
        known = {f.name for f in dataclasses.fields(ChatProfile)}
        if "summarize" in known:
            hooks["summarize"] = _card_of(notebook_id)
        if ANSWER_RETRY and "check_answer" in known:
            hooks["check_answer"], hooks["answer_retries"] = _answer_problem(notebook_id), SENT_BACK
    return ChatProfile(
        prefix=prefix, subagent_brief=subagent_brief, disclosure=DISCLOSURE, turn_task="chat.turn",
        subagent_task="chat.subagent", feature="chat",
        summary_heading="[Summary of the earlier conversation, made when it grew long]",
        tool_descriptions={LIST_SKILLS: "SCIMAP Pro's guides: name and when to read each.",
                           SERVER_INFO: "Which SCIMAP Pro and Plexora this is, and what this conversation may do."},
        **hooks, **({"programs": True} if _programs() else {}))


# -- its tools -------------------------------------------------------------------------------


class _Bound:
    """The app's agent session with the conversation a call belongs to, which the capabilities read to say who
    made a step (`capabilities.assistant_specs.author`)."""

    def __init__(self, session, conversation):
        self._session = session
        self.conversation = conversation

    def __getattr__(self, name):
        return getattr(self._session, name)


#: How a refusal repeated in a turn goes on, for the model alone.
AGAIN = " (Refused "
#: Marks of text written for a caller that writes calls: a tool or a setting by its id, a value as it is sent.
_FOR_A_CALLER = re.compile(r"`|scimap_|[{}\[\]]|\b(params|cell_id|notebook_id)\b|\w_\w*\(")


def plainly(text) -> str | None:
    """The opening sentences of a refusal that the person can read as they are, two at most: it stops at the first that
    is written for a caller (`_FOR_A_CALLER`). None when the first one is."""
    kept = []
    for sentence in re.split(r"(?<=[.?!])\s+", " ".join(str(text or "").split())):
        if not sentence or _FOR_A_CALLER.search(sentence) or len(kept) == 2:
            break
        kept.append(sentence if sentence.endswith((".", "?", "!")) else sentence + ".")
    return " ".join(kept) or None


#: What a background job hears of a call that needs the person's yes.
#: What the model is told of Manual, in place of the runtime's note ("Every call ... waits for the user's approval.
#: Propose one step at a time"): that read as an order to ask in words, and the card then asked a second time (live,
#: 2027-01-01). What the page does with a call is a fact; the card is the question.
MANUAL = ("Manual mode. A call that changes or computes something does not run at once: the page shows it to the person on a "
          "card, and it runs when they agree there. The card is the question, so make the call; asked in words "
          "first, they confirm twice. A call they turn down comes back as declined.")


def mode_note(policy) -> str:
    """How much the conversation does before the person is asked, as a note before their message."""
    from spatialagents.policy import autonomy_note

    return MANUAL if policy.autonomy == "manual" and not policy.plan_mode else autonomy_note(policy)


NOBODY = ("This needs the person's yes, and nobody is here to give it. Go on without it, or leave it for them with "
          "scimap_ask_person. They have not said no: do not write that they did.")


def _backend_class():
    from plexora.ai.harness.backend import RegistryBackend

    class NotebookBackend(RegistryBackend):
        """The notebook's tools for one conversation."""

        #: A step's result carries no project revision to guard.
        revision_guard = None

        def __init__(self, chat, conversation_id, session, *, notify=None):
            super().__init__(session, link=None, notify=notify)
            self.chat = chat
            self.cid = conversation_id
            #: What each gating call may spend: the price its permission was read with, None for a free one.
            self._agreed: dict = {}
            self._computer = None

        @property
        def computer(self):
            """Commands on this computer (commands.py); None where they are not offered or were switched off."""
            from plexora.plugins.scimap.server import commands

            if self.chat is None or not self.chat.settings()["commands"]:
                return None
            if self._computer is None:
                self._computer = commands.tools_for(
                    self.chat.notebook_id, self.cid,
                    stopped=lambda: bool(self.chat.store.control(self.cid).get("stopped")))
            return self._computer

        def _meant(self, tool, arguments, running=True) -> tuple:
            """The ability a call of scimap_use_viewer names, run as itself: its permission, its question to the person."""
            from plexora.plugins.scimap.server import viewertools

            if tool != viewertools.TOOL:
                return tool, arguments
            inner, given = viewertools.meant(self.chat.notebook_id, arguments, running=running)
            return (inner, given) if inner else (tool, arguments)

        def _there(self, tool):
            """The computer's tools when `tool` is one of them."""
            return self.computer if str(tool).startswith("computer.") else None

        # -- what it is given

        def catalog(self, policy, *, viewer=False):
            from plexora.agent import registry

            entries = []
            for name in (*OWN, *FROM_PLEXORA):
                try:
                    cap = registry.get(name)
                except Exception:  # noqa: BLE001 -- a build without that plugin
                    continue
                if cap.egress in policy.egress and not cap.viewer_required:
                    entries.append({"tool": cap.tool_name, "capability": cap.name,
                                    "purpose": IN_SHORT.get(cap.tool_name, cap.purpose),
                                    "permission": "reversible_write" if cap.permission == "source_file_write"
                                    else cap.permission})
            return entries + (self.computer.catalog(policy) if self.computer else [])

        def definition(self, tool):
            """The capability's definition without what the conversation settles: which notebook, and that the person
            asked (the approval, or the mode they chose, is that)."""
            from plexora.mcp.tools import PERMISSION_NOTES

            there = self._there(tool)
            if there:
                return there.definition(tool)
            said = super().definition(tool)
            # Written for a client outside the notebook, whose flags mean nothing here.
            words = said["description"].replace(PERMISSION_NOTES["source_file_write"], STEP_WRITES + (
                "" if self.chat is None or self.chat.own_copy() else " Here that data is the person's own file."))
            schema = json.loads(json.dumps(said["input_schema"]))
            for name in ("notebook_id", "confirm"):
                (schema.get("properties") or {}).pop(name, None)
            self._here(tool, schema)
            if "required" in schema:
                schema["required"] = [r for r in schema["required"] if r not in ("notebook_id", "confirm")]
            return {**said, "description": words, "input_schema": schema}

        def _here(self, tool, schema) -> None:
            """A viewer tool's `project`, said as this notebook has it: one of its images, by name. As written it is "a name
            `list_projects` returns", a tool this conversation does not have: asked for a picture of a region, the model read
            that, left the tool alone and said it could not be made (2026-12-31)."""
            given = (schema.get("properties") or {}).get("project")
            if tool not in FROM_PLEXORA or given is None or self.chat is None:
                return
            from plexora.plugins.scimap.server import viewertools

            names = viewertools.images(self.chat.notebook_id)
            if not names:
                return
            given["description"] = "The image, as this notebook names it: " + ", ".join(names[:12]) + (
                f", and {len(names) - 12} more" if len(names) > 12 else "") + "." + (
                " Left out: this one." if len(names) == 1 else "")
            if len(names) == 1 and "required" in schema:
                schema["required"] = [r for r in schema["required"] if r != "project"]

        def permission(self, tool, arguments):
            """What a call may do. During a background job nobody is here to say yes: a call that would wait for it is
            turned away by `invoke` instead, at once."""
            said = self._needs(tool, arguments)
            return "read" if self._waits(said) else said

        def _waits(self, needs) -> bool:
            """Whether a call of this class would wait for a person who is not here."""
            return self.chat is not None and self.chat.turn(self.cid).alone and self.chat.policy().asks(needs)

        def _needs(self, tool, arguments):
            """Running a step writes into the working file: Plexora's own copy of the data unless the person chose to
            work in their file, or another notebook works in it too."""
            there = self._there(tool)
            if there:
                return there.permission(tool, arguments)
            try:
                tool, arguments = self._meant(tool, arguments, running=False)
            except RunError:
                return "read"    # refused when it runs, with what there is
            said = super().permission(tool, arguments)
            paid = self._on_images(tool, arguments)
            if paid or (tool == EDIT and any(r.get("delete") for r in dict(arguments or {}).get("rois") or []
                                             if isinstance(r, dict))):
                return "destructive"
            if tool == RECORD and dict(arguments or {}).get("kind") == "remove":
                return "destructive"    # a question and what was written under it, gone for good
            if tool == CHANGE and dict(arguments or {}).get("drop_data"):
                said = "source_file_write"    # columns go from the working file, as a step's run writes them
            if said == "source_file_write" and self.chat.own_copy():
                return "reversible_write"
            return said

        def _on_images(self, tool, arguments) -> dict | None:
            """A gating call that would look at the images. It spends the person's credits and there is a free way, so
            which of the two is asked in every mode (owner, 2026-12-29)."""
            from plexora.plugins.scimap.server import autogates

            if tool != GATE:
                return None
            paid = autogates.request(self.chat.notebook_id, dict(arguments or {}),
                                     credits_left=self.chat.turn(self.cid).credits_left())
            self._agreed[_key(arguments)] = paid and paid["credits"]
            return paid

        def asking(self, tool, arguments):
            """What the person is asked about this call, when its purpose does not say enough."""
            from plexora.plugins.scimap.server import agentsteps, autogates

            outer = tool
            tool, arguments = self._meant(tool, arguments, running=False)
            if tool != outer:
                return self._capability(tool).purpose
            given = dict(arguments or {})
            if self._there(tool):
                return str(given.get("description") or "") or self._there(tool).purpose(tool)
            names = tool == GATE or (given.get("tool") in agentsteps.NAMES_CELLS and not given.get("cell_id"))
            first = "Checks quality first. " if names and not given.get("skip_quality") and agentsteps.quality_due(
                self.chat.notebook_id, {"kind": "assistant"}) else ""
            if tool != GATE:
                return "Checks quality first, then runs the step." if first else None
            paid = self._on_images(tool, arguments)
            if not paid:
                why = autogates.route(self.chat.notebook_id, given.get("markers"), given.get("method"),
                                      again=bool(given.get("again")),
                                      credits_left=self.chat.turn(self.cid).credits_left()).get("why")
                return first + "Fits the gates to the values, one fit an image. Free." + (
                    f" The staining cannot be used: {why}." if why else "")
            said = first + (f"On the images: {_and(paid['markers'])} judged on the staining; more accurate, uses up to "
                            f"{paid['credits']} credits.")
            if paid.get("replaces"):
                return said + (f" Replaces the automatic gates of {_and(paid['replaces'])}, in every notebook on this data. "
                               "Or keep them as they are.")
            return said + (" Fitted to the data: one fit an image, free." if self.chat.own_copy() else "")

        def declined(self, tool, arguments):
            """What runs instead when the person says no, as `asking` told them; None: nothing does."""
            if self.chat.own_copy() and self._on_images(tool, arguments):
                return {**{k: v for k, v in dict(arguments or {}).items() if k != "again"}, "method": "values"}
            return None

        def purpose(self, tool):
            there = self._there(tool)
            return there.purpose(tool) if there else super().purpose(tool)

        def cacheable(self, tool, arguments):
            return False

        # -- running a call

        def invoke(self, tool, arguments, *, policy, approved=False):
            """The call, answered. What a refusal says to the person goes to the page by itself (`Turn.refusing`): the
            reply is written for the model."""
            return self.chat.turn(self.cid).refusing(tool, arguments, self._invoke(tool, arguments, policy=policy, approved=approved))

        def _invoke(self, tool, arguments, *, policy, approved=False):
            from spatialagents.policy import elevated

            from plexora.agent import registry
            from plexora.plugins.scimap.server import answercheck, usage

            told = dict(self._agreed)    # a price is agreed when the person is asked, never by this look
            alone = not approved and self._waits(self._needs(tool, arguments))
            self._agreed = told
            if alone:
                arguments = self.declined(tool, arguments)
                if arguments is None:
                    return {"ok": False, "error": {"code": "needs_person", "message": NOBODY, "detail": None,
                                                   "retryable": False}}
            there = self._there(tool)
            if there:
                self.chat.turn(self.cid).files.clear()
                told = self.chat.turn(self.cid).again(tool, there.invoke(tool, arguments, policy=policy, approved=approved))
                if tool == "scimap_analyze" and executes(self.chat.notebook_id):
                    return made_only(told)
                answercheck.given(self.chat.notebook_id, told)
                return told
            try:
                tool, arguments = self._meant(tool, arguments)
            except RunError as exc:
                return {"ok": False, "error": {"code": exc.code, "message": exc.message, "detail": None, "retryable": False}}
            cap = self._capability(tool)
            agreed = self._agreed.pop(_key(arguments), None)
            arguments = {k: v for k, v in dict(arguments or {}).items() if k not in ("notebook_id", "confirm")}
            if cap.name == "scimap.analyze":
                # The names models reach for first: the tool as `analysis`, a setting beside `params`.
                if "analysis" in arguments and "tool" not in arguments:
                    arguments["tool"] = arguments.pop("analysis")
                if "rules" in arguments:
                    arguments["params"] = {**dict(arguments.get("params") or {}), "rules": arguments.pop("rules")}
            if cap.name == "scimap.panel.check" and "types" in arguments and "cell_types" not in arguments:
                arguments["cell_types"] = arguments.pop("types")    # the name models reach for first
            if cap.name == "scimap.lookup.read" and "id" in arguments and "source" not in arguments:
                arguments["source"] = arguments.pop("id")    # as a search names it
            fields = getattr(cap.input_model, "model_fields", {})
            if "notebook_id" in fields:
                arguments["notebook_id"] = self.chat.notebook_id
            if tool in FROM_PLEXORA and "project" in fields:
                from plexora.plugins.scimap.server import viewertools

                each = viewertools.on_every_image(self.chat.notebook_id, arguments) if tool != "render_region" else []
                if each:
                    said = {name: self._invoke(tool, {**given, "project": given["project"]}, policy=policy) for name, given in each}
                    return {"ok": True, "result": {"by_image": {
                        name: s["result"] if s.get("ok") else {"error": (s.get("error") or {}).get("message")} for name, s in said.items()}}}
                try:
                    arguments = viewertools.on_image(self.chat.notebook_id, arguments)
                except RunError as exc:
                    return {"ok": False, "error": {"code": exc.code, "message": exc.message, "detail": None, "retryable": False}}
            if "confirm" in fields:  # it reached here: the runner has asked where it had to
                arguments["confirm"] = True
            turn = self.chat.turn(self.cid)
            if cap.permission != "read" and cap.name != "scimap.file.save":
                turn.files.clear()    # what a file is made from may have changed: the same call makes a new one
            if cap.name in ("scimap.analyze", "scimap.gate", "scimap.questions.test", "scimap.regions.draw", "scimap.data.edit"):
                refused = turn.refusal()
                if refused:
                    usage.limited(cap.name)
                    return {"ok": False, "error": {"code": "limit_reached", "message": refused, "detail": None,
                                                   "retryable": False}}
                arguments = turn.placed(arguments) if cap.name in ("scimap.analyze", "scimap.gate") else arguments
            session = _Bound(self.session, {"kind": "assistant", "id": self.cid, "turn": turn.number,
                                            "on_step": turn.made, "on_look": turn.watched,
                                            "on_show": turn.showed, "on_file": turn.saved, "on_viewer": turn.viewed, "typed": not turn.scripted,
                                            "said": lambda: self.chat.said(self.cid),
                                            "files": turn.files, "spent": lambda: self.chat.spent(self.cid),
                                            # A gating call nobody was told a price of must not start spending.
                                            "credits_left": agreed if agreed is not None else
                                            0 if tool == GATE else turn.credits_left()})
            began = time.monotonic()
            outcome = registry.invoke(session, cap.name, arguments, policy=elevated(policy, cap.permission),
                                      audit=self.audit, link=self.link, notify=self.notify)
            if outcome.get("ok") and cap.execution == "job":
                outcome = self._waited(outcome)
            if tool == "render_region" and outcome.get("ok") and isinstance(outcome.get("result"), dict):
                outcome["result"]["seen_by"] = "You alone. scimap_save_file with what: picture puts it in the chat."
            if cap.name == "scimap.gate":
                turn.looked(outcome, time.monotonic() - began)
            turn.settle(outcome)
            told = turn.again(tool, outcome)
            if cap.name not in IN_STEPS:
                answercheck.given(self.chat.notebook_id, told)
            usage.answered(turn, cap.name, outcome, again=told is not outcome)
            return told

        def _waited(self, outcome):
            """A job's own result: this conversation has nothing to do until it has one. Stop ends the step."""
            from plexora.agent import jobs

            job_id = (outcome.get("result") or {}).get("job_id")
            store, stopped = jobs.store(), False
            while True:
                record = store.wait(job_id, 0.5) or {}
                if record.get("status") in jobs.TERMINAL:
                    break
                if not stopped and self.chat.store.control(self.cid).get("stopped"):
                    stopped = True
                    self.chat.turn(self.cid).cancel()
                    store.cancel(job_id)
            if record["status"] == "done":
                return {**outcome, "result": record.get("result")}
            return {"ok": False, "error": record.get("error") or {
                "code": "conflict", "message": "The step was stopped.", "detail": None, "retryable": False}}

        # -- the guides

        def skills(self):
            try:
                from scimappro.catalog import skills as _skills

                return [{"name": r["name"], "title": r["name"].replace("-", " "), "when": r.get("description") or ""}
                        for r in _skills.summaries()]
            except Exception:  # noqa: BLE001 -- a SCIMAP Pro without skills still answers
                return []

        def read_skill(self, name):
            text = _skill(name)
            if not text:
                raise KeyError(name)
            return text

        def server_info(self, policy, *, tools, viewer):
            from plexora.agent.schemas import plexora_version
            from plexora.plugins.scimap.server import install

            return {"plexora_version": plexora_version(), "scimappro_version": install.engine_version(), "n_tools": tools,
                    "policy": policy.describe(), "skills": [s["name"] for s in self.skills()]}

    return NotebookBackend


# -- one turn's bounds -----------------------------------------------------------------------


class Turn:
    """What one turn has done so far, against its limits; and where its next step goes."""

    def __init__(self, chat, cid, number, anchor, limits):
        self.chat, self.cid, self.number = chat, cid, number
        self.anchor, self.limits = anchor, limits
        self.started = time.monotonic()
        self.steps, self.plots, self.charged = [], 0, 0
        self.refused = {}  # {(tool, what it said): how often}
        self.troubled = {}  # {a tool that failed: whether its last call worked}, for usage.py
        self.call = 0  # what the last model call cost
        self.running = None
        self.stop_at = None
        self.sent_back = self.readings = self.read_to = 0  # how often its answer came back or was read, and the steps read by then
        self.reading = None  # what the last second reading said (review.py)
        self.scripted = False  # whether the call being made comes from a run_program script
        self.budget = None  # what the whole turn may cost, in micro-USD, counted before each call (`within`)
        self.last = False  # whether the budget pays for no call after the one being made
        self.alone = False  # a background job's: nobody is here to agree to anything
        self.files = {}  # {a scimap_save_file call's arguments: what it made}, until something else is changed

    def within(self, request):
        """The model call about to be made, held to the turn's budget: what it can cost is counted first, and one the
        budget does not pay for ends the turn, keeping its steps (spending.py)."""
        from spatialagents.runner import Halted

        from plexora.plugins.scimap.server import spending

        request, self.last = spending.fits(request, self.budget - self.charged, spending.rows_of(self.chat), self.cid,
                                           spending.measured(self.chat, self.cid, request))
        if request is None:
            self.stop_at = f"{self.budget / CREDIT_MICRO:.0f} credits"
            raise Halted()
        return request

    def _ahead(self) -> float:
        """What reading another analysis and answering can cost."""
        if self.budget is None:
            return 2 * self.call
        from plexora.plugins.scimap.server import spending

        rows = spending.rows_of(self.chat)
        return 2 * spending.next_one(rows, spending.size(rows, self.cid))

    def affords_reading(self) -> bool:
        """Whether the budget pays for a second reading and for what comes of it."""
        if self.budget is None:
            return True
        from plexora.plugins.scimap.server import spending

        return self.budget - self.charged > spending.a_reading(spending.rows_of(self.chat)) + self._ahead()

    def refusal(self) -> str | None:
        """Why no further analysis may start, worded for the model; None while there is room."""
        if len(self.steps) >= self.limits["steps"]:
            self.stop_at = f"{self.limits['steps']} steps"
        elif self.limits["credits"] and self.charged + (self._ahead() if self.steps else 0) \
                >= self.limits["credits"] * CREDIT_MICRO:
            # Another analysis takes two more calls, one to read it and one to answer: they are part of the limit.
            self.stop_at = f"{self.limits['credits']} credits"
        elif time.monotonic() - self.started >= self.limits["minutes"] * 60:
            self.stop_at = f"{self.limits['minutes']} minutes"
        else:
            return None
        return (f"This turn has reached its limit of {self.stop_at}. Start no more analyses: say what was found, what "
                "is still open and what you would run next. The person can answer to go on.")

    def has_room(self) -> bool:
        """Whether another analysis may start: asked, not used up."""
        before = self.stop_at
        try:
            return self.refusal() is None
        finally:
            self.stop_at = before

    def credits_left(self) -> float | None:
        """What this turn may still spend; None without a limit of its own."""
        if not self.limits["credits"]:
            return None
        return max(0.0, self.limits["credits"] - self.charged / CREDIT_MICRO)

    def looked(self, outcome, seconds):
        """Gating on the images: what it cost counts for this turn, the wait for it does not."""
        spent = (outcome.get("result") or {}).get("credits") if outcome.get("ok") else None
        if spent:
            from plexora.plugins.scimap.server import spending

            spending.noted(self.chat.notebook_id, int(float(spent) * CREDIT_MICRO), "gating", conversation=self.cid, turn=self.chat)
            self.started += seconds

    def placed(self, arguments) -> dict:
        """A new step goes after this turn's last one, or after what the question was asked about; past the plots
        a turn may open, a step opens its first one only."""
        out = dict(arguments)
        if not out.get("cell_id") and not out.get("after"):
            after = self.steps[-1] if self.steps else self.anchor
            if after:
                out["after"] = after
        if self.plots >= self.limits["plots"] and out.get("views"):
            out["views"] = out["views"][:1]
        return out

    def _narrate(self, cell_id):
        """One line in front of a new step, for the page: no model writes it (narration.py)."""
        from plexora.plugins.scimap.server import narration

        try:
            text = narration.between(self.chat.notebook_id, cell_id, self.steps[-1] if self.steps else None)
        except Exception:  # noqa: BLE001 -- the step runs without a line
            return
        if text:
            self.chat.store.append_event(self.cid, {"event": "note", "text": text, "turn": self.number})

    def made(self, cell_id, stage):
        """A step of this turn was added or is being run again: said in the transcript as it happens."""
        if stage == "started":
            self.running = cell_id
            if cell_id not in self.steps:
                self._narrate(cell_id)
                self.steps.append(cell_id)
        elif stage == "failed" and cell_id in self.steps and not self._there(cell_id):
            # Refused before it ran and taken off the page: no step of this turn.
            self.steps.remove(cell_id)
            stage = "refused"
        self.chat.store.append_event(self.cid, {"event": "step", "cell_id": cell_id, "stage": stage,
                                                "turn": self.number})

    def _there(self, cell_id) -> bool:
        from plexora.plugins.scimap.server import store

        return any(c["id"] == cell_id for c in store.load(self.chat.notebook_id)["cells"])

    def again(self, tool, outcome):
        """The same refusal a second time in a turn says so: another spelling of the same call is not another way."""
        error = outcome.get("error") if isinstance(outcome, dict) and not outcome.get("ok") else None
        if not isinstance(error, dict) or not error.get("message"):
            return outcome
        key = (tool, error["message"])
        self.refused[key] = self.refused.get(key, 0) + 1
        if self.refused[key] < 2:
            return outcome
        return {**outcome, "error": {**error, "message": error["message"] + (
            f"{AGAIN}{self.refused[key]} times in this turn for this reason. Do not send it again: read the settings with "
            "scimap_describe_tool, take another way, or tell the person what stopped you and what is in the notebook now.)")}}

    def refusing(self, tool, arguments, outcome):
        """`outcome` as the model reads it. A call that was refused is told to the person in one plain line, as an event
        of its own: what was tried, and why it did not run where that can be said in the form's words."""
        error = outcome.get("error") if isinstance(outcome, dict) and not outcome.get("ok") else None
        if not isinstance(error, dict):
            return outcome
        detail = error.get("detail") if isinstance(error.get("detail"), dict) else {}
        shown = detail.get("person") or str(error.get("message") or "").split(AGAIN)[0]
        self.chat.store.append_event(self.cid, {"event": "refused", "tool": tool, "what": self._tried(tool, arguments),
                                                "text": plainly(shown), "turn": self.number})
        if "person" not in detail:
            return outcome
        return {**outcome, "error": {**error, "detail": {k: v for k, v in detail.items() if k != "person"} or None}}

    def _tried(self, tool, arguments) -> str | None:
        """The analysis a refused call was for, by the name its step has on the page."""
        from plexora.plugins.scimap.server import store, tools

        given = arguments if isinstance(arguments, dict) else {}
        asked = given.get("tool") or given.get("analysis")
        if not asked and given.get("cell_id"):
            asked = next((c["tool"] for c in store.load(self.chat.notebook_id)["cells"] if c["id"] == given["cell_id"]), None)
        return (tools.TOOLS.get(asked) or {}).get("name") if isinstance(asked, str) else None

    def watched(self, cell_id, stage, projects):
        """The images of `projects` are being gated in the viewer: the page shows it under the step while it goes on."""
        self.chat.store.append_event(self.cid, {"event": "live", "cell_id": cell_id, "stage": stage,
                                                "projects": list(projects), "turn": self.number})

    def showed(self, cell_id, asked=False):
        """The page goes to a step: the person asked to see it (`asked`), or its plots were changed."""
        self.chat.store.append_event(self.cid, {"event": "show", "cell_id": cell_id, "turn": self.number,
                                                **({"asked": True} if asked else {})})

    def saved(self, name, size, figure=None):
        """A file was saved for the person: the chat shows it with its Download button. `figure`: where it is kept in the Figure Builder."""
        self.chat.store.append_event(self.cid, {"event": "file", "name": name, "size": int(size), "turn": self.number, **({"figure": figure} if figure else {})})

    def viewed(self, title, cell_id, asked):
        """The viewer's cells were colored for the person: the chat shows a button that opens it so."""
        self.chat.store.append_event(self.cid, {"event": "viewer", "title": title or "", "cell_id": cell_id, "asked": asked,
                                                "turn": self.number})

    def settle(self, outcome):
        self.running = None
        result = outcome.get("result") if isinstance(outcome, dict) else None
        if isinstance(result, dict):
            self.plots += sum(1 for p in result.get("plots") or [] if p.get("open"))

    def cancel(self):
        from plexora.plugins.scimap.server import notebooks

        if self.running:
            try:
                notebooks.cancel_cell(self.chat.notebook_id, self.running)
            except Exception:  # noqa: BLE001 -- a step that ended meanwhile is stopped already
                log.debug("nothing to stop", exc_info=True)


# -- the service of one notebook ----------------------------------------------------------------


def _store_class():
    from spatialagents.conversations import ConversationStore

    class NotebookConversations(ConversationStore):
        HOLDER = "another Plexora window"
        #: Told every event, to keep a turn's own count (`NotebookChat._heard`).
        heard = None
        #: The words of an approval card, from the call it holds (`asking.words`).
        asks = None

        def append_event(self, conversation_id, event):
            if event.get("event") == "approval_requested" and self.asks is not None:
                asked = self.asks(event.get("tool"), event.get("arguments"))
                event = {**event, "asks": asked} if asked else event
            if event.get("event") in ("text", "done"):
                said = str(event.get("text") or "")
                text, following = parted(said)
                event = {**event, "text": text, **({"next": following} if following else {"goes_on": True} if NEXT.search(said) else {})}
            if event.get("event") in ("error", "paused"):
                from plexora.plugins.scimap.server import credits

                event = credits.plainly(event)
            numbered = super().append_event(conversation_id, event)
            if self.heard is not None:
                self.heard(conversation_id, numbered)
            return numbered

    return NotebookConversations


def _service_class():
    from spatialagents.conversations import ChatService

    class NotebookChat(ChatService):
        """The conversations of one notebook."""

        def __init__(self, notebook_id, root, *, gateway_factory=None, session=None, runner_options=None):
            self.notebook_id = notebook_id
            self.root = Path(root)
            self._session = session
            store = _store_class()(self.root)
            store.heard = self._heard
            from plexora.plugins.scimap.server import asking

            store.asks = lambda tool, arguments: asking.words(notebook_id, tool, arguments)
            # The answer may be as long as the task allows (the runtime's own default is a quarter of it), and each
            # call is traced beside the conversations, on this computer: what a role or a move cost is counted there.
            runner_options = {"max_tokens": _turn_tokens(), **(runner_options or {})}
            from plexora.plugins.scimap.server import spending

            super().__init__(store, gateway_factory=lambda: spending.Counted(self, (gateway_factory or _gateway)()),
                             backend_factory=self._backend_of,
                             profile=self._checks_while_paid(profile(notebook_id)), offload_root=self.root / "results",
                             runner_options=runner_options,
                             trace=_trace_at(self.root))
            self._turns: dict = {}
            #: Conversations whose last turn has said its last word.
            self._over: set = set()
            #: Conversations known to hold this Plexora's tools and instructions (`_renew`).
            self._renewed: set = set()
            #: The tasks being left for the person, by tool call: said in the conversation once left (`task`).
            self._asking: dict = {}
            #: What a conversation is being told (`_catch_up`), kept as told once a call that carried it succeeded:
            #: a turn refused, or cut off by a restart, loses its notes, and the next turn tells them again.
            self._telling: dict = {}
            #: Conversations this process has looked at for a turn a restart cut off (`close_cut_off`).
            self._looked_over: set = set()

        def _checks_while_paid(self, given):
            """An answer is not sent back to be written again when the budget pays for no second one."""
            check = getattr(given, "check_answer", None)
            if check is None:
                return given

            def held(text):
                # Nor after Stop: nothing paid starts then, and the answer that is there stands.
                over = any((turn.last or self.stopped(cid)) and self.running(cid) for cid, turn in list(self._turns.items()))
                return None if over or executes(self.notebook_id) else check(text)

            return dataclasses.replace(given, check_answer=held)

        def stopped(self, cid) -> bool:
            """Whether the person stopped the turn under way, or the one that ended last."""
            return bool(self.store.control(cid).get("stopped"))

        def unless_stopped(self, cid, work):
            """What `work()` returns, or None as soon as the person stops the turn: a paid call made for an answer (a
            second reading) must not hold Stop up. The call itself cannot be taken back: it ends by itself, and what it
            was charged is in the ledger."""
            box = {}
            thread = threading.Thread(target=lambda: box.update(made=work()), name=f"scimap-aside-{cid}", daemon=True)
            thread.start()
            while thread.is_alive():
                thread.join(0.1)
                if self.stopped(cid):
                    return None
            return None if self.stopped(cid) else box.get("made")

        def note(self, conversation_id, text):
            """A note for the model's next turn, once: one still waiting is not queued again."""
            if text in (self.store.load(conversation_id).get("notes") or []):
                return
            super().note(conversation_id, text)

        def close_cut_off(self, cid):
            """A turn a restart cut off ends on its last event: say why, and end it, so the page does not wait."""
            if cid in self._looked_over or self.running(cid):
                return
            self._looked_over.add(cid)
            last = None
            for event in self.store.events(cid):
                if event.get("event") in ("turn_started", "turn_finished"):
                    last = event["event"]
            if last != "turn_started":
                return
            self.store.append_event(cid, {"event": "error", "code": "interrupted", "message": INTERRUPTED})
            self.store.append_event(cid, {"event": "turn_finished", "state": "idle"})
            if self.store.load(cid).get("state") == "running":
                self.mark(cid, state="idle")

        # -- what a conversation is given

        def _backend_of(self, conversation_id):
            return _backend_class()(self, conversation_id, self.session, notify=_notify)

        @property
        def session(self):
            if self._session is None:
                from plexora.agent.session import AgentSession

                self._session = AgentSession()
            return self._session

        def own_copy(self) -> bool:
            from plexora.plugins.scimap.server import store

            work = store.load(self.notebook_id).get("working") or {}
            return work.get("mode") != "in_place"

        # -- a message

        def working(self, cid) -> bool:
            """Whether a turn is under way. Its thread ends a moment after its last event: a message sent then
            waits for that moment instead of being refused."""
            if not self.running(cid):
                return False
            if cid in self._over:
                self.wait(cid, 5)
                return self.running(cid)
            return True

        def ask(self, text, *, conversation_id=None, after=None, about=None, images=(), limits=None,
                origin=None, question=None, said=None, budget=None, alone=False) -> dict:
            """The person's message: started (a new conversation when there is none), placed in the notebook after
            the step it was asked at, with what changed since the model last looked. `said`: what the page shows for
            a message the person did not write (a run's own instructions). `budget`: the credits the whole turn
            may cost, never passed. `alone`: a background job's message: it has a conversation of its own, so the
            person's stays theirs (and a short new one costs less than a long one the provider has let go of), and
            nothing in it waits for a yes. A person's message ends a background job that is under way."""
            from plexora.plugins.scimap.server import notebooks, runs, store

            text = str(text or "").strip()
            if not text and not images:
                raise RunError("invalid_input", "Write a message first.")
            if origin != runs.ORIGIN:
                runs.give_way(self.notebook_id)
            document = store.load(self.notebook_id)
            cells = [c["id"] for c in document["cells"]]
            if about and about not in cells:
                about = None
            anchor = after if after in cells else (about or (cells[-1] if cells else None))
            policy = self.policy()
            cid = conversation_id or (None if alone else self.current())
            if cid and not self.store.exists(cid):
                cid = None
            if cid:
                self.close_cut_off(cid)
            if not cid:
                cid = self.start(policy, title=_title(said or text))["conversation_id"]
                self.mark(cid, notebook_id=self.notebook_id)
                self._renewed.add(cid)
            elif self.working(cid):
                raise RunError("busy", "It is still answering. Stop it, or wait for it to finish.")
            elif not self.store.load(cid).get("title"):
                self.mark(cid, title=_title(said or text))
            self._renew(cid)
            number = int(self.store.load(cid).get("turns") or 0) + 1
            turn = self._turns[cid] = Turn(self, cid, number, anchor, limits or self.settings()["limits"])
            turn.budget, turn.alone = None if budget is None else float(budget) * CREDIT_MICRO, bool(alone)
            self._catch_up(cid, policy)
            if about:
                cell = notebooks._find(document, about)  # noqa: SLF001
                from plexora.plugins.scimap.server import agentsteps

                self.note(cid, f"[The person is asking about step {cells.index(about) + 1}, "
                               f"{agentsteps.step_name(cell)} (cell_id {about}).]")
            self.store.append_event(cid, {"event": "anchor", "after": anchor, "turn": number,
                                          **({"about": about} if about else {}),
                                          **({"origin": origin} if origin else {}), **({"said": said} if said else {}),
                                          **({"question": question} if question else {})})
            self.note(cid, runs.BRIEFLY if origin == runs.ORIGIN else JUST_RUN if executes(self.notebook_id) else BRIEFLY)
            sent = self.send(cid, text, images, policy=policy)
            if not alone:
                self._remember(current=cid)
            return sent

        def _renew(self, cid):
            """A conversation begun before an update of Plexora goes on with the tools and instructions of now. It keeps
            the ones it began with, byte for byte (a call that repeats them is cheap), so it was never told of a tool
            that came later, and offered ones that were gone."""
            if cid in self._renewed:
                return
            self._renewed.add(cid)
            from spatialagents.policy import policy_from
            from spatialagents.tools import ToolAdapter

            try:
                record, now = self.store.load(cid), self.profile
                adapter = ToolAdapter(self._backend_of(cid), policy=policy_from(record.get("policy")),
                                      viewer=bool(record.get("viewer")), descriptions=now.tool_descriptions,
                                      roles=now.roles, held=now.held, programs=now.programs)
                system = now.prefix(adapter.catalog_text())
                if system == record.get("system") and adapter.catalog == record.get("catalog"):
                    return
                # As a new conversation's record has them. The definitions it loaded may be other ones now.
                self.mark(cid, system=system, catalog=adapter.catalog, programs=adapter.programs, loaded=[])
                with self._lock:
                    self._runners.pop(cid, None)
                self.note(cid, "[Plexora was updated since this conversation began. The tool catalog and the analyses above "
                               "are the ones there are now; load a tool's definition again before you use it.]")
            except Exception:  # noqa: BLE001 -- it goes on as it was
                log.warning("a conversation kept its old tools", exc_info=True)

        def _catch_up(self, cid, policy):
            """The notebook in outline when it changed since this conversation last looked, and how much the
            conversation may do when that changed: notes the model reads before the message."""
            from plexora.plugins.scimap.server import agentsteps, notes

            record = self.store.load(cid)
            seen = agentsteps.outline(self.notebook_id)
            body = json.dumps(seen, ensure_ascii=False, separators=(",", ":"), default=str)
            facts = {}
            if body != record.get("outline"):
                before = json.loads(record["outline"]) if record.get("outline") else {}
                changed = {k: v for k, v in seen.items() if v != before.get(k)} if before else seen
                self.note(cid, "[The notebook now" + (", what changed" if before else "") + ": "
                          + json.dumps(changed, ensure_ascii=False, separators=(",", ":"), default=str) + "]")
                facts["outline"] = body
            if record.get("unfounded"):
                self.note(cid, "[Your last answer " + " It also ".join(record["unfounded"]) + " If it matters to "
                               "what is asked now, correct it in a sentence; otherwise leave it unsaid.]")
                facts["unfounded"] = None
            if record.get("doubts"):
                self.note(cid, "[Your last answer, held to the steps: " + " ".join(record["doubts"]) + " If one is wrong and "
                               "matters to what is asked now, correct it in a sentence; otherwise leave it unsaid.]")
                facts["doubts"] = None
            mode = mode_note(policy)
            if mode != record.get("told_mode"):
                self.note(cid, f"[{mode}]")
                facts["told_mode"] = mode
            words = str(self.settings().get("instructions") or "").strip()
            if words != (record.get("told_words") or ""):
                self.note(cid, f"[Standing instructions from the person: {words}]" if words
                          else "[Standing instructions withdrawn: none apply now.]")
                facts["told_words"] = words
            try:
                from plexora.plugins.scimap.server import profile

                study = "\n".join(profile.lines(self.notebook_id))
            except Exception:  # noqa: BLE001 -- the conversation goes on without it
                study = record.get("told_study") or ""
            if study != (record.get("told_study") or ""):
                if study:
                    self.note(cid, f"[What this study is, read from the data and what the person said:\n{study}]")
                facts["told_study"] = study
            try:
                taught = "\n".join(profile.lesson_lines(self.notebook_id))
            except Exception:  # noqa: BLE001 -- the conversation goes on without them
                taught = record.get("told_lessons") or ""
            if taught != (record.get("told_lessons") or ""):
                self.note(cid, f"[What corrections on this study taught, advice on how to work, never evidence:\n{taught}]"
                          if taught else "[The lessons told earlier no longer apply.]")
                facts["told_lessons"] = taught
            people = notes.person_index()
            if people != (record.get("told_people") or ""):
                self.note(cid, f"[What this person asked you to remember, in every notebook:\n{people}]" if people
                          else "[The notes about this person were removed.]")
                facts["told_people"] = people
            known = notes.data_index(self.notebook_id)
            if known != (record.get("told_data") or ""):
                self.note(cid, f"[What this person told you about this study's data. They know these samples; it is not "
                               f"a result:\n{known}]" if known else "[The notes about this study's data were removed.]")
                facts["told_data"] = known
            if facts:
                self._telling[cid] = {**self._telling.get(cid, {}), **facts}

        def turn(self, cid) -> Turn:
            held = self._turns.get(cid)
            if held is None:  # opened again after a restart, mid-conversation
                number = int(self.store.load(cid).get("turns") or 0)
                held = self._turns[cid] = Turn(self, cid, number, None, self.settings()["limits"])
            return held

        def spent(self, cid) -> dict:
            """AI credits used by the message being answered and by the whole conversation so far, and what is left
            where the last answer told it. Numbers only: the assistant is asked what the work cost. The conversation's
            is read from the notebook's ledger (spending.py): every call made for it, whatever made it. A call is
            charged when it ends, so the one that asks is not in them yet."""
            from plexora.plugins.scimap.server import credits, spending

            turn = self.turn(cid)
            try:
                spending.settle(self.notebook_id)
                whole = spending.charged(self.notebook_id, conversation=cid)
            except Exception:  # noqa: BLE001 -- a conversation with no call yet
                whole = 0
            waiting = spending.unknown(self.notebook_id, conversation=cid)
            account = (credits._read.get("body") or {}).get("account") or {}  # noqa: SLF001
            left = account.get("available_micro")
            now = {"not_counted_yet": "the call being made" + (f", about {turn.call / CREDIT_MICRO:.1f}" if turn.call else "")} \
                if self.running(cid) else {}
            return {"this_message": round(turn.charged / CREDIT_MICRO, 1),
                    "this_conversation": round(max(whole, turn.charged) / CREDIT_MICRO, 1), **now,
                    **({"charge_not_yet_known": f"{waiting} stopped {'call' if waiting == 1 else 'calls'}"} if waiting else {}),
                    **({"balance": round(int(left) / CREDIT_MICRO, 1)} if left is not None else {})}

        def _heard(self, cid, event):
            from plexora.plugins.scimap.server import credits

            if event.get("event") == "tool_call" and self._turns.get(cid) is not None:
                self._turns[cid].scripted = bool(event.get("program"))
            if event.get("event") == "paused":
                credits.refused(event.get("reason"))
            if event.get("event") == "error" and event.get("code") == "rate_limited":
                credits.refused("rate_limited", event.get("retry_after"))  # the ring reads the limit, not "offline"
            if event.get("event") == "usage" and event.get("aside"):
                # A call made beside the conversation's own in this turn (spending.noted): it counts for the turn.
                if self._turns.get(cid) is not None:
                    self._turns[cid].charged += int(event.get("charged_micro") or 0)
            elif event.get("event") == "usage":
                credits.spent(event.get("balance_micro"))
                told = None if event.get("agent") else self._telling.pop(cid, None)
                if told:
                    self.mark(cid, **told)
                held = self._turns.get(cid)
                if held is not None:
                    held.call = int(event.get("charged_micro") or 0)
                    held.charged += held.call
            if event.get("event") in ("text", "done"):
                self._cited(cid, event.get("text"))
            if event.get("event") == "done":
                if not event.get("agent"):
                    self._tested(cid, event.get("text"))
                if not executes(self.notebook_id):
                    self._checked(cid, event.get("text"))
                if not event.get("agent") and self.stopped(cid):
                    # Stopped while its answer was being read a second time: the answer stands, and the page says it.
                    self.store.append_event(cid, {"event": "stopped"})
            if event.get("event") == "revising" and not event.get("agent"):
                # The first answer did not hold to its steps: the page sets it aside, saying why. One a second
                # reading sent back stays shown, with what is being checked.
                doubts, checking = _DOUBTED.pop(self.notebook_id, []), _CHECKING.pop(self.notebook_id, None)
                self.store.append_event(cid, {"event": "set_aside", "doubts": doubts,
                                              **({"why": short_why(doubts)} if checking is None else
                                                 {"why": "", "by": "review", "checking": checking})})
            self._asked(cid, event)
            if event.get("event") == "anchor":
                self._over.discard(cid)
            if event.get("event") == "turn_finished":
                from plexora.plugins.scimap.server import summaries

                try:    # before the page hears that it is over: it reads the notebook then
                    summaries.after_turn(self.notebook_id, cid, self.store.events(cid))
                except Exception:  # noqa: BLE001 -- the turn ends whatever becomes of its summary
                    log.warning("no summary was kept of a turn", exc_info=True)
                held = self._turns.get(cid)
                if held is not None and held.stop_at:
                    self.store.append_event(cid, {"event": "limit", "reached": held.stop_at, "turn": held.number})
                    held.stop_at = None
                self._over.add(cid)  # the page stops listening here: what the turn has to say is said before
                if held is not None:
                    from plexora.plugins.scimap.server import usage

                    usage.turn_ended(held)
                    from plexora.plugins.scimap.server import learning

                    learning.note_turn(self.notebook_id, self, cid, held)  # the study's ledger; never raises
                self._looked(cid)
                from plexora.plugins.scimap.server import ideas, runs

                by_person = self.stopped(cid)
                if by_person and event.get("state") == "stopped":
                    self._stopped_request(cid)
                if not executes(self.notebook_id):
                    ideas.after_turn(self.notebook_id, stopped=by_person or event.get("state") == "stopped",
                                     steps=len(held.steps) if held is not None else 0, conversation=cid,
                                     by_run=self._origin(cid) == runs.ORIGIN)

        def _origin(self, cid):
            """Who began the conversation's last turn: None for a person."""
            return next((e.get("origin") for e in reversed(self.store.events(cid)) if e.get("event") == "anchor"), None)

        def _stopped_request(self, cid):
            """The person stopped a request before it was answered: the next message says so (`STOPPED`)."""
            asked = next((e.get("text") for e in reversed(self.store.events(cid)) if e.get("event") == "user_message"), "")
            words = " ".join(str(asked or "").split())
            self.note(cid, STOPPED.format(asked=json.dumps(words[:300] + ("…" if len(words) > 300 else ""), ensure_ascii=False)))

        def _asked(self, cid, event):
            """A task left for the person (`scimap_ask_person`): the conversation names it, so the page shows it there."""
            kind = event.get("event")
            if kind == "tool_call" and event.get("tool") == "scimap_ask_person" and not event.get("agent"):
                title = " ".join(str((event.get("arguments") or {}).get("title") or "").split())[:200]
                if title:
                    self._asking[event.get("tool_use_id")] = title
            elif kind == "tool_result" and event.get("tool_use_id") in self._asking:
                title = self._asking.pop(event.get("tool_use_id"))
                if event.get("ok") is not False:
                    from plexora.plugins.scimap.server import tasks

                    self.store.append_event(cid, {"event": "task", "task": tasks._id(self.notebook_id, title)})  # noqa: SLF001

        def said(self, cid) -> list:
            """What the person wrote in this conversation: an address they gave may be opened (lookups.py)."""
            return [e.get("text") or "" for e in self.store.events(cid) if e.get("event") == "user_message"]

        def _cited(self, cid, text):
            """The steps an answer cites by number, kept by id: the numbers move when steps are added, moved or
            removed, and a citation must keep leading to the step it was written about. The sources it cites, as the
            page names them, and the papers it names that no search returned: the page says so under the answer, and
            the model is told before its next message."""
            from plexora.plugins.scimap.server import lookups, store

            sources, strangers = lookups.cited(self.notebook_id, text), lookups.unfounded(self.notebook_id, text)
            if sources or strangers:
                self.store.append_event(cid, {"event": "sources", "sources": sources,
                                              "unfounded": [s["text"] for s in strangers]})
            if strangers:
                self.mark(cid, unfounded=[f"{s['text']}. {s['detail']}" for s in strangers])
            numbers = {int(n) for found in CITED.findall(str(text or "")) for n in re.findall(r"\d+", found)}
            if not numbers:
                return
            cells = store.load(self.notebook_id)["cells"]
            steps = {str(n): cells[n - 1]["id"] for n in sorted(numbers) if 1 <= n <= len(cells)}
            if steps:
                self.store.append_event(cid, {"event": "cites", "steps": steps})

        def _tested(self, cid, text):
            """How each tested step behind the answer was tested, written by code (howtested.py) and kept under it:
            the steps it cites, and in execution mode, where the closing line names steps without citing them, the
            steps the turn made or used as they stood."""
            from plexora.plugins.scimap.server import howtested, store

            try:
                cells = store.load(self.notebook_id)["cells"]
                numbers = {int(n) for found in CITED.findall(str(text or "")) for n in re.findall(r"\d+", found)}
                ids = [cells[n - 1]["id"] for n in sorted(numbers) if 1 <= n <= len(cells)]
                held = self._turns.get(cid)
                if executes(self.notebook_id) and held is not None:
                    try:
                        events = list(self.store.events(cid))
                    except Exception:  # noqa: BLE001 -- the steps it made are still said
                        events = []
                    start = max((i for i, e in enumerate(events) if e.get("event") == "anchor"), default=0)
                    used = [e.get("cell_id") for e in events[start:] if e.get("event") == "step" and e.get("stage") == "reused"]
                    here = {c["id"] for c in cells}
                    ids += [c for c in dict.fromkeys([*held.steps, *used]) if c in here and c not in ids]
                found = howtested.for_cells(self.notebook_id, ids)
            except Exception:  # noqa: BLE001 -- an answer never fails for want of it
                log.debug("how the steps were tested could not be read", exc_info=True)
                return
            if found:
                self.store.append_event(cid, {"event": "tested", "steps": found})

        def _checked(self, cid, text):
            """The finished answer held to its steps (answercheck.py): what each sentence is, kept beside it, and what
            the steps do not hold, which the model is told before its next message."""
            from plexora.plugins.scimap.server import answercheck

            try:
                facts = (json.loads(self.store.load(cid).get("outline") or "{}") or {}).get("data")
            except (KeyError, ValueError):
                facts = None
            found = answercheck.after_answer(self.notebook_id, text, facts) or {"sentences": [], "doubts": []}
            found = {**found, "doubts": [*found["doubts"], *self._unsettled(cid)]}
            if not found["sentences"] and not found["doubts"]:
                return
            self.store.append_event(cid, {"event": "checks", **found})
            if found["doubts"]:
                self.mark(cid, doubts=[f"\"{d['text']}\" {d['why']}" for d in found["doubts"][:4]])

        def _unsettled(self, cid) -> list:
            """What a second reading asked and the turn did not settle, told beside the answer."""
            from plexora.plugins.scimap.server import review

            turn = self._turns.get(cid)
            if turn is None or not turn.reading:
                return []
            points = review.keep(self.notebook_id, turn.reading, turn.steps[turn.read_to:])
            turn.reading = None
            return [{"text": p["about"], "rule": "review", "why": p["problem"], "outcome": "unresolved"}
                    for p in points if p["state"] == "open"]

        def _looked(self, cid):
            """What the model knows of the notebook at the end of its turn: its own steps are not news to it."""
            from plexora.plugins.scimap.server import agentsteps

            try:
                self.mark(cid, outline=json.dumps(agentsteps.outline(self.notebook_id), ensure_ascii=False,
                                                  separators=(",", ":"), default=str))
            except Exception:  # noqa: BLE001 -- a notebook deleted meanwhile
                log.debug("the notebook could not be read after a turn", exc_info=True)

        def control(self, conversation_id, action):
            said = super().control(conversation_id, action)
            if action == "stop":
                held = self._turns.get(conversation_id)
                if held is not None:
                    held.cancel()
            return said

        # -- settings, kept with the notebook

        def settings(self) -> dict:
            from plexora.plugins.scimap.server import store

            kept = store.get_meta(self.notebook_id, META_KEY, None) or {}
            # It carries the work through unless told otherwise; on the person's own file it asks before it writes.
            usual = "auto" if self.own_copy() else "cowork"
            return {"mode": kept.get("mode") if kept.get("mode") in MODES else usual,
                    "limits": {**LIMITS, **{k: v for k, v in (kept.get("limits") or {}).items() if k in LIMITS}},
                    "commands": kept.get("commands") is not False,
                    "second_reading": kept.get("second_reading") is not False,
                    "work": kept.get("work") if kept.get("work") in WORK_MODES else WORK_MODES[0],
                    "instructions": str(kept.get("instructions") or ""), "current": kept.get("current")}

        def _remember(self, **fields):
            from plexora.plugins.scimap.server import store

            store.update_meta(self.notebook_id, META_KEY, lambda kept: {**(kept or {}), **fields}, None)

        def configure(self, given) -> dict:
            fields = {}
            if "mode" in given:
                if given["mode"] not in MODES:
                    raise RunError("invalid_input", f"The mode is one of {', '.join(MODES)}.")
                fields["mode"] = given["mode"]
            if "work" in given:
                if given["work"] not in WORK_MODES:
                    raise RunError("invalid_input", f"It works in {' or '.join(WORK_MODES)} mode.")
                fields["work"] = given["work"]
            if "instructions" in given:
                fields["instructions"] = str(given["instructions"] or "")[:4000]
            if "commands" in given:
                fields["commands"] = bool(given["commands"])
            if "second_reading" in given:
                fields["second_reading"] = bool(given["second_reading"])
            if "lookups" in given:
                from plexora.plugins.scimap.server import lookups

                lookups.switch(given["lookups"])
            if isinstance(given.get("limits"), dict):
                kept = dict(self.settings()["limits"])
                for name, value in given["limits"].items():
                    if name not in LIMITS:
                        raise RunError("invalid_input", f"There is no limit called {name}.")
                    low, high = LIMIT_RANGE[name]
                    try:
                        kept[name] = min(high, max(low, int(value)))
                    except (TypeError, ValueError):
                        raise RunError("invalid_input", f"The {name} limit is a whole number.") from None
                fields["limits"] = kept
            self._remember(**fields)
            return self.settings()

        def policy(self):
            from plexora.agent.policy import Policy

            mode = self.settings()["mode"]
            return dataclasses.replace(Policy(), principal="notebook", allow_source_writes=True,
                                       autonomy="cowork" if mode == "plan" else mode, plan_mode=mode == "plan")

        # -- the conversations

        def current(self) -> str | None:
            cid = self.settings().get("current")
            return cid if cid and self.store.exists(cid) else None

        def choose(self, conversation_id) -> dict:
            """Show another of the notebook's conversations, or none (the next message starts one)."""
            if conversation_id and not self.store.exists(conversation_id):
                raise RunError("invalid_input", "That conversation is no longer here.")
            self._remember(current=conversation_id or None)
            return {"current": conversation_id or None}

        def listing(self) -> list:
            rows = []
            for r in self.store.list(limit=200):
                if int(r.get("turns") or 0):
                    rows.append({"id": r["session_id"], "title": r.get("title") or "Untitled",
                                 "created_at": r.get("created_at"), "turns": r.get("turns"),
                                 "running": self.running(r["session_id"])})
            return rows

    return NotebookChat


def _turn_tokens() -> int:
    """The most a conversation turn may write: the `chat.turn` task's own cap (plexora/ai/tasks.yaml)."""
    try:
        from plexora.ai import tasks

        return int(tasks.tasks()["chat.turn"].max_tokens)
    except Exception:  # noqa: BLE001 -- the runtime's default then
        return 8192


def _trace_at(root):
    try:
        from plexora.ai.harness.trace import TraceStore

        return TraceStore(Path(root) / "trace.sqlite")
    except Exception:  # noqa: BLE001 -- a conversation runs untraced
        log.warning("the conversations of %s are not traced", root, exc_info=True)
        return None


def parted(text) -> tuple:
    """An answer without its `[next]` line, and that line's words (None: it has none that can be offered)."""
    text = str(text or "")
    found = NEXT.findall(text)
    if not found:
        return text, None
    words = " ".join(re.sub(r"\s*" + CITED.pattern, "", found[-1], flags=re.I).split()).strip("\"'\u201c\u201d*_` ")
    return NEXT.sub("", text).strip(), words if 0 < len(words) <= NEXT_CHARS else None


def _title(text) -> str:
    line = " ".join(str(text).split())
    return line if len(line) <= 60 else line[:57].rstrip() + "…"


def _notify(project, plugin, kind, body):
    from plexora import api

    return api.notify_viewers(project, plugin, kind, body)


#: A test's gateway, in place of the BioCognia one.
_GATEWAY = None


def set_gateway(factory) -> None:
    global _GATEWAY
    _GATEWAY = factory
    forget_all()


def _gateway():
    if _GATEWAY is not None:
        return _GATEWAY()
    return _PayingGateway()


class _PayingGateway:
    """The gateway of whichever licence pays now, asked at each call: a licence added while a conversation is open
    pays for its next message, and a missing one is a pause rather than a failure to open."""

    dev = False

    def messages(self, request, **options):
        from plexora.plugins.scimap.server import credits

        return credits.gateway().messages(request, **options)

    def __getattr__(self, name):
        from plexora.plugins.scimap.server import credits

        return getattr(credits.gateway(), name)


_SERVICES: dict = {}
_LOCK = threading.Lock()


def service(notebook_id):
    """The conversations of `notebook_id`, one service per notebook in this process."""
    from plexora.plugins.scimap.server import store

    ok, why = available()
    if not ok:
        raise RunError("unavailable", why)
    if not store.exists(notebook_id):
        raise store.UnknownNotebook(notebook_id)
    root = store.notebook_dir(notebook_id) / "assistant"
    with _LOCK:
        held = _SERVICES.get(notebook_id)
        if held is None or held.root != root:
            held = _SERVICES[notebook_id] = _service_class()(notebook_id, root)
        return held


def forget(notebook_id) -> None:
    """A notebook is being deleted: stop what its conversations are doing and let go of them."""
    with _LOCK:
        held = _SERVICES.pop(notebook_id, None)
    if held is None:
        return
    for cid in list(held._threads):  # noqa: SLF001
        if held.running(cid):
            held.control(cid, "stop")
            held.wait(cid, 5)


def forget_all() -> None:
    for notebook_id in list(_SERVICES):
        forget(notebook_id)


def stamp(notebook_id) -> int:
    """Changes whenever a conversation of this notebook does: a page that is open in a second tab hears of it on its poll."""
    from plexora.plugins.scimap.server import store

    try:
        return max((p.stat().st_mtime_ns for p in (store.notebook_dir(notebook_id) / "assistant").glob("*/session.json")),
                   default=0) // 1_000_000
    except Exception:  # noqa: BLE001 -- the poll always answers
        return 0


def exists(notebook_id) -> bool:
    """Whether a conversation was ever held in this notebook, without starting anything."""
    from plexora.plugins.scimap.server import store

    try:
        return any((store.notebook_dir(notebook_id) / "assistant").glob("*/session.json"))
    except Exception:  # noqa: BLE001
        return False
