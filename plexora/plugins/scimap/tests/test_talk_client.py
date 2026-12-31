"""The conversation as the page reads it (static/scimapTalk.js): events in, parts placed between the steps out."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

TALK = Path(__file__).resolve().parents[1] / "static" / "scimapTalk.js"


def run(script):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", "global.window={};require(process.argv[1]);const T=window.ScimapTalk;"
                           "const say=(x)=>console.log(JSON.stringify(x));" + script, str(TALK)],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return [json.loads(line) for line in done.stdout.splitlines()]


TURN = """
const E=[{event:"anchor",after:"a",turn:1},{event:"user_message",text:"q"},{event:"text_delta",text:"I'll "},
 {event:"text",text:"I'll look"},{event:"tool_call",tool:"scimap_analyze",tool_use_id:"x",arguments:{}},
 {event:"step",cell_id:"b",stage:"started",turn:1},{event:"step",cell_id:"b",stage:"done",turn:1},
 {event:"tool_result",tool_use_id:"x",ok:true},{event:"text",text:"Found [step 2]"},
 {event:"cites",steps:{2:"b"}},{event:"turn_finished"}].map((e,i)=>({seq:i+1,...e}));
const S=T.reduce(T.blank(),E);
"""


def test_what_is_said_stands_around_the_step_it_led_to():
    placed, text = run(TURN + 'say(T.placed(S,["a","b","c"]).map(p=>[p.kind,p.after]));'
                       'say(S.turns[0].items.filter(i=>i.kind==="text").map(i=>i.text))')
    assert placed == [["asked", "a"], ["text", "a"], ["text", "b"], ["end", "b"]]
    assert text == ["I'll look", "Found [step 2]"]


def test_a_removed_step_loses_none_of_the_words():
    placed, = run(TURN + 'say(T.placed(S,["a","c"]).map(p=>[p.kind,p.after]))')
    assert [k for k, _ in placed] == ["asked", "text", "text", "end"]
    assert {after for _, after in placed} == {"a"}


def test_a_step_that_was_reused_is_not_one_the_turn_added():
    turn, = run(TURN + 'const R=T.reduce(S,[{seq:20,event:"anchor",after:"b",turn:2},{seq:21,event:"user_message",text:"again"},'
                '{seq:22,event:"step",cell_id:"b",stage:"reused",turn:2},{seq:23,event:"turn_finished"}]);'
                'const t=R.turns[1];say([t.cells,t.items.map(i=>[i.kind,i.cells])])')
    assert turn == [[], [["used", ["b"]]]]


def test_an_event_seen_twice_counts_once():
    first, again = run(TURN + "say(S.turns[0].items.length);say(T.reduce(S,E).turns.length)")
    assert first >= 2 and again == 1


def test_pause_and_stop_end_a_turn_with_its_reason():
    states = run(TURN + 'const go=(x)=>T.reduce(T.blank(),[{seq:1,event:"anchor",after:null,turn:1},'
                 '{seq:2,event:"user_message",text:"q"},{seq:3,...x},{seq:4,event:"turn_finished"}]).turns[0].state;'
                 'say([go({event:"paused",reason:"credits"}),go({event:"stopped"}),go({event:"error",message:"x"})])')
    assert states == [["paused", "stopped", "failed"]]


def test_an_answer_is_read_as_words_never_as_markup():
    blocks, = run('say(T.blocks("**Yes** <img src=x onerror=y> [steps 2 and 3].\\n\\n- one\\n- two\\n\\n|a|b|\\n|--|--|\\n|1|2|"))')
    said = json.dumps(blocks)
    assert "<img src=x onerror=y>" in said  # a text node's words
    assert '"step"' in said


def test_a_service_asked_again_is_said_until_it_answers():
    during, after = run('const E=[{event:"anchor",after:"a",turn:1},{event:"retrying",at:100,wait_s:20},'
                        '{event:"text_delta",text:"Here"}].map((e,i)=>({seq:i+1,...e}));'
                        'say(T.reduce(T.blank(),E.slice(0,2)).turns[0].retrying);say(T.reduce(T.blank(),E).turns[0].retrying)')
    assert during == {"until": 120} and after is None


def test_the_line_before_a_step_gives_way_to_the_models_own_words():
    said = run("""
const go=(E)=>T.reduce(T.blank(),E.map((e,i)=>({seq:i+1,...e}))).turns[0].items.map(i=>i.kind);
const note={event:"note",text:"Next, I'll run it."}, step={event:"step",cell_id:"b",stage:"started",turn:1};
const open=[{event:"anchor",after:"a",turn:1},{event:"user_message",text:"q"}];
say(go([...open,note,step]));say(go([...open,{event:"text",text:"I'll look"},note,step]));""")
    assert "say" in said[0] and "say" not in said[1] and "text" in said[1]


def test_gating_on_the_images_is_watched_while_it_goes_on():
    first, moved, done, ended, placed, after = run("""
const go=(E)=>T.reduce(T.blank(),E.map((e,i)=>({seq:i+1,...e}))).turns[0].items.filter(i=>i.kind==="live").map(i=>[i.open,i.projects]);
const live=(stage,projects)=>({event:"live",cell_id:"b",stage,projects,turn:1}), step={event:"step",cell_id:"b",stage:"started",turn:1};
const open=[{event:"anchor",after:"a",turn:1},{event:"user_message",text:"q"},step,live("started",["one"])];
const shown=(E)=>T.placed(T.reduce(T.blank(),E.map((e,i)=>({seq:i+1,...e}))),["a","b"]).some(p=>p.kind==="live");
say(go(open));say(go([...open,live("started",["one","two"])]));say(go([...open,live("done",[])]));
say(go([...open,{event:"turn_finished"}]));say(shown(open));say(shown([...open,live("done",[])]));""")
    assert first == [[True, ["one"]]] and moved == [[True, ["one", "two"]]]
    assert done == ended == [[False, ["one"]]]
    assert placed and not after


def test_the_next_line_is_never_seen_in_an_answer_being_written():
    seen, end = run('const S=T.blank();let n=0;const go=(e)=>T.reduce(S,[{seq:++n,...e}]);'
                    'go({event:"anchor",after:"a",turn:1});const seen=[];'
                    'for(const c of "Yes [step 2].\\n[next] Compare the groups"){go({event:"text_delta",text:c});'
                    'seen.push(S.turns[0].items[0].text)}say(seen.filter(t=>/\\n\\[|next/i.test(t)));'
                    'go({event:"text",text:"Yes [step 2].",next:"Compare the groups"});go({event:"turn_finished",at:5});'
                    'const t=S.turns[0];say([t.items.map(i=>i.text),t.next,t.asks,t.ended])')
    assert seen == []
    assert end == [["Yes [step 2]."], "Compare the groups", False, 5]


def test_a_question_back_is_known_as_one():
    asks, = run('const S=T.reduce(T.blank(),[{seq:1,event:"anchor",turn:1},{seq:2,event:"text",text:"Which column holds the stage?"},'
                '{seq:3,event:"turn_finished"}]);say([S.turns[0].asks,S.turns[0].next])')
    assert asks == [True, None]


def test_a_cited_paper_is_a_part_of_its_own_and_an_id_half_written_is_not_seen():
    parts, half, kept = run(
        'say(T.inline("Known [src_0a1b2c, src_ff00aa] here [step 2]."));'
        'const go=(...e)=>T.reduce(T.blank(),[{event:"anchor",turn:1},...e].map((x,i)=>({seq:i+1,...x}))).turns[0].items[0];'
        'say(go({event:"text_delta",text:"Known [src_0a1"}).text);'
        'const i=go({event:"text",text:"Known [src_0a1b2c]."},{event:"sources",sources:{src_0a1b2c:{label:"Smith 2021"}},unfounded:["names X"]});'
        'say([i.sources.src_0a1b2c.label,i.unfounded])')
    assert [p["s"] for p in parts if p["t"] == "src"] == ["src_0a1b2c", "src_ff00aa"]
    assert [p["s"] for p in parts if p["t"] == "step"] == ["2"]
    assert half == "Known " and kept == ["Smith 2021", ["names X"]]


def test_each_sentence_of_an_answer_says_what_it_is_once():
    said, doubts = run('const C={sentences:[{text:"They sit together [step 2].",kind:"tested",steps:["b"]},'
                       '{text:"This may reflect priming.",kind:"reading",steps:[]},{text:"No.",kind:"known",steps:[]}],doubts:["d"]};'
                       'const R=T.statements(C);say([R.at("b"),R.at("b"),R.at("z"),R.cut("They sit. This may reflect priming. No."),'
                       'R.cut("This may reflect priming.")]);'
                       'const S=T.reduce(T.blank(),[{seq:1,event:"anchor",after:"b",turn:1},{seq:2,event:"text",text:"a"},'
                       '{seq:3,event:"checks",sentences:C.sentences,doubts:C.doubts}]);say(S.turns[0].items.at(-1).checks.doubts)')
    assert said == ["Tested", None, None, ["They sit. This may reflect priming.", "Reading", " No."], ["This may reflect priming."]]
    assert doubts == ["d"]


def test_an_answer_plexora_closed_on_says_so_and_can_go_on():
    first, again, state, kinds = run("""
const E=[{event:"anchor",after:"a",turn:1},{event:"user_message",text:"Q"},{event:"tool_call",tool:"load_tool",tool_use_id:"t"},
  {event:"step",cell_id:"b",stage:"started"}].map((e,i)=>({seq:i+1,...e}));
const s=T.reduce(T.blank(),E); say(T.cut(s)); say(T.cut(s)); say([s.turns[0].state,s.turns[0].doing]); say(s.turns[0].items.map(i=>i.kind));
""")
    assert first is True and again is False and state == ["stopped", None] and kinds[-1] == "cut"


def test_a_call_left_out_is_no_failure_and_a_plan_can_be_agreed_to():
    line, plan, answer = run("""
const go=(why,text)=>T.reduce(T.blank(),[{event:"anchor",after:"a",turn:1},{event:"tool_call",tool:"scimap_analyze",tool_use_id:"t"},
  {event:"tool_result",tool_use_id:"t",ok:false,message:why},{event:"text",text},{event:"turn_finished"}].map((e,i)=>({seq:i+1,...e})));
say(["The user declined this call.","Plan mode: only reading runs.","No such column"].map(w=>T.placed(go(w,"x"),["a"]).some(p=>p.kind==="work")));
say([T.plans(go("Plan mode: only reading runs.","I would compare the arms.").turns[0]),T.plans(go("No such column","1. Count\\n2. Compare").turns[0])]);
say(T.plans(go("No such column","It has 12 images.").turns[0]));
""")
    assert line == [False, False, True] and plan == [True, True] and answer is False


def test_a_command_is_shown_as_it_is():
    ran, asked, other = run(
        'const S=T.reduce(T.blank(),[{seq:1,event:"anchor",after:"a",turn:1},{seq:2,event:"tool_call",tool:"computer.run_command",'
        'tool_use_id:"x",arguments:{command:"ls files",description:"List the files"}}]);'
        'const w=S.turns[0].items.find(i=>i.kind==="work");say([T.workWords(w),w.calls[0].on.says,w.calls[0].on.what]);'
        'say(T.onComputer("computer.edit_file",{path:"/a/b.txt"}));say(T.onComputer("scimap_gate",{}))')
    waiting, decided = run(
        'const S=T.reduce(T.blank(),[{seq:1,event:"anchor",after:"a",turn:1},{seq:2,event:"tool_call",tool:"computer.run_command",'
        'tool_use_id:"x",arguments:{command:"rm x"}},{seq:3,event:"approval_requested",approval_id:"p",tool:"computer.run_command",'
        'arguments:{command:"rm x"}}]);const w=S.turns[0].items.find(i=>i.kind==="work");say(T.workWords(w));'
        'T.reduce(S,[{seq:4,event:"approval_decided",approval_id:"p",status:"approved"}]);say(T.workWords(w));')
    assert waiting == "" and decided == "Ran a command"
    assert ran == ["Ran a command", "List the files", "ls files"]
    assert asked["title"] == "Change this file?" and asked["what"] == "/a/b.txt" and other is None


def test_a_saved_file_is_the_line_about_it():
    """Its card says it; the folded line only where it could not be saved."""
    kinds, words, sizes = run(TURN + 'const R=T.reduce(S,[{seq:20,event:"anchor",after:"b",turn:2},{seq:21,event:"tool_call",tool:"scimap_save_file",tool_use_id:"f",arguments:{}},'
                '{seq:22,event:"file",name:"a.csv",size:1200},{seq:23,event:"tool_result",tool_use_id:"f",ok:true},'
                '{seq:24,event:"tool_call",tool:"scimap_save_file",tool_use_id:"g",arguments:{}},{seq:25,event:"tool_result",tool_use_id:"g",ok:false}]);'
                'const t=R.turns[1];say(t.items.map(i=>i.kind));say(t.items.filter(i=>i.kind==="work").map(T.workWords));say([T.size(1200),T.size(22e6),T.size(3.4e9)])')
    assert kinds == ["work", "file", "work"] and words == ["", "A file was not saved"]
    assert sizes == ["1 KB", "22 MB", "3.4 GB"]


def test_an_answer_written_again_sets_the_first_aside_and_never_closes_on_it():
    said, = run("""
const E=[{event:"anchor",after:"a",turn:1},{event:"user_message",text:"q"},{event:"text_delta",text:"Yes, 87%"},
 {event:"text",text:"Yes, 87% [step 2]"},{event:"cites",steps:{2:"b"},look_again:null},{event:"revising",text:"Yes",why:"[Before..."},
 {event:"set_aside",why:"87% is not in step 2",doubts:[{why:"87% is not in step 2."}]}].map((e,i)=>({seq:i+1,...e}));
const S=T.reduce(T.blank(),E);const t=S.turns[0];const r1=t.revising&&t.revising.why;
T.reduce(S,[{seq:20,event:"text_delta",text:"Counted"},{seq:21,event:"text",text:"Counted by patient [step 2]"},
 {seq:22,event:"cites",steps:{2:"b"},look_again:"Step 2 is out of date."},{seq:23,event:"tool_call",tool:"scimap_ask_person",tool_use_id:"k",arguments:{}},
 {seq:24,event:"tool_result",tool_use_id:"k",ok:true},{seq:25,event:"task",task:"tk_1"},{seq:26,event:"task",task:"tk_1"},
 {seq:27,event:"turn_finished"}]);
const texts=t.items.filter(i=>i.kind==="text");
say([r1, t.revising, texts.map(i=>[i.text, i.aside ? i.aside.why : null, i.look || null]), T.closing(t).text,
 t.items.filter(i=>i.kind==="task").map(i=>i.task), t.items.filter(i=>i.kind==="work").map(i=>T.workWords(i))]);
""")
    revising, after, texts, closing, tasks, work = said
    assert work == [""]  # the card stands for the line about leaving it
    assert revising == "87% is not in step 2" and after is None
    assert texts == [["Yes, 87% [step 2]", "87% is not in step 2", None], ["Counted by patient [step 2]", None, "Step 2 is out of date."]]
    assert closing == "Counted by patient [step 2]"
    assert tasks == ["tk_1"]
