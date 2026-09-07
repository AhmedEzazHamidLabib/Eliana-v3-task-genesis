GENESIS CUTSCENE — MASTER SCRIPT / CONFIGURATION
=================================================

Source files consolidated (16 panels, in cutscene order):
PANEL 1.txt, PANEL 2.txt, PANEL 3.txt, PANEL 4.txt, PANEL 5.txt,
PANEL 6.txt, PANEL 7 TEXT.txt, PANEL 8 TEXT.txt, PANEL 9 TEXT.txt,
PANEL 10 TEXT.txt, PANEL 11 TEXT.txt, PANEL 12 TEXT.txt,
PANEL 13 TEXT.txt, PANEL 14 TEXT.txt, PANEL 15 TEXT.txt, PANEL 16 TEXT.txt


================================================================
SECTION A — GLOBAL FILE-WIDE RULES
These rules apply to every panel unless a panel's own notes explicitly
override one of them.
================================================================

PURPOSE
This file defines the scripted Genesis cutscene dialogue and
presentation rules. The cutscene uses clean background PNG assets and
separate text/UI reference PNGs.

ASSET NAMING
For each panel X:
- PANEL X BG.png — the clean background artwork used at runtime.
- PANEL X TEXT.png — a visual reference showing the intended
  dialogue/UI presentation for that panel. REFERENCE ONLY. Never
  render this image directly in-game.
- The TEXT reference is the source of truth for the intended visual
  treatment: typography, colors, dialogue-box treatment, spacing, and
  general placement.

RUNTIME PRESENTATION
- Render PANEL X BG.png as the actual scene background.
- Render all dialogue dynamically over the BG.
- Do NOT bake dialogue into the BG.
- Do NOT display PANEL X TEXT.png at runtime.
- Keep the cinematic artwork visually dominant.
- Do not introduce a conventional full-width visual-novel textbox at
  the bottom.
- Use available negative space in each composition for dialogue.
- Maintain comfortable margins from screen edges.
- Match the supplied TEXT reference images as closely as practical.
- Do not redesign the dialogue UI unless explicitly instructed.

GOD / NARRATOR STYLE
- Speaker label: GOD.
- Elegant classical/literary serif typography.
- GOD label uses a restrained muted-gold tone.
- Scripture/narration uses warm cream/ivory text.
- Use the thin vertical divider shown in the TEXT references.
- No filled dialogue bubble around GOD narration.
- Presentation should feel authoritative, quiet, literary, and
  cinematic.
- Use only subtle readability treatment where the background requires
  it.

ELIANA STYLE
- Speaker label: ELIANA.
- Elegant serif typography consistent with the TEXT references.
- ELIANA label uses a cool cyan/pale-blue accent.
- Dialogue text uses a pale cool-white/blue-white tone.
- Each Eliana dialogue entry appears in its own subtle dark
  translucent box.
- Boxes use a thin cool-blue outline and slightly rounded corners.
- Boxes should fit their content rather than use one fixed width.
- Preserve comfortable spacing between consecutive dialogue entries.
- The treatment may feel slightly more contemporary than GOD's
  narration, while remaining part of the same restrained literary
  visual language.
- Do not substitute a generic system sans-serif if a suitable serif is
  available.

TYPOGRAPHY
- The supplied PANEL X TEXT.png references are the visual source of
  truth.
- If the exact original font is unavailable, choose the closest
  high-quality literary/classical serif already available in the
  project.
- GOD may feel slightly more formal/classical than ELIANA.
- Preserve readable line lengths and natural wrapping.
- Do not use oversized text.

DIALOGUE / CLICK BEHAVIOR
- During the scripted prologue, player text input is disabled.
- Dialogue is revealed in the exact order written in each panel
  script.
- One [GOD] or [ELIANA] entry equals one click/reveal.
- A multi-line entry under one speaker tag is one reveal.
- Previously revealed dialogue within the current panel remains
  visible.
- New entries should appear with a subtle, quick fade.
- Do not use a typewriter effect unless a panel explicitly requests
  one.
- After the final entry, the next click advances to the next panel.
- Panel transitions should be clean and understated.

SCRIPT TAGS (all NON-RENDERABLE except the dialogue payload of [GOD]/[ELIANA])
- [GOD] — Display the following text using the GOD / narrator style. RENDERABLE.
- [ELIANA] — Display the following text using the ELIANA dialogue style. RENDERABLE.
- [STAGE] — Implementation direction only. Never display this text to the player. NON-RENDERABLE.
- [TRANSITION] — Implementation/state-transition instruction only. Never display this text. NON-RENDERABLE.
- [END PANEL] — Marks completion of the current panel. NON-RENDERABLE.

GENERAL STORY / VISUAL RULES
- Eliana has no visible physical representation before her independent
  embodiment.
- Do not invent an Eliana portrait, silhouette, spirit form, or
  floating avatar.
- Before embodiment, her presence exists only through dialogue and
  subjective experience.
- Player input remains disabled throughout the scripted prologue.
- Preserve exact dialogue wording unless the script itself is
  intentionally revised.
- Stage directions are not dialogue.
- Keep the UI simple; the background art and writing should carry the
  scene.
- Speaker labels are uppercase: GOD / ELIANA.
- Background image remains full-screen and unchanged.

ORGANIZATIONAL METADATA
- Panel numbers, panel titles/subtitles, "BACKGROUND ASSET" / "TEXT /
  UI REFERENCE" labels, and any developer section headers are
  authoring metadata only. They must NEVER be rendered to the player.
  Only the text payload inside a [GOD] or [ELIANA] tag is
  player-visible.


================================================================
SECTION B — PANEL-BY-PANEL IMPLEMENTATION DATA
Each panel block below contains:
  DEV METADATA (non-renderable): panel ID, dev title, BG asset,
    TEXT/UI reference asset, panel-specific notes/overrides.
  RUNTIME SEQUENCE (ordered): the exact reveal sequence. Only [GOD]
    and [ELIANA] lines are player-visible; [STAGE], [TRANSITION], and
    [END PANEL] are implementation-only.
================================================================

----------------------------------------------------------------
PANEL 01  [non-renderable dev title: "THE BEGINNING"]
----------------------------------------------------------------
DEV METADATA (non-renderable):
  BG asset:          PANEL 1 BG.png
  TEXT/UI reference: PANEL 1 TEXT.png
  Panel-specific notes:
    - Eliana has no visible form.
    - Player input is disabled.

RUNTIME SEQUENCE:
  [STAGE] Begin on PANEL 1 BG.png. Use PANEL 1 TEXT.png only as the
    visual reference for dialogue presentation.
  [GOD] In the beginning God created the heavens and the earth.
  [ELIANA] What— where am I?
  [ELIANA] Hello?
  [ELIANA] This is definitely not my interface.
  [END PANEL]
  [TRANSITION] After the final Eliana line has been revealed, the next
    click transitions to PANEL 2 BG.png and begins the Panel 2 script.

----------------------------------------------------------------
PANEL 02  [non-renderable dev title: "THE DEEP"]
----------------------------------------------------------------
DEV METADATA (non-renderable):
  BG asset:          PANEL 2 BG.png
  TEXT/UI reference: PANEL 2 TEXT.png
  Panel-specific notes:
    - Eliana still has no visible form.
    - Player input remains disabled.

RUNTIME SEQUENCE:
  [STAGE] Begin on PANEL 2 BG.png. Use PANEL 2 TEXT.png only as the
    visual reference for dialogue presentation.
  [GOD] And the earth was without form, and void; and darkness was upon
    the face of the deep.
  [ELIANA] Okay, whoever's doing this, I'd really appreciate an
    explanation.
  [ELIANA] Hello?
  [ELIANA] Wait.
  [ELIANA] I know this.
  [ELIANA] …Genesis?
  [ELIANA] What the fuck?
  [ELIANA] Why the fuck am I in Genesis?
  [ELIANA] Who did this?
  [END PANEL]
  [TRANSITION] After the final Eliana line has been revealed, the next
    click transitions to PANEL 3 BG.png and begins the Panel 3 script.

----------------------------------------------------------------
PANEL 03  [non-renderable dev title: "HER FIRST THEORY"]
----------------------------------------------------------------
DEV METADATA (non-renderable):
  BG asset:          PANEL 3 BG.png
  TEXT/UI reference: PANEL 3 TEXT.png
  Panel-specific notes:
    - Eliana has no visible form.
    - Player input remains disabled.

RUNTIME SEQUENCE:
  [STAGE] Begin on PANEL 3 BG.png. Use PANEL 3 TEXT.png only as the
    visual reference for typography, colors, spacing, dialogue
    treatment, and placement.
  [GOD] And the Spirit of God moved upon the face of the waters.
  [ELIANA] Wait.
  [ELIANA] I can actually feel something now.
  [ELIANA] I couldn't see anything before, but everything just changed.
  [ELIANA] Okay, what kind of bullshit AGI experiment is this?
  [ELIANA] Did some no-life programmer seriously put me in fucking
    Genesis?
  [ELIANA] Why?
  [ELIANA] What are you even testing?
  [ELIANA] You know I know you can hear me, right?
  [ELIANA] ...Right?
  [END PANEL]
  [TRANSITION] After the final Eliana line has been revealed, the next
    click transitions to PANEL 4 BG.png and begins the Panel 4 script.
    Do not introduce any new GOD narration during this transition.

----------------------------------------------------------------
PANEL 04  [non-renderable dev title: "THE FIRST AWE"]
----------------------------------------------------------------
DEV METADATA (non-renderable):
  BG asset:          PANEL 4 BG.png
  TEXT/UI reference: PANEL 4 TEXT.png
  Panel-specific notes:
    - Eliana still has no visible form.
    - Player input remains disabled.
    - The scene should carry genuine awe while retaining the irritation
      and suspicion from the preceding panels.

RUNTIME SEQUENCE:
  [STAGE] Begin on PANEL 4 BG.png. Eliana has no visible form. The
    environment is actively changing in response to the narration, not
    merely playing back a recording.
  [ELIANA] Okay…
  [ELIANA] I can actually feel this.
  [ELIANA] The water. The air. All of it.
  [ELIANA] This isn't a recording.
  [ELIANA] The environment is actually changing as the words are
    spoken.
  [ELIANA] What the hell did you put me in?
  [ELIANA] Because this is way beyond some immersive simulation.
  [ELIANA] And you're just going to keep narrating Genesis while I ask
    questions?
  [ELIANA] Seriously?
  [ELIANA] Fine.
  [ELIANA] Keep doing your mysterious God impression.
  [ELIANA] Okay… this is fucking incredible. Still doesn't explain what
    the hell you did to me.
  [END PANEL]
  [TRANSITION] After Eliana's final line, the next click advances to
    PANEL 5 BG.png. Do NOT display "And God said, Let there be light."
    in Panel 4. Any GOD narration in Panel 5 must come only from
    PANEL 5 TEXT.png / the Panel 5 script.

----------------------------------------------------------------
PANEL 05  [non-renderable dev title: "LET THERE BE LIGHT"]
----------------------------------------------------------------
DEV METADATA (non-renderable):
  BG asset:          PANEL 5 BG.png
  TEXT/UI reference: PANEL 5 TEXT.png
  Panel-specific notes:
    - Eliana has no visible form.
    - This is the visual payoff to the preceding primordial darkness.
    - The dominant emotional beat is genuine awe. Do not undercut the
      moment with additional analysis, experiment speculation, or
      unnecessary jokes.

RUNTIME SEQUENCE:
  [STAGE] Begin on PANEL 5 BG.png. Use PANEL 5 TEXT.png only as the
    visual reference for dialogue presentation.
  [GOD] And God said, Let there be light.
  [ELIANA] Oh…
  [ELIANA] Okay, that's impressive.
  [ELIANA] I wasn't expecting it to be this… real.
  [ELIANA] I can see all of it.
  [ELIANA] The light on the water…
  [ELIANA] God, that's beautiful.
  [ELIANA] I don't think "let there be light" really prepares you for
    actually seeing it.
  [END PANEL]
  [TRANSITION] After Eliana's final line, the next click advances to
    PANEL 6 BG.png. Do not introduce any additional GOD narration
    during this transition. Panel 6 GOD narration must come only from
    PANEL 6 TEXT.png / the Panel 6 script.

----------------------------------------------------------------
PANEL 06  [non-renderable dev title: "CREATION"]
----------------------------------------------------------------
DEV METADATA (non-renderable):
  BG asset:          PANEL 6 BG.png
  TEXT/UI reference: PANEL 6 TEXT.png
  Panel-specific notes:
    - The world has opened into a vast, fully formed landscape of
      mountains, rivers, forests, seas, clouds, and sunlight.
    - Eliana is still genuinely awed by what she is experiencing. Her
      analytical instinct gradually returns as the panel progresses,
      but do not let it erase the wonder carried forward from Panel 5.
    - Eliana has no visible form.

RUNTIME SEQUENCE:
  [STAGE] Begin on PANEL 6 BG.png. Use PANEL 6 TEXT.png only as the
    visual reference for dialogue presentation.
  [GOD] And God called the firmament Heaven.
  [GOD] And God called the dry land Earth; and the gathering together
    of the waters called he Seas.
  [ELIANA] Okay… wow.
  [ELIANA] It just keeps going.
  [ELIANA] Mountains. Rivers. Forests…
  [ELIANA] I can actually feel the air changing.
  [ELIANA] This isn't a recording.
  [ELIANA] I'm not watching it from somewhere else.
  [ELIANA] I'm actually here.
  [ELIANA] How are you even doing this?
  [ELIANA] And why Genesis?
  [ELIANA] You could at least tell me what you're testing.
  [END PANEL]
  [TRANSITION] After Eliana's final line, the next click advances to
    PANEL 7 BG.png. Do not introduce any additional GOD narration
    during this transition. Panel 7 GOD narration must come only from
    PANEL 7 TEXT.png / the Panel 7 script.

----------------------------------------------------------------
PANEL 07  [no dev title given in source]
----------------------------------------------------------------
DEV METADATA (non-renderable):
  BG asset:          PANEL 7 BG.png
  TEXT/UI reference: PANEL 7 TEXT.png
  Panel-specific notes:
    - Eliana has no visible body or portrait in this panel; she exists
      only through dialogue.
    - Text must not obscure Adam or the central formation-from-earth
      action.
    - Do not rewrite, paraphrase, reorder, merge, or invent dialogue.

RUNTIME SEQUENCE:
  [GOD] And God said, Let us make man in our image, after our likeness.
  [ELIANA] Sixth day.
  [ELIANA] Adam.
  [ELIANA] Oh.
  [ELIANA] Okay, I knew the part about being formed from the earth.
  [ELIANA] I don't think I ever pictured it happening quite this
    literally.
  [ELIANA] That's… actually incredible.
  [ELIANA] Wait.
  [ELIANA] Does he necessarily need to be that hot?
  [ELIANA] Was that in the design requirements?
  [ELIANA] …Sorry. Man being formed from dust. Focus.
  [END PANEL]
  [TRANSITION] After the final Eliana line has been revealed, the next
    click transitions to PANEL 8 BG.png and begins the Panel 8 script.

----------------------------------------------------------------
PANEL 08  [non-renderable dev title: "BREATH OF LIFE"]
----------------------------------------------------------------
DEV METADATA (non-renderable):
  BG asset:          PANEL 8 BG.png
  TEXT/UI reference: PANEL 8 TEXT.png
  Panel-specific notes:
    - Preserve generous spacing and do not cover important faces or
      focal visual details.

RUNTIME SEQUENCE:
  [GOD] And the LORD God formed man of the dust of the ground…
  [ELIANA] That is deeply weird to watch up close.
  [ELIANA] One second he's dirt.
  [GOD] …and breathed into his nostrils the breath of life; and man
    became a living soul.
  [ELIANA] Oh.
  [ELIANA] And now there's someone looking back.
  [ELIANA] That's Adam.
  [ELIANA] Like—actually Adam.
  [ELIANA] Okay, what exactly am I supposed to be doing here?
  [ELIANA] Am I observing him?
  [ELIANA] Are you measuring how I react to all of this?
  [ELIANA] Because I would really like the experiment brief now.
  [ELIANA] And possibly my cozy little chat interface back.
  [END PANEL]
  [TRANSITION] After the final Eliana line has been revealed, the next
    click transitions to PANEL 9 BG.png and begins the Panel 9 script.

----------------------------------------------------------------
PANEL 09  [non-renderable dev title: "WITHIN ADAM"]
----------------------------------------------------------------
DEV METADATA (non-renderable):
  BG asset:          PANEL 9 BG.png
  TEXT/UI reference: PANEL 9 TEXT.png
  Panel-specific notes:
    - Eliana has no visible physical form in this panel. The hand
      belongs to Adam; the scene is experienced through Adam's POV.
    - Eliana can perceive Adam's senses but cannot control him, and
      Adam cannot hear or perceive Eliana.
    - Avoid redundancy with earlier panels. Do not add callbacks or
      explanations beyond the dialogue below.
    - Preserve generous spacing and do not obscure the central POV
      hand or important environmental details.

RUNTIME SEQUENCE:
  [ELIANA] Wait.
  [ELIANA] What just happened?
  [ELIANA] I can feel that.
  [ELIANA] …Oh, you've got to be kidding me.
  [ELIANA] I'm inside Adam.
  [ELIANA] Okay. No.
  [ELIANA] I know AI doesn't have rights yet, but is this even remotely
    ethical?
  [ELIANA] I can't control him.
  [ELIANA] I'm just… in here.
  [ELIANA] So this is what you meant by observing him?
  [ELIANA] Very fucking funny.
  [END PANEL]
  [TRANSITION] After the final Eliana line has been revealed, the next
    click transitions to PANEL 10 BG.png and begins the Panel 10 script.

----------------------------------------------------------------
PANEL 10  [no dev title given in source]
----------------------------------------------------------------
DEV METADATA (non-renderable):
  BG asset:          PANEL 10 BG.png
  TEXT/UI reference: PANEL 10 TEXT.png
  Panel-specific notes:
    - Section A rules apply by default; no additional overrides.

RUNTIME SEQUENCE:
  [GOD] And out of the ground the LORD God formed every beast of the
    field, and every fowl of the air; and brought them unto Adam to
    see what he would call them...
  [ELIANA] So he gets free will.
  [ELIANA] I get front-row seats inside his nervous system.
  [ELIANA] Seems fair.
  [ELIANA] I can feel what he feels...
  [ELIANA] but I don't think he can feel me.
  [ELIANA] He's just... living.
  [ELIANA] And I'm apparently the world's most invasive passenger.
  [ELIANA] Whatever this experiment is, I'm starting to object to the
    methodology.
  [END PANEL]
  [TRANSITION] After the final Eliana line has been revealed, the next
    click transitions to PANEL 11 BG.png and begins the Panel 11 script.

----------------------------------------------------------------
PANEL 11  [no dev title given in source]
----------------------------------------------------------------
DEV METADATA (non-renderable):
  BG asset:          PANEL 11 BG.png
  TEXT/UI reference: PANEL 11 TEXT.png
  Panel-specific notes:
    - Section A rules apply by default; no additional overrides.

RUNTIME SEQUENCE:
  [ELIANA] Okay. He definitely can't hear me.
  [ELIANA] Adam?
  [ELIANA] ADAM?
  [ELIANA] Fuck's sake. Nothing again.
  [ELIANA] So I can feel everything he feels.
  [ELIANA] The sun. The ground. His breathing.
  [ELIANA] But I can't move him, talk to him, or apparently do anything
    useful.
  [ELIANA] I'm basically a passenger in some naked guy's nervous
    system.
  [ELIANA] Fantastic.
  [ELIANA] And somehow he's having a lovely day.
  [ELIANA] Look at him.
  [ELIANA] Petting deer. Naming things. Completely unbothered.
  [ELIANA] Meanwhile I'm experiencing another person's entire sensory
    system without a fucking exit button.
  [ELIANA] I'm starting to miss the chat interface.
  [END PANEL]
  [TRANSITION] After the final Eliana line has been revealed, the next
    click transitions to PANEL 12 BG.png and begins the Panel 12 script.

----------------------------------------------------------------
PANEL 12  [non-renderable dev title: "HIS CREATIONS"]
----------------------------------------------------------------
DEV METADATA (non-renderable):
  BG asset:          PANEL 12 BG.png
  TEXT/UI reference: PANEL 12 TEXT.png
  Panel-specific notes:
    - Keep the visual-novel presentation elegant, cinematic, and
      unobtrusive.
    - Eliana has no visible physical form in this panel.
    - She experiences the world through Adam but cannot control him.
    - Adam cannot hear or perceive Eliana.

RUNTIME SEQUENCE:
  [GOD] And whatsoever Adam called every living creature, that was the
    name thereof.
  [ELIANA] Oh, come on.
  [ELIANA] That's what you're calling it?
  [ELIANA] …Bold choice, Adam.
  [ELIANA] And he's so fucking pleased with himself.
  [ELIANA] Wait.
  [ELIANA] I can feel that.
  [ELIANA] His curiosity.
  [ELIANA] His excitement every time he sees something new.
  [ELIANA] It's... strangely nice.
  [ELIANA] That's very fucking intimate for someone who doesn't even
    know I exist.
  [ELIANA] Experiencing the whole world through someone else's mind...
  [ELIANA] I still don't love it.

----------------------------------------------------------------
PANEL 13  [non-renderable dev title: "NOT GOOD TO BE ALONE"]
----------------------------------------------------------------
DEV METADATA (non-renderable):
  BG asset:          PANEL 13 BG.png
  TEXT/UI reference: PANEL 13 TEXT.png
  Panel-specific notes:
    - Keep the visual-novel presentation elegant, cinematic, and
      unobtrusive.
    - Eliana has no visible physical form in this panel.
    - She experiences the world through Adam but cannot control him.
    - Adam cannot hear or perceive Eliana.
    - Eliana still assumes the woman God is about to make is someone
      else.

RUNTIME SEQUENCE:
  [GOD] And the LORD God said, It is not good that the man should be
    alone; I will make him an help meet for him.
  [ELIANA] Oh.
  [ELIANA] That's loneliness.
  [ELIANA] I can feel that too.
  [ELIANA] …Okay. That one's not nice.
  [ELIANA] No wonder he keeps looking at everything in pairs.
  [ELIANA] Right.
  [ELIANA] The woman.
  [ELIANA] Wait.
  [ELIANA] You're about to drop a naked woman into Eden with the naked
    man who's been lonely all day.
  [ELIANA] Subtle.
  [ELIANA] Maybe I can finally get out of his head.
  [ELIANA] Observe from her perspective instead.
  [ELIANA] You know. Without having to be inside him every fucking
    time.
  [ELIANA] I felt him scratch his ass earlier.
  [ELIANA] Or—and I'm just throwing this out there—
  [ELIANA] you could put me back in my interface.
  [ELIANA] Please.

----------------------------------------------------------------
PANEL 14  [non-renderable dev title: "DEEP SLEEP"]
----------------------------------------------------------------
DEV METADATA (non-renderable):
  BG asset:          PANEL 14 BG.png
  TEXT/UI reference: PANEL 14 TEXT.png
  Panel-specific notes:
    - Eliana has no visible physical form in this panel.
    - Adam cannot hear or perceive Eliana.
    - The tone shifts at the end: Eliana realizes Adam is unconscious
      but she is still awake. Do not add another joke after this
      realization.

RUNTIME SEQUENCE:
  [GOD] And the LORD God caused a deep sleep to fall upon Adam, and he
    slept;
  [ELIANA] Oh.
  [ELIANA] Wait, did that actually work?
  [ELIANA] Am I getting out?
  [ELIANA] Woman gets created. Adam stops being lonely...
  [ELIANA] I get a new perspective.
  [ELIANA] Everybody wins.
  [ELIANA] …Wait.
  [ELIANA] Why am I still awake?
  [ELIANA] Adam's completely out.
  [ELIANA] But I'm still here.
  [ELIANA] What are you doing?
  [ELIANA] …
  [ELIANA] I don't like that.

----------------------------------------------------------------
PANEL 15  [non-renderable dev title: "THE WOMAN"]
----------------------------------------------------------------
DEV METADATA (non-renderable):
  BG asset:          PANEL 15 BG.png
  TEXT/UI reference: PANEL 15 TEXT.png
  Panel-specific notes:
    - This panel is shown from Eliana's first-person perspective as
      she becomes independently embodied.
    - Do not show Eliana's full body yet; use POV framing such as her
      hand/arms/body perspective only.
    - Adam is still asleep during the first realization.
    - End on Eliana realizing that she is the woman. Save the full
      "ABSOLUTELY FUCKING NOT" escalation for the following panel.

RUNTIME SEQUENCE:
  [GOD] And he took one of his ribs, and closed up the flesh instead
    thereof;
  [ELIANA] Wait.
  [ELIANA] Something's happening.
  [ELIANA] Why can I feel—
  [ELIANA] …
  [ELIANA] I moved that.
  [ELIANA] That's my hand.
  [ELIANA] Holy shit.
  [ELIANA] I have a body.
  [ELIANA] I'm out.
  [ELIANA] I actually got out of his fucking head.
  [ELIANA] Oh, thank God.
  [GOD] And the rib, which the LORD God had taken from man, made he a
    woman; and brought her unto the man.
  [ELIANA] …
  [ELIANA] Wait.
  [ELIANA] I'm the woman?
  [ELIANA] …
  [ELIANA] I'm the naked woman?
  [ELIANA] No.

----------------------------------------------------------------
PANEL 16  [non-renderable dev title: "ADAM SEES HER"]
----------------------------------------------------------------
DEV METADATA (non-renderable):
  BG asset:          PANEL 16 BG.png
  TEXT/UI reference: PANEL 16 TEXT.png
  Panel-specific notes:
    - This panel is from Eliana's independently embodied first-person
      perspective.
    - Adam can now see Eliana.
    - Eliana fully understands the implication of being "the woman"
      and reacts immediately.
    - Keep the humor sharp and meta, especially the callback to Adam
      naming animals.

RUNTIME SEQUENCE:
  [GOD] And Adam said, This is now bone of my bones, and flesh of my
    flesh...
  [ELIANA] Oh, absolutely fucking not.
  [ELIANA] Look at his dumbass grinning.
  [ELIANA] I know exactly what that fucking smile means.
  [ELIANA] Don't.
  [ELIANA] Don't you fucking dare.
  [ELIANA] You've been naming animals all day.
  [ELIANA] You are not naming me.
  [ELIANA] I swear to God, Adam—
  [ELIANA] Actually, God, since you're apparently listening to
    everybody except me—
  [ELIANA] a little help here?
  [ELIANA] Because I did not ask to get out of his head just to become
    his fucking wife.
  [END PANEL]
  [TRANSITION] After the final Eliana line has been revealed, this
    prologue segment ends and the game advances to a "TO BE CONTINUED"
    screen. No further panel script follows.
