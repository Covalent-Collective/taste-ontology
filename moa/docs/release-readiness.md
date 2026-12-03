# Release readiness (2026-12-03)

This record describes local source-candidate verification before publication. The export script does not create a remote repository, push or deploy. Later publication status must be checked separately in the destination repository.

## Verified

- A separate source-only export was installed using the README instructions with Python 3.11 and Pillow 11.3.0 on macOS Apple Silicon. FFmpeg and ffprobe were on PATH.
- The documented synthetic smoke test imported one generated PNG and one generated MP4 through the local HTTP app, saved two scenes with original English and Korean captions, reopened the saved editor, rendered and downloaded a 720×1280 MP4 (4.021354 seconds), and decoded the whole file successfully.
- Portable captions used bundled Bodoni Moda for English and Noto Serif KR for Korean. Preview PNGs exactly matched the caption renderer. In decoded MP4 frames the caption bounding boxes differed from preview by at most one pixel in this fixture.
- Core editing/rendering used no external key, Google account, private media, model weights or commercial system font. Installation downloads Pillow; optional AI model installation is separate.
- The exporter copies named source and OFL font files only. It excludes data, media, generated renders, models, backups, tokens, configuration, virtual environments and Git history. Font files match their pinned upstream checksums.
- The working source folder had no Git repository/history. The candidate has no Git history. This does not audit unrelated repositories elsewhere on the computer.

## Remaining before public release

- The approved destination is the existing public Covalent-Collective/taste-ontology repository, using its unchanged [CC BY-NC-SA 4.0 LICENSE](https://github.com/Covalent-Collective/taste-ontology/blob/main/LICENSE). This preparation does not choose a new license or change existing work. The four bundled fonts retain their separate SIL OFL 1.1 notices.
- Actual Google OAuth login, Picker selection and Google media download have not been tested with a real account. Synthetic tests do not replace that check. See google-photos.md for configuration and audience distinctions.
- iCloud Photos direct library access is not implemented. Download/export supported files and use the local file/folder importer. The browser system Photos picker is not guaranteed.
- Windows/Linux installation and rendering have not been executed. Optional Vision OCR and the local model service manager are Mac-specific.
- A member's own credentials, private media, project DB and model weights must remain outside a source release. Scan the selected candidate and any newly created Git history again before publication.

Run `scripts/release_smoke.py` only in a newly installed disposable source copy. Its report and generated media belong to verification output, not the source candidate. Browser interaction checks and optional account checks should be reported separately from this HTTP/MP4 smoke test.

## Obsidian material update

The ontology-enabled source was installed again in a separate clean folder using the same README commands. Synthetic photo/video import, saved English/Korean captions, reopen and MP4 full decode passed again (720×1280,4.021354 seconds; decoded caption bounds within one pixel). All33 packaged regression tests passed, including11 tests using generated temporary vault notes. The fixtures verify selected-source provenance, changed-source rejection, failed-create behavior and cloned-project preservation.

The source package contains the recommendation implementation and generic setup documentation, not a personal vault. No real vault note, private absolute path, selected excerpt snapshot or user-specific Obsidian configuration is included. Selected project excerpts remain inside excluded local data. The optional feature is read-only and keeps source context separate from the user's story; it does not automatically feed note text to the local AI.

### Final recommendation correction

The final recommendation update distinguishes the two-second scan timeout from file/directory read failures and labels literal excerpts taken from preferred named insight/summary sections. All14 changed material tests pass. A first cold search can return no candidates within the time limit; the UI asks the user to retry instead of presenting this as an empty vault or inferring a permissions failure. No security permissions were changed. The parent verification confirmed the real local UI succeeds after retry/restart. The unchanged MP4 renderer retains the prior clean-install proof; it was not rerun for this recommendation-only correction.

### Existing-draft selector update

The final04-Reels selector includes notes without frontmatter type. Users preview an explicitly identified script/edit section, then choose to load the fenced script into their story. Source hash is checked again before loading, and immediate undo restores the prior story and reference selection unless later story edits must be preserved. Section provenance remains separate from the story. All17 material tests and the frontend syntax check pass. Browser selection/load/undo and saved-section reopen were verified separately in the active app. No private draft text was copied into source, tests or documentation. The MP4 pipeline is unchanged and retains its earlier clean-install verification.

### Grouped materials and reference-analysis flow

The final selector groups03-Insights reference material and04-Reels writing. Named insight sections can be explicitly loaded as their existing prose, without generating a summary or treating the source author's experience as the user's. Reference panels distinguish saved scene plans, analyzed cuts, transcripts, screen captions and unverified audio. Missing analysis is shown directly; local preparation preserves current valid results, and a new scene-flow proposal requires review/apply with guarded undo. The linked source image and read-only transcript were verified in the actual app UI. A narrow local-model change was also verified to return Korean structural explanations; its private input/output artifact is excluded from this package.

Only source, generic documentation and synthetic regression fixtures are exported. The renderer is unchanged from the prior clean-install MP4 verification, so that render proof remains applicable without another full video render. Relevant source-only regression checks are run again in the exported candidate.

### Final playback and analysis-limit review

Linked-reference scene playback now targets the visible comparison player, pauses other players and stops at the selected scene boundary. The stop-preview control pauses all players. The parent verified actual visible playback and stopped state in the app; helper regressions cover the same behavior. Local reference analysis now permits only1–4 supported stages and explicitly reports partial evidence coverage instead of forcing unsupported stages or an ending. These source-only corrections do not modify the renderer. No private playback media, model response or transcript is included in the release candidate.

## Recorded voice integration

The renderer now includes optional user-uploaded voice after scene concatenation. Synthetic WAV/MP3/M4A files longer than ten seconds upload successfully, with120-second/100MiB bounds, normalized48kHz stereo audio and owned asset paths. Tests cover invalid controls, corrupt input, write rollback, save/reopen, independent version copies and guarded cloning of a recorded video. A2-second MP4 with0.5-second voice delay decoded completely: silence before/after the voice and audible content inside its intended interval. An independent test confirmed original clip audio continues underneath the added voice. This is a real render change and supersedes earlier statements that the renderer was unchanged. Browser file preview is separate from the authoritative final mix. No speech synthesis or external service was used.

The existing local renderer interpreter had a generic Python executable without Pillow; fallback discovery now finds the existing versioned Pillow-capable interpreter. Clean installs still use the documented .venv. Korean OCR source and its synthetic tests are included; private OCR outputs and media remain excluded.

### New-project agenda initialization

The last constructor correction initializes only newly created reference projects from agenda candidates when a transcript matches the current source hash. It is a local deterministic path with no model request or extra lock, preserves the source and original story, and does not rewrite existing projects. Physical scene-cut fallback remains available when there is no valid transcript. Eight synthetic story-project tests pass, including the distinct physical-cut versus speech-agenda case. Existing video/audio render verification remains valid because this correction does not change the renderer.
