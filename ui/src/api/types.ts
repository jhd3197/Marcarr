// The Marcarr API v1 contract (served under /api/v1). The backend
// (marcarr/routes/*.py) returns exactly these shapes; docs/API.md explains them.

export const STEPS = ['shots', 'subtitles', 'scenes', 'signals', 'cast', 'faces', 'tags'] as const;
export type Step = (typeof STEPS)[number];

/** done | rerun (an input changed) | failed | run (running) | queued | notrun |
 *  none (not supported here: no subtitles, no models) | off (turned off in Settings) */
export type StepState = 'done' | 'rerun' | 'failed' | 'run' | 'queued' | 'notrun' | 'none' | 'off';

export interface StepInfo {
  state: StepState;
  detail: string; // one line: "1,412 shots", "No subtitles in this file", the error
  seconds: number | null; // time the last run took
  ai_cost: number; // dollars spent by the last run
  finished_at: string | null;
  progress: number | null; // 0..1 while running
}

export type TagStatus = 'proposed' | 'accepted' | 'rejected';
export type Family =
  | 'place' | 'action' | 'beat' | 'mood' | 'occasion' | 'weather' | 'time' | 'people' | 'creature' | 'content' | 'element';

/** What a title or video is doing, for the dot + one line under a poster. */
export interface StateLine {
  kind: 'done' | 'run' | 'notrun' | 'failed' | 'rerun' | 'queued';
  text: string; // "Analysed", "Analysing: scenes, step 3 of 7", "Failed at subtitles"
  progress: number | null; // 0..1 of the whole video while running
}

export interface TitleSummary {
  id: string; // movie:tmdb:671, show:tvdb:79168, episode:tvdb:79168:s01e02, plex:1234
  type: 'movie' | 'show' | 'episode';
  name: string;
  year: number | null;
  duration: number | null; // seconds (movies, episodes)
  poster: string | null; // URL to an image (served by Marcarr)
  videos: number;
  analysed: boolean;
  to_review: number; // proposed tags waiting
  steps: Record<Step, StepState> | null; // of the current video (null for shows)
  state: StateLine;
  episodes?: { total: number; analysed: number; seasons: number }; // shows only
  collection: string | null;
  season: number | null; // episodes
  episode: number | null;
  video_id?: string; // id of the current video (movies, episodes)
  tags?: TagRef[]; // a few kept or proposed tags (episode lists only)
}

export interface Paged<T> {
  total: number;
  page?: number;
  items: T[];
}

export interface Person {
  id: string; // "ron-weasley"
  actor: string;
  character: string;
  photo: string | null;
  manual?: boolean; // in a title's cast: added by hand, not from Plex or TMDB
  titles?: number; // titles they are in
  franchise?: string | null; // the collection most of their titles share
}

export interface VideoSummary {
  id: string; // short content id, e.g. "7c9e21ab"
  edition: string;
  duration: number | null;
  steps_done: number;
  current: boolean;
  path: string;
}

export interface Title extends TitleSummary {
  summary: string;
  parent: { id: string; name: string } | null; // an episode's show
  season: number | null;
  episode: number | null;
  plex_key: string | null;
  plex_url: string | null; // opens the title in Plex Web
  tmdb_id: number | null;
  tvdb_id: number | null;
  video: Video | null; // the current video, with its steps
  all_videos: VideoSummary[];
  cast: Person[];
  seasons?: { season: number; episodes: number; analysed: number }[]; // shows
}

export interface Video {
  id: string;
  title: string; // title id
  title_name: string;
  edition: string;
  path: string;
  duration: number | null;
  width: number | null;
  height: number | null;
  size: number | null;
  steps: Record<Step, StepState>;
  step_info: Record<Step, StepInfo>;
  scenes: number;
  shots: number;
  lines: number;
  seconds_spent: number;
  ai_cost: number;
  to_review: number;
  state: StateLine;
  subtitles: { kind: string; detail: string } | null; // where the lines came from
}

export interface TagRef {
  id: string;
  tag: string; // vocab id: "christmas"
  name: string; // "Christmas"
  family: Family | null;
  status: TagStatus;
}

/** One piece of evidence: a short text, or a text with the second of the video that shows it. */
export type EvidenceItem = string | { text: string; at: number | null };

export interface Evidence {
  heard: EvidenceItem[];
  seen: EvidenceItem[];
}

/** How a character is in a stretch: seen on screen, only named, or heard speaking. */
export type PresenceHow = 'seen' | 'mentioned' | 'speaker';

export interface Presence {
  id: string;
  video: string;
  person: string;
  how: PresenceHow;
  start: number;
  end: number;
  at: number | null; // the moment that shows it
  source: string;
  source_detail: string;
  status: TagStatus;
  note: string;
}

export interface Tag extends TagRef {
  video: string;
  title: string;
  start: number;
  end: number;
  source: string; // "person", "ai", "fanscut", "doblarr", "mcp"
  source_detail: string; // "ai:claude/claude-sonnet-5-5"
  confidence: number | null;
  people: string[]; // person ids seen in it
  mentioned: string[]; // person ids only named in the dialogue
  evidence: Evidence;
  // the tags-step pass that proposed it: "dialogue", "look-add", "hear-hit",
  // "search-closely-dialogue", "search-closely-scene"; "" for people, apps and older rows
  found_by?: string;
  summary: string;
  created_at: string;
  updated_at: string;
}

export interface Scene {
  n: number; // 1-based
  start: number;
  end: number;
  shots: number;
  people: string[]; // person ids seen in it (the same as seen)
  seen: string[]; // on screen: a face match or a tag that saw them
  speakers: string[]; // heard speaking but not seen
  mentioned: string[]; // only named in the dialogue
  tags: TagRef[]; // proposed and accepted (rejected left out)
  place: string | null; // named place id, e.g. "hogwarts/great-hall"
  place_name: string | null; // "Hogwarts › Great Hall"
  summary: string; // what happens (from the tagger), '' when unknown
  still: string; // URL of a frame from the middle
  spoiler: boolean;
  uncertain: boolean;
  to_review: number;
}

export interface Line {
  start: number;
  end: number;
  text: string;
}

export interface Face {
  id: string;
  video: string;
  person: string | null; // person id, null = unknown face
  at: number;
  score: number;
  box: [number, number, number, number] | null; // x, y, w, h in 0..1 of the frame
  confirmed: boolean | null; // true confirmed, false rejected, null unsure
  still: string; // URL of the face crop (or the frame)
}

export interface SceneDetail extends Scene {
  video: string;
  edition: string;
  title: { id: string; name: string; year: number | null };
  duration: number | null;
  all_tags: Tag[]; // every tag overlapping the scene, rejected too
  lines: Line[];
  shot_cuts: number[]; // camera cut times inside and near the scene
  frames: { t: number; url: string }[]; // stills across the scene
  faces: Face[];
  presence: Presence[]; // reported by apps and people, outside a tag
  cast: Person[];
  prev: number | null;
  next: number | null;
}

export interface Signal {
  signal: string; // dark, silence, loud, no-face, close-up ...
  start: number;
  end: number;
}

export interface AtTime {
  t: number;
  scene: number | null;
  people: string[];
  speakers: string[];
  mentioned: string[];
  tags: { tag: string; name: string; status: TagStatus }[];
  place: string | null;
  signals: string[];
}

export interface VocabTag {
  id: string;
  name: string;
  family: Family;
  hint: string;
  see: string[];
  hear: string[];
  subjective: boolean;
  label: boolean; // written to Plex as a label
  off: boolean; // its family is off in Settings
  // scenes, counted as scene search shows them: accepted = kept, proposed = waiting for
  // review (a scene where the tag is already kept is not also waiting). rejected = dropped ranges.
  counts: { accepted: number; proposed: number; rejected: number };
}

/** One of the person's own tags ("My tags"): shaped like a tag of the list. The AI may
 *  propose it, never keeps it by itself. */
export interface CustomTag extends Omit<VocabTag, 'family'> {
  family: Family | null; // null: no family (always proposed, shown under "custom" to the AI)
  custom: true;
  // null: the whole library. Else one movie, or one show and its episodes.
  scope: { title: string; name: string; type: 'movie' | 'show' | null; year: number | null } | null;
  retired: boolean; // removed while scenes still had it: they keep it, it is not proposed again
  created_at: string;
}

/** Body of a custom tag create or edit. see and hear: a list, or words separated by commas. */
export interface CustomTagBody {
  name?: string;
  family?: Family | null;
  hint?: string;
  see?: string[] | string;
  hear?: string[] | string;
  scope?: string | null; // a show's or movie's title id, null for the whole library
  retired?: boolean; // edit only: false brings a retired tag back
}

export interface VocabFamily {
  family: Family;
  name: string; // "Occasion"
  subjective: boolean;
  off: boolean;
  tags: VocabTag[];
}

export interface Vocab {
  mine: CustomTag[]; // the person's own tags, oldest first, retired ones too
  families: VocabFamily[];
  own: { id: string; name: string; hint: string }[]; // Marcarr's own: titles, theme, recap
  signals: { id: string; name: string; hint: string }[];
  // why the list may be empty: is AI on, does it have a model, how many videos finished the tags step
  tagging: { enabled: boolean; model: boolean; videos_done: number };
}

export interface ReviewItem extends Tag {
  title_name: string;
  year: number | null;
  scene: number | null;
  still: string;
  scene_summary: string;
}

export interface ReviewQueue {
  total: number;
  groups: { title: string; name: string; year: number | null; video: string; count: number; items: ReviewItem[] }[];
  facets: {
    families: Record<string, number>;
    sources: Record<string, number>;
    titles: { id: string; name: string; count: number }[];
  };
}

export interface SceneHit {
  title: string;
  title_name: string;
  year: number | null;
  video: string;
  scene: number;
  start: number;
  end: number;
  tags: TagRef[];
  summary: string;
  still: string;
  spoiler: boolean;
  line: string | null; // the matching dialogue line, for word searches
}

/** A saved scene search. It keeps the query, not the scenes, so new matches show up by themselves. */
export interface Collection {
  id: string; // "col_1a2b3c4d5e"
  name: string;
  tags: string[]; // vocab tag ids, a scene must have all
  person: string | null;
  q: string; // words in the dialogue
  signals: string[]; // measured signal ids, each over at least half the scene
  created_at: string;
  scenes: number; // kept scenes that match now
}

export interface Place {
  id: string; // "hogwarts/great-hall"
  name: string;
  inside: string | null; // parent place id
  franchise: string;
  implies: string[]; // vocab tag ids
  children: Place[];
  scenes: number;
  status: 'accepted' | 'proposed';
}

export interface ActivityRow {
  video: string;
  title: string;
  title_name: string;
  meta: string; // "2001 · 2h 32m"
  steps: Record<Step, StepState>;
  step_info: Record<Step, StepInfo>;
  seconds: number;
  ai_cost: number;
  state: StateLine;
}

export interface Activity {
  paused: boolean;
  running: { video: string; title_name: string; step: Step; step_index: number; progress: number | null; eta_seconds: number | null } | null;
  left: { videos: number; eta_seconds: number | null };
  month: { seconds: number; ai_cost: number; ai_limit: number; per_film_seconds: number | null; per_film_cost: number | null };
  rows: ActivityRow[];
  counts: Record<string, number>; // all, running, waiting (queued), notstarted, failed, done
}

export interface Status {
  version: string;
  queue: { running: number; waiting: number };
  ai: { enabled: boolean; month_cost: number; month_limit: number };
  plex: 'connected' | 'not set' | 'failing';
  review: number; // proposed tags in the library
  setup_done: boolean;
  paused: boolean;
}

export interface ApiKey {
  id: string;
  name: string; // "FansCut"
  prefix: string; // first characters, the rest is hidden
  scopes: ('read' | 'propose' | 'review' | 'run' | 'apps:register')[];
  created_at: string;
  last_used: string | null;
  key?: string; // only right after creating it
  admin?: boolean; // the admin key (Settings > Connected apps > Admin key)
}

/** An app that registered with Marcarr (POST /apps/register) or is installed in it. */
export interface RegisteredApp {
  name: string; // "fanscut"
  version: string;
  needs: string[]; // analysis modules: shots, subtitles, scenes, signals, cast, faces, tags
  base_url: string;
  webhook_url: string;
  source: 'http' | 'entry_point'; // over HTTP, or a Python package installed with Marcarr
  status: 'active' | 'stale'; // stale: no heartbeat for 7 days (or uninstalled)
  first_seen: string;
  last_seen: string;
}

// GET /modules: whether each analysis module runs, and why
export interface BackfillStatus {
  paused: boolean;
  in_window: boolean;
  open: boolean; // not paused and inside the quiet-hours window (or no window)
  at_once: number;
  low_priority: boolean;
  window_start: string;
  window_end: string;
  queued: number;
  running: number;
}

export interface ModuleInfo {
  module: Step;
  costly: boolean; // spends AI money (tags): an app needs the person's OK
  settings: boolean; // on in Settings
  on: boolean;
  state: 'on' | 'off' | 'forced_off' | 'needs_approval' | 'unavailable' | 'blocked';
  detail: string;
  effective?: string; // state, or 'degraded': on, but an input it can do without is off
  reason?: string;
  blocked_by?: string[];
  degraded_by?: string[];
  requested_by: string[]; // active apps that need it
  waiting_for_approval: string[];
  approved_for: string[];
  backfill: '' | 'paused'; // paused: this month's AI limit is reached
}

export interface Webhook {
  id: string;
  url: string;
  events: string[];
  enabled: boolean;
  state: 'working' | 'failing' | 'unused';
  secret?: string; // the signing secret: only right after making it or renewing it
}

export interface WebhookCall {
  id: string;
  webhook: string;
  url: string;
  event: string;
  at: string;
  code: number | null;
  error: string;
}

/** Settings as GET /settings returns them; secrets come back masked ("••••"). */
export interface Settings {
  plex: { url: string; token: string; libraries: string[]; path_map: { from: string; to: string }[] };
  labels: { write: boolean; prefix: string; tags: string[] };
  ai: { enabled: boolean; model: string; vision_model: string; base_url: string; api_key: string; keys: Record<string, string>; effort: 'low' | 'medium' | 'high'; monthly_limit: number; auto_accept: number };
  research: { enabled: boolean; depth: 'quick' | 'standard' | 'deep'; max_cost: number };
  tags: { families_off: string[]; search_closely: string[]; occasion_floor?: number };
  faces: { enabled: boolean; models: { name: string; present: boolean; size: number | null }[] };
  general: { theme: 'dark' | 'light' | 'system'; language: 'en' | 'es'; clock: '24h' | '12h' };
  analysis: { steps: Record<Step, boolean>; at_once: 1 | 2 | 4; window_start: string; window_end: string; on_new: boolean; transcribe: boolean; shot_pieces: 1 | 2 | 4 | 8; hwaccel: string };
  server: { require_key: boolean; data_dir: string };
  apps: {
    auto_approve_costly: boolean;
    approved: Record<string, string[]>;
    backfill_at_once: 1 | 2 | 4;
    backfill_low_priority: boolean;
    backfill_window_start: string; // "" = any time
    backfill_window_end: string;
  };
}

export interface PlexLibrary {
  key: string;
  title: string;
  type: 'movie' | 'show';
  count: number | null;
}

// -- versions and cuts (footage one cut has and another lacks) ----------------------------
export type CutKind = 'added' | 'longer' | 'removed';

export interface CutVersion {
  id: string;
  edition: string; // the cut's name: named, or guessed (Theatrical next to an Extended)
  guessed: boolean;
  named: string; // what Plex or the file name says
  duration: number | null;
  file: string;
  in_plex: boolean;
  current: boolean; // the version the library analyses
  audio: string[]; // audio track languages
  steps_done: number;
  has_shots: boolean;
}

export interface CutRange {
  id: string;
  title_id: string;
  edition: string; // the cut that has the footage
  base: string; // the cut that lacks it
  kind: CutKind;
  video_id: string | null; // times are on this version; null: as published
  start: number | null;
  end: number | null;
  extra: number | null; // seconds this cut adds here
  status: TagStatus;
  source: string;
  source_kind: string; // person | compare | research | an app's name
  rough: boolean; // published times for someone else's copy
  confidence: number | null;
  note: string;
  evidence: string[];
  created_at: string;
}

export interface CutResearch {
  id: string;
  question: string;
  model: string;
  cost: number;
  created_at: string;
  sources: { n: number; url: string; title: string; cited: boolean }[];
  editions: { name: string; runtime_minutes: number | null }[];
}

export interface TitleCuts {
  title: { id: string; name: string; year: number | null; type: string };
  versions: CutVersion[];
  ranges: CutRange[];
  compare: { a: string; b: string; same_film: boolean; coverage: number; speed: number; gaps: number } | null;
  research: CutResearch[];
  can: { compare: string | null; research: string | null };
}

/** A character in the graph of a film or episode, from the scenes they are seen in. */
export interface GraphPerson {
  id: string;
  name: string;
  actor: string;
  photo: string | null;
  seconds: number; // screen time: the length of the scenes they are seen in
  scenes: number[]; // scene numbers they are seen in
  named: number; // scenes where they are only heard or named
  first: { n: number; start: number } | null;
  last: { n: number; start: number } | null;
  gap: { from: number; to: number; start: number; end: number; seconds: number } | null; // longest absence
  partners: { id: string; scenes: number }[]; // most frequent scene partners, top 5
}

/** Two people seen in the same scenes. */
export interface GraphPair {
  a: string;
  b: string;
  scenes: number[];
  seconds: number;
}

export interface CharacterGraph {
  title: string;
  video: string;
  total_scenes: number;
  through: number | null; // the story stops at this scene; null = the whole story
  scenes: number; // scenes counted
  people: GraphPerson[]; // most screen time first
  pairs: GraphPair[]; // most shared scenes first
}
