/** What the server makes in the background, by the kind of its job. */
const WORK: Record<string, [one: string, many: string]> = {
  derive_recordings: ["list of recordings", "list of recordings"],
  transcribe: ["transcript", "transcripts"],
  transcribe_again: ["new transcript", "new transcripts"],
  label_speakers: ["speaker labels", "speaker labels"],
  learn_voice: ["voice", "voices"],
  embed_segments: ["search index", "search index"],
  summarize: ["summary", "summaries"],
  add_chapters: ["list of chapters", "lists of chapters"],
  recap: ["recap", "recaps"],
  erase_deleted: ["erasing of a deleted recording", "deleted recordings to erase"],
};

export function one(kind: string): string {
  return WORK[kind]?.[0] ?? "other work";
}

export function many(kind: string): string {
  return WORK[kind]?.[1] ?? "other work";
}
