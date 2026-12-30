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
OWN = ("scimap.analyze", "scimap.panel.check", "scimap.gate", "scimap.notebook.read", "scimap.tool.search", "scimap.tool.describe", "scimap.step.look",
       "scimap.step.change", "scimap.questions.read", "scimap.questions.record", "scimap.questions.test",
       "scimap.lookup.search", "scimap.lookup.marker", "scimap.lookup.read", "scimap.study.note", "scimap.task.ask")
#: The one call that may spend credits by itself (gating on the images).
GATE = "scimap_gate"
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
    "single-cell spatial dataset. You and the person work on the same notebook. A step you add is an ordinary step: "
    "they can open its settings, change it, run it again or remove it, and you can build on steps they made."
)

RULES = (
    "Start from the question. The notebook in outline comes with the message when it changed: do not read it again then. "
    "Read a step with scimap_read_notebook before relying on it, and reuse what is there instead of running it again.",
    "The catalog below lists every tool. load_tool gives definitions (ask for several at once), call_tool runs one. The "
    "notebook is already chosen: no call names it. Only names a tool returned exist.",
    "scimap_analyze, loaded already, makes a whole analysis: the step, its run, its plots and, with `between`, the comparison "
    "across samples. The analyses are under ANALYSES. scimap_describe_tool gives one's settings; scimap_find_tool searches "
    "them and every other SCIMAP Pro function, which run as the tool `function`.",
    "Quality is checked by itself before the first gating, clustering or naming of cells: `quality_first` says what was left "
    "out (only clear failures), and later steps read the cells that passed. Run `quality` yourself only when the question is "
    "about it.",
    "Use the cell types that are there (`groupings`; some names are shortened: Treg is a regulatory T cell). For one type's "
    "markers, or an analysis within one lineage, pass `only`. Where there are none, on a stained panel: scimap_check_panel "
    "about the types the question needs, scimap_gate for the markers it names, then `celltypes` with its rules. Say when a "
    "type rests on one marker that other cells also carry, and which markers would settle it.",
    "On transcript counts, clustering comes first. On a stained panel gates name the types, and clustering is the second look, "
    "where there are more than a few markers: after the naming, when the person asks about new, rare or unexpected "
    "populations, or too many cells that matter stay Unknown. Where a fitted gate looks wrong it runs by itself, and the "
    "types come back with `in_doubt`: which of them the clusters support. A type they do not support is not an answer. "
    "Where clusters show that type, name it from them (`name_groups`), use that and say so; where none does, say first that "
    "this marker did not find the cells, and what still holds. Call a cluster no rule names a candidate population, with "
    "its markers.",
    "scimap_gate uses the gates that are there, however they were set, and sets only the missing ones: on the images where "
    "that can be done, else fitted to the values. It asks the person itself where asking is due: call it without asking. The "
    "answer passes on, in a few words, what it returns: `why_not_images`, gates set on the staining would be more accurate; "
    "`check_on_images`, these gates were fitted automatically and checking them on the images takes up to that many credits "
    "([next] is then the check; do it, with `again`, only when the person asks); `to_review`, how many gates were uncertain "
    "and should be looked at in the viewer.",
    "The outline's `other_notebooks` hold results on this same data. An analysis made there with the same settings is taken "
    "over at once (`taken_over_from`): name types and settings as they are there unless the question needs another.",
    "Open only the one or two plots that answer the question. Role `check` is for supporting work (another seed, another "
    "radius): it is folded away on the page.",
    "The whole notebook is yours to work, as it is the person's. When they want a step or a plot changed (\"by 10 µm "
    "bins\", \"only the tumor\", \"in red\", \"sort by size\", \"go back to the map\"), change the one that is there and add "
    "none. Its settings: scimap_analyze with its `cell_id`, which runs it again in place and keeps the earlier result as a "
    "version. Its plots and their settings, colors, an earlier version, its place, or bringing the page to it: "
    "scimap_change_step. A plot's `settings` are its controls, `arguments` anything else its SCIMAP Pro function takes (an "
    "order, a color map, limits). Add a step only for a new question, or when they want both side by side.",
    "An answer about a plot rests on its numbers, never on what it probably shows: a result brings `plot_numbers` of the open "
    "plots, scimap_read_notebook with `plot` reads more of one, scimap_look_at_plot shows it.",
    "Where no step's plot, setting or argument can show what was asked, draw it with `custom_plot` (scimap_describe_tool says "
    "what its code is given). Look at it once before you answer, correct it in place (`cell_id`), and say it is drawn by code "
    "of yours. It describes: a claim between groups still comes from a step that tests.",
    "What is asked can nearly always be done, in this order: a notebook analysis; any other SCIMAP Pro function (`function`); "
    "your own Python as a `python` step, for what neither gives (CD8 T cells within 20 µm of a tumor cell, another package's "
    "method, named in `packages`). What it makes is used as any other column or table: `source`, `only`, a `subset`. For what "
    "lies around the analysis (downloading a file, another program) use the computer.* tools, where the catalog has them: "
    "they start in the notebook's files folder, which a `python` step reads through `files`. Never change the notebook's "
    "data with a command, and never answer that something cannot be done before trying this.",
    "A claim about groups rests on samples or patients, never on cells. Before comparing, read the outline's `samples` (how "
    "many stand behind each group) and `design` (what is wrong with them); when the answer rests on a comparison `design` "
    "warns about, say that first. A result with a `strength` is a trend: call it one, say which way it goes and in how many "
    "images, and give no test. When a note says one patient stands apart, name the patient and say what is left without it.",
    "With the analysis that answers the person's question pass `question`, theirs in one short plain sentence (its id when the "
    "outline has it), and, where it tests something, `hypotheses`: what the question supposes, one plain sentence each "
    "without caveats, and a rival when there is a real one. They are written down before the run: give what is supposed, "
    "not the result you guess. Anything noticed afterwards is an observation.",
    "Keep to the outline's `study` (what the work is for, what was decided, what did not work), and do not try again what "
    "failed without a new reason. Write down with scimap_write_down only a choice of yours that later answers rest on, an "
    "approach that failed, and, with the person's words as `quote`, how they like to work or whose samples these are.",
    "Do the work instead of asking about it. Where something is not settled, take the most sensible choice (the patient as "
    "the sample, the existing cell types, the tool's defaults), go on, and name it in a few words in the answer. Do every "
    "part of the request that can be done; a part that cannot support a claim is still done and described.",
    "Ask one short question only for what the person alone has: an ROI drawn by hand, what a column means when nothing shows "
    "it, their agreement to what a needs_answer reply says. Never offer a menu of options or ask whether to do what was "
    "asked. The one question an answer may end with is the offer of what to look at next.",
    "What is known outside the data is looked up, not remembered, when the person asks for it or a sentence of the answer rests "
    "on it: scimap_search_papers, its `web` only for what no paper covers; one or two searches, then read the source you "
    "use. Never name a paper no search returned. When looking things up is off or finds nothing, say it was not looked up.",
    "No checklist for work of fewer than five steps. Write nothing between calls.",
)

#: How an answer reads. Last before the analyses, and short: the page shows the steps, tables and plots already.
ANSWERS = (
    "HOW TO ANSWER\n"
    "- At most 80 words in one or two short paragraphs, then one or two sentences on what to look at next. At most 120 when "
    "they asked several separate things; longer only when they ask for detail.\n"
    "- The first sentence is the answer. After it, only the one or two strongest findings, each with one number, and the one "
    "limit that could change the answer. The rest is in the step's table on the page.\n"
    "- Write as you would say it to a biologist who is not a statistician: \"4 times more often than by chance\", not \"log2 "
    "ratio 2.1\"; \"beta cells\", not `pancreatic_beta`; \"in none of the 17 images\", not \"0 of 17\". No tool, function, "
    "setting, column or internal id names; no test names or p-values unless they ask or the answer turns on one.\n"
    "- Plain sentences in American spelling: no headings, bullets or labels such as \"Limits:\". A table only when asked for "
    "one, and then one sentence and the table alone.\n"
    "- \"This suggests\" or \"it is known that\" marks your reading or background. Cite a step as [step 4] and a paper by its "
    "id, as [src_1a2b3c]; the page shows its name.\n"
    "- Leave out how you worked, what you did not do, what the page shows, and cautions that hold for any analysis of this "
    "kind (being neighbors is not signaling, a description is not a test).\n"
    "- Then lead on, in a paragraph of its own. First judge whether their question is settled. If it is not (a cell type in "
    "doubt, most cells Unknown, uncertain gates, a comparison still missing, a limit that could change the answer), say what "
    "would settle it and offer to do it. If it is settled, point out one other thing worth following, seen in this data: a "
    "second trend in the results you just read, a group or an image that stands apart, or one of the outline's `ideas`; "
    "give what was seen, with its number, and ask whether to look into it. One thing only, about the biology, new to them "
    "and possible in this notebook; never one the numbers do not show, and never a trend called a result. Leave it out when "
    "nothing real is there, or they only asked to change or show a plot.\n"
    "- Last, on a line of its own, [next] and that same step in the words the person would type to say yes to it: at most 10 "
    "words, no step numbers. The page offers it in the message box. Leave it out when you asked for something only they "
    "have, or nothing useful is left.\n"
    "Example: \"Beta cells are almost gone in the long-duration samples: under 0.1% of cells, against 7% without "
    "diabetes [step 9]. Each stage here is a single patient, so this may be that patient and not the disease; more "
    "patients per stage would settle it.\n\nThe few beta cells that remain have CD8 T cells next to them 3 times more often than by chance. "
    "Shall I look at which immune cells surround them, stage by stage?\"\n[next] Compare the immune cells around beta cells by stage"
)
#: Said again with every message, where the model reads it last: the rule alone is forgotten after long results.
BRIEFLY = ("[Answer in plain words, at most 80, the answer first; more only if the message asks for it. "
           "Then what is still open, or else one other trend seen in the data, offered as a question. Then the [next] line.]")

SCRIPT_RULE = (
    "Calls that follow from each other without your judgment in between (the same analysis over settings, several steps read "
    "at once) go into one run_program script: it returns only its `result`, and every analysis in it is still a step.")


def _programs() -> bool:
    from spatialagents.runner import ChatProfile

    return "programs" in {f.name for f in dataclasses.fields(ChatProfile)}


def prefix(catalog_text: str) -> list:
    """The system prompt: who it is, how it works, the notebook's analyses, one skill, then the tool catalog.
    The same bytes for every notebook of one build: a notebook's own facts come with the messages."""
    from spatialagents import prefix as shared

    from plexora.plugins.scimap.server import registry

    rules = [*RULES, SCRIPT_RULE] if _programs() else list(RULES)
    said = "HOUSE RULES\n" + "\n".join(f"{n}. {rule}" for n, rule in enumerate(rules, 1)) \
        + "\n\n" + ANSWERS + "\n\nANALYSES (id: purpose. Views: plots it can open)\n" + registry.index()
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
    "scimap_change_step": "go to a step, change its plots and their look, colors, version or place, remove or restore it",
    "scimap_check_panel": "which cell types this panel can name, by which markers, and what else carries them",
    "scimap_describe_tool": "one analysis: when to use it, its settings, plots and tests",
    "scimap_find_tool": "find the analysis or SCIMAP Pro function for a question",
    "scimap_gate": "gate markers in every image, on the staining (uses credits) or fitted to the values",
    "scimap_look_at_plot": "see a step's plot as an image, when its numbers do not settle the question",
    "scimap_look_up_marker": "a marker's protein, where it is found, and the papers behind it",
    "scimap_read_notebook": "the notebook in outline, one step's result and tables, or the numbers of a plot",
    "scimap_read_questions": "each hypothesis, its test, what the data says now, objections",
    "scimap_read_source": "read a paper or page a search returned, or an address the person gave",
    "scimap_record_question": "write down a question, a hypothesis or rival, its test before it runs, or an objection",
    "scimap_search_papers": "search papers, or the web when no paper covers it",
    "scimap_test_question": "run a hypothesis's declared test and return the verdict",
    "scimap_write_down": "note a decision, an approach that failed, or what the person said about their work or samples",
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
#: few words: it goes with every call. The rest of the guide is a template for a written report.
CLAIMS = (
    "What a result can support. How to say it is under HOW TO ANSWER.\n"
    "- Statistical unit: a p-value you do give comes with what it is about and its unit (\"within this image, against a random "
    "arrangement\", \"7 against 6 patients\"). One over cells or neighbor pairs only ranks. A small number of samples is said "
    "in the same sentence as the result. Never combine the p-values of images yourself: the step across samples does that.\n"
    "- Interpretation boundaries: correlation is not cause, and a tissue section shows no direction. Significant is not "
    "important, and not significant is not absent: under ten samples it is usually too few to tell. A marker is evidence "
    "for an identity, not proof. Near is not interacting; expressed together is not signaling. A cluster or neighborhood is "
    "a computed group until its markers say what it is, and its name is your reading. One cohort is one cohort. Never "
    "claim that something is new.")


def _limits_of_claims() -> str:
    return CLAIMS


def _skill(name) -> str:
    try:
        from scimappro.ai import readSkill

        return str(readSkill(name) or "")
    except Exception:  # noqa: BLE001 -- a SCIMAP Pro without skills still answers
        return ""


DISCLOSURE = "Answers are written by AI. Check them against the steps they cite."


def profile():
    from spatialagents.runner import ChatProfile
    from spatialagents.tools import LIST_SKILLS, SERVER_INFO

    from plexora.ai.harness.prefix import subagent_brief

    return ChatProfile(
        prefix=prefix, subagent_brief=subagent_brief, disclosure=DISCLOSURE, turn_task="chat.turn",
        subagent_task="chat.subagent", feature="chat",
        summary_heading="[Summary of the earlier conversation, made when it grew long]",
        tool_descriptions={LIST_SKILLS: "SCIMAP Pro's guides: name and when to read each.",
                           SERVER_INFO: "Which SCIMAP Pro and Plexora this is, and what this conversation may do."},
        **({"programs": True} if _programs() else {}))


# -- its tools -------------------------------------------------------------------------------


class _Bound:
    """The app's agent session with the conversation a call belongs to, which the capabilities read to say who
    made a step (`capabilities.assistant_specs.author`)."""

    def __init__(self, session, conversation):
        self._session = session
        self.conversation = conversation

    def __getattr__(self, name):
        return getattr(self._session, name)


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
            if "required" in schema:
                schema["required"] = [r for r in schema["required"] if r not in ("notebook_id", "confirm")]
            return {**said, "description": words, "input_schema": schema}

        def permission(self, tool, arguments):
            """Running a step writes into the working file: Plexora's own copy of the data unless the person chose to
            work in their file, or another notebook works in it too."""
            there = self._there(tool)
            if there:
                return there.permission(tool, arguments)
            said = super().permission(tool, arguments)
            paid = self._on_images(tool, arguments)
            if paid and paid.get("replaces"):
                return "destructive"
            if said == "source_file_write" and self.chat.own_copy() and not paid:
                return "reversible_write"
            return said

        def _on_images(self, tool, arguments) -> dict | None:
            """A gating call that would look at the images: it spends the person's credits, so it is asked about
            wherever writes to a file are (every mode but Automatic). One that would replace gates that are there is
            asked about in every mode (`permission`): other notebooks read them too."""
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
            said = first + (f"Looks at the staining to set the gates of {_and(paid['markers'])}. More accurate; uses up to "
                    f"{paid['credits']} credits.")
            if paid.get("replaces"):
                return said + (f" Replaces the automatic gates of {_and(paid['replaces'])}, in every notebook on this data. "
                               "Skip it to keep them.")
            return said + (" If you skip it, the gates are fitted to the values, free." if self.chat.own_copy() else "")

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
            from spatialagents.policy import elevated

            from plexora.agent import registry
            from plexora.plugins.scimap.server import usage

            there = self._there(tool)
            if there:
                return self.chat.turn(self.cid).again(tool, there.invoke(tool, arguments, policy=policy, approved=approved))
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
            if "confirm" in fields:  # it reached here: the runner has asked where it had to
                arguments["confirm"] = True
            turn = self.chat.turn(self.cid)
            if cap.name in ("scimap.analyze", "scimap.gate", "scimap.questions.test"):
                refused = turn.refusal()
                if refused:
                    usage.limited(cap.name)
                    return {"ok": False, "error": {"code": "limit_reached", "message": refused, "detail": None,
                                                   "retryable": False}}
                arguments = arguments if cap.name == "scimap.questions.test" else turn.placed(arguments)
            session = _Bound(self.session, {"kind": "assistant", "id": self.cid, "turn": turn.number,
                                            "on_step": turn.made, "on_look": turn.watched,
                                            "on_show": turn.showed,
                                            "said": lambda: self.chat.said(self.cid),
                                            # A gating call nobody was told a price of must not start spending.
                                            "credits_left": agreed if agreed is not None else
                                            0 if tool == GATE else turn.credits_left()})
            began = time.monotonic()
            outcome = registry.invoke(session, cap.name, arguments, policy=elevated(policy, cap.permission),
                                      audit=self.audit, link=self.link, notify=self.notify)
            if outcome.get("ok") and cap.execution == "job":
                outcome = self._waited(outcome)
            if cap.name == "scimap.gate":
                turn.looked(outcome, time.monotonic() - began)
            turn.settle(outcome)
            told = turn.again(tool, outcome)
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
                from scimappro.ai import _skills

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

    def refusal(self) -> str | None:
        """Why no further analysis may start, worded for the model; None while there is room."""
        if len(self.steps) >= self.limits["steps"]:
            self.stop_at = f"{self.limits['steps']} steps"
        elif self.limits["credits"] and self.charged + (2 * self.call if self.steps else 0) \
                >= self.limits["credits"] * CREDIT_MICRO:
            # Another analysis takes two more calls, one to read it and one to answer: they are part of the limit.
            self.stop_at = f"{self.limits['credits']} credits"
        elif time.monotonic() - self.started >= self.limits["minutes"] * 60:
            self.stop_at = f"{self.limits['minutes']} minutes"
        else:
            return None
        return (f"This turn has reached its limit of {self.stop_at}. Start no more analyses: say what was found, what "
                "is still open and what you would run next. The person can answer to go on.")

    def credits_left(self) -> float | None:
        """What this turn may still spend; None without a limit of its own."""
        if not self.limits["credits"]:
            return None
        return max(0.0, self.limits["credits"] - self.charged / CREDIT_MICRO)

    def looked(self, outcome, seconds):
        """Gating on the images: what it cost counts for this turn, the wait for it does not."""
        spent = (outcome.get("result") or {}).get("credits") if outcome.get("ok") else None
        if spent:
            self.charged += int(float(spent) * CREDIT_MICRO)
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
            f" (Refused {self.refused[key]} times in this turn for this reason. Do not send it again: read the settings with "
            "scimap_describe_tool, take another way, or tell the person what stopped you and what is in the notebook now.)")}}

    def watched(self, cell_id, stage, projects):
        """The images of `projects` are being gated in the viewer: the page shows it under the step while it goes on."""
        self.chat.store.append_event(self.cid, {"event": "live", "cell_id": cell_id, "stage": stage,
                                                "projects": list(projects), "turn": self.number})

    def showed(self, cell_id, asked=False):
        """The page goes to a step: the person asked to see it (`asked`), or its plots were changed."""
        self.chat.store.append_event(self.cid, {"event": "show", "cell_id": cell_id, "turn": self.number,
                                                **({"asked": True} if asked else {})})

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

        def append_event(self, conversation_id, event):
            if event.get("event") in ("text", "done"):
                text, following = parted(event.get("text"))
                event = {**event, "text": text, **({"next": following} if following else {})}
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
            super().__init__(store, gateway_factory=gateway_factory or _gateway, backend_factory=self._backend_of,
                             profile=profile(), offload_root=self.root / "results", runner_options=runner_options)
            self._turns: dict = {}
            #: Conversations whose last turn has said its last word.
            self._over: set = set()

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
                origin=None, question=None, said=None) -> dict:
            """The person's message: started (a new conversation when there is none), placed in the notebook after
            the step it was asked at, with what changed since the model last looked. `said`: what the page shows for
            a message the person did not write (a run's own instructions)."""
            from plexora.plugins.scimap.server import notebooks, store

            text = str(text or "").strip()
            if not text and not images:
                raise RunError("invalid_input", "Write a message first.")
            document = store.load(self.notebook_id)
            cells = [c["id"] for c in document["cells"]]
            if about and about not in cells:
                about = None
            anchor = after if after in cells else (about or (cells[-1] if cells else None))
            policy = self.policy()
            cid = conversation_id or self.current()
            if cid and not self.store.exists(cid):
                cid = None
            if not cid:
                cid = self.start(policy, title=_title(said or text))["conversation_id"]
                self.mark(cid, notebook_id=self.notebook_id)
            elif self.working(cid):
                raise RunError("busy", "It is still answering. Stop it, or wait for it to finish.")
            elif not self.store.load(cid).get("title"):
                self.mark(cid, title=_title(said or text))
            number = int(self.store.load(cid).get("turns") or 0) + 1
            self._turns[cid] = Turn(self, cid, number, anchor, limits or self.settings()["limits"])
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
            self.note(cid, BRIEFLY)
            sent = self.send(cid, text, images, policy=policy)
            self._remember(current=cid)
            return sent

        def _catch_up(self, cid, policy):
            """The notebook in outline when it changed since this conversation last looked, and how much the
            conversation may do when that changed: notes the model reads before the message."""
            from spatialagents.policy import autonomy_note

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
                self.note(cid, "[Your last answer " + " It also ".join(record["unfounded"]) + " Correct it if it "
                               "matters to what is asked now.]")
                facts["unfounded"] = None
            if record.get("doubts"):
                self.note(cid, "[Your last answer, held to the steps: " + " ".join(record["doubts"]) + " Correct it if it "
                               "matters to what is asked now.]")
                facts["doubts"] = None
            mode = autonomy_note(policy)
            if mode != record.get("told_mode"):
                self.note(cid, f"[{mode}]")
                facts["told_mode"] = mode
            words = str(self.settings().get("instructions") or "").strip()
            if words != (record.get("told_words") or ""):
                self.note(cid, f"[Standing instructions from the person: {words}]" if words
                          else "[Standing instructions withdrawn: none apply now.]")
                facts["told_words"] = words
            people = notes.person_index()
            if people != (record.get("told_people") or ""):
                self.note(cid, f"[What this person asked you to remember, in every notebook:\n{people}]" if people
                          else "[The notes about this person were removed.]")
                facts["told_people"] = people
            if facts:
                self.mark(cid, **facts)

        def turn(self, cid) -> Turn:
            held = self._turns.get(cid)
            if held is None:  # opened again after a restart, mid-conversation
                number = int(self.store.load(cid).get("turns") or 0)
                held = self._turns[cid] = Turn(self, cid, number, None, self.settings()["limits"])
            return held

        def _heard(self, cid, event):
            from plexora.plugins.scimap.server import credits

            if event.get("event") == "paused":
                credits.refused(event.get("reason"))
            if event.get("event") == "usage":
                credits.spent(event.get("balance_micro"))
                held = self._turns.get(cid)
                if held is not None:
                    held.call = int(event.get("charged_micro") or 0)
                    held.charged += held.call
            if event.get("event") in ("text", "done"):
                self._cited(cid, event.get("text"))
            if event.get("event") == "done":
                self._checked(cid, event.get("text"))
            if event.get("event") == "anchor":
                self._over.discard(cid)
            if event.get("event") == "turn_finished":
                self._over.add(cid)
                held = self._turns.get(cid)
                if held is not None:
                    from plexora.plugins.scimap.server import usage

                    usage.turn_ended(held)
                if held is not None and held.stop_at:
                    self.store.append_event(cid, {"event": "limit", "reached": held.stop_at, "turn": held.number})
                    held.stop_at = None
                self._looked(cid)
                from plexora.plugins.scimap.server import ideas

                ideas.after_turn(self.notebook_id)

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

        def _checked(self, cid, text):
            """The finished answer held to its steps (answercheck.py): what each sentence is, kept beside it, and what
            the steps do not hold, which the model is told before its next message."""
            from plexora.plugins.scimap.server import answercheck

            try:
                facts = (json.loads(self.store.load(cid).get("outline") or "{}") or {}).get("data")
            except (KeyError, ValueError):
                facts = None
            found = answercheck.after_answer(self.notebook_id, text, facts)
            if not found or not found["sentences"]:
                return
            self.store.append_event(cid, {"event": "checks", **found})
            if found["doubts"]:
                self.mark(cid, doubts=[f"\"{d['text']}\" {d['why']}" for d in found["doubts"][:4]])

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
            if "instructions" in given:
                fields["instructions"] = str(given["instructions"] or "")[:4000]
            if "commands" in given:
                fields["commands"] = bool(given["commands"])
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
